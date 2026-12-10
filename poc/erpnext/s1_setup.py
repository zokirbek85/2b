"""S1 — company + NAS chart of accounts (ERPNext). Idempotent."""
import csv, io, sys
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))
from common.dataset import COMPANY, CHART, BUSINESS_UNITS
from client import Frappe, log

C = COMPANY["name"]; ABBR = COMPANY["abbr"]
ROOTS = {"Asset": "Assets", "Liability": "Liabilities", "Equity": "Equity", "Income": "Income", "Expense": "Expenses"}


def acc(code):
    name = next(c[1] for c in CHART if c[0] == code)
    return f"{code} - {name} - {ABBR}"


def chart_csv():
    by_code = {c[0]: c for c in CHART}
    out = io.StringIO(); w = csv.writer(out)
    w.writerow(["Account Name", "Parent Account", "Account Number", "Parent Account Number",
                "Is Group", "Account Type", "Root Type", "Account Currency"])
    for rt, nm in ROOTS.items():
        w.writerow([nm, "", "", "", 1, "", rt, ""])
    for code, name, parent, is_group, root, typ, cur in CHART:
        pname = by_code[parent][1] if parent else ROOTS[root]
        w.writerow([name, pname, code, parent or "", is_group, typ, root, cur or ""])
    return out.getvalue()


def run(f: Frappe):
    sysset = f.get("System Settings", "System Settings")
    if not sysset.get("setup_complete"):
        res = f.call("frappe.desk.page.setup_wizard.setup_wizard.setup_complete", args={
            "language": "English", "country": "Uzbekistan", "timezone": "Asia/Tashkent", "currency": "UZS",
            "full_name": "PoC Admin", "email": "poc.admin@example.com", "password": "admin",
            "company_name": C, "company_abbr": ABBR, "chart_of_accounts": "Standard",
            "fy_start_date": "2026-01-01", "fy_end_date": "2026-12-31"})
        log("S1", "setup_wizard", res and res.get("status") == "ok", res)
    else:
        log("S1", "setup_wizard", True, "already complete")

    if not f.exists("Account", [["company", "=", C], ["account_number", "=", "6010"]]):
        # Finding: the setup wizard creates an Item Tax Template linked to the standard chart,
        # and the COA importer does not remove it -> import fails with LinkExistsError.
        for t in f.get_list("Item Tax Template", [["company", "=", C]]):
            f.call("frappe.client.delete", doctype="Item Tax Template", name=t["name"])
            log("S1", "workaround_delete_item_tax_template", True, t["name"])
        url = f.upload("nas21_reduced.csv", chart_csv())["file_url"]
        f.call("erpnext.accounts.doctype.chart_of_accounts_importer.chart_of_accounts_importer.import_coa",
               file_name=url, company=C)
    # Finding: after import the company hook re-creates "Duties and Taxes/VAT" + "Uzbekistan Tax"
    # templates from erpnext/setup/setup_wizard/data/country_wise_tax.json (VAT 20% - outdated, UZ is 12%).
    for dt in ("Item Tax Template", "Sales Taxes and Charges Template", "Purchase Taxes and Charges Template"):
        for t in f.get_list(dt, [["company", "=", C]]):
            f.call("frappe.client.delete", doctype=dt, name=t["name"])
            log("S1", "remove_fixture_" + dt.replace(" ", "_"), True, t["name"])
    for a in (f"VAT - {ABBR}", f"Duties and Taxes - {ABBR}"):
        if f.exists("Account", [["name", "=", a]]):
            f.call("frappe.client.delete", doctype="Account", name=a)
            log("S1", "remove_fixture_account", True, a)
    accs = f.get_list("Account", [["company", "=", C]], ["name", "account_number", "is_group", "account_type", "root_type"])
    nums = {a["account_number"] for a in accs if a["account_number"]}
    missing = [c[0] for c in CHART if c[0] not in nums]
    extra = [a["name"] for a in accs if not a["account_number"] and a["name"].split(" - ")[0] not in ROOTS.values()]
    log("S1", "chart_imported", not missing and not extra,
        {"accounts": len(accs), "expected_with_codes": len(CHART), "missing": missing, "unexpected": extra})

    # cost centers as business units
    root_cc = f.get_list("Cost Center", [["company", "=", C], ["is_group", "=", 1]], ["name"], order_by="lft asc")[0]["name"]
    for bu in BUSINESS_UNITS:
        if not f.exists("Cost Center", [["company", "=", C], ["cost_center_name", "=", bu]]):
            f.insert({"doctype": "Cost Center", "cost_center_name": bu, "parent_cost_center": root_cc, "company": C})
    log("S1", "business_units_as_cost_centers", True, BUSINESS_UNITS)

    defaults = {
        "default_receivable_account": acc("4010"), "default_payable_account": acc("6010"),
        "default_income_account": acc("9010"), "default_expense_account": acc("9110"),
        "stock_adjustment_account": acc("9430"), "stock_received_but_not_billed": acc("6011"),
        "default_inventory_account": acc("1010"),
        "round_off_account": acc("9435"), "exchange_gain_loss_account": acc("9540"),
        "unrealized_exchange_gain_loss_account": acc("9540"), "write_off_account": acc("9430"),
        "depreciation_expense_account": acc("9436"), "accumulated_depreciation_account": acc("0230"),
        "default_cash_account": acc("5010"), "default_bank_account": acc("5110"),
        "enable_perpetual_inventory": 1, "cost_center": f"ADM - {ABBR}", "round_off_cost_center": f"ADM - {ABBR}",
        "depreciation_cost_center": f"ADM - {ABBR}",
    }
    f.update("Company", C, defaults)
    comp = f.get("Company", C)
    bad = {k: comp.get(k) for k, v in defaults.items() if comp.get(k) != v}
    log("S1", "company_defaults", not bad, bad or "all set")
    return not missing and not bad


if __name__ == "__main__":
    run(Frappe())
