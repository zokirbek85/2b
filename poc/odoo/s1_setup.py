"""S1 — company + NAS chart (Odoo 19 CE + OCA). Idempotent."""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from common.dataset import COMPANY, CHART, BUSINESS_UNITS
from oclient import Odoo, OdooError, log

TYPE = {"0001": "asset_current", "0130": "asset_fixed", "0230": "asset_fixed", "1010": "asset_current",
        "1050": "asset_current", "2010": "asset_current", "2810": "asset_current", "4010": "asset_receivable",
        "4011": "asset_receivable", "4410": "asset_current", "5010": "asset_cash", "5110": "asset_cash",
        "5210": "asset_cash", "6010": "liability_payable", "6011": "liability_current", "6410": "liability_current",
        "8330": "equity", "8710": "equity", "9010": "income", "9540": "income_other", "9110": "expense_direct_cost",
        "9430": "expense", "9435": "expense", "9436": "expense_depreciation", "9620": "expense_other",
        "5710": "asset_current"}
EXTRA = [("TMP0", "Temporary opening (migration clearing)", None, 0, "Asset", "", None)]
TYPE["TMP0"] = "asset_current"
# l10n_uz (Odoo S.A., LGPL) already provides the NAS chart; only missing codes are created.
# Our temporary opening account cannot be 0001 (= off-balance "fixed assets held under operating lease" in l10n_uz).


def company(o: Odoo):
    uzs = o.search_read("res.currency", [["name", "=", "UZS"], ["active", "in", [True, False]]], ["id", "active"])[0]
    usd = o.search_read("res.currency", [["name", "=", "USD"]], ["id"])[0]
    if not uzs["active"]:
        o.write("res.currency", uzs["id"], {"active": True})
    uz = o.search_read("res.country", [["code", "=", "UZ"]], ["id"])[0]["id"]
    c = o.one("res.company", [["name", "=", COMPANY["name"]]])
    cid = c["id"] if c else o.create("res.company", {"name": COMPANY["name"], "currency_id": uzs["id"],
                                                    "country_id": uz, "vat": COMPANY["stir"]})
    o.write("res.users", o.uid, {"company_ids": [(4, cid)]})
    o.ctx["allowed_company_ids"] = [cid]
    log("S1", "company_created", True, {"company_id": cid, "currency": "UZS", "country": "UZ"})
    return cid, uzs["id"], usd["id"]


def acc(o, code):
    return o.one("account.account", [["code", "=", code]])["id"]


def run(o: Odoo):
    cid, uzs, usd = company(o)
    comp = o.search_read("res.company", [["id", "=", cid]], ["chart_template"])[0]
    if not comp["chart_template"]:
        try:
            o.x("account.chart.template", "try_loading", "uz", cid)
        except OdooError as e:
            log("S1", "load_generic_chart", False, str(e)[:300]); raise
    comp = o.search_read("res.company", [["id", "=", cid]], ["chart_template"])[0]
    log("S1", "official_l10n_uz_chart_loaded", comp["chart_template"] == "uz",
        {"chart_template": comp["chart_template"], "accounts": o.x("account.account", "search_count", [["company_ids", "in", [cid]]])})
    created = 0
    for code, name, parent, is_group, root, _, cur in [c for c in CHART if c[0] != "0001"] + EXTRA:
        if is_group:
            if not o.one("account.group", [["code_prefix_start", "=", code[:2]], ["company_id", "=", cid]]):
                o.create("account.group", {"name": name, "code_prefix_start": code[:2], "code_prefix_end": code[:2],
                                           "company_id": cid})
            continue
        if not o.one("account.account", [["code", "=", code]]):
            v = {"code": code, "name": name, "account_type": TYPE[code], "company_ids": [(6, 0, [cid])],
                 "reconcile": code in ("4010", "4011", "6010", "6011", "0001")}
            if cur:
                v["currency_id"] = usd
            o.create("account.account", v); created += 1
    leaves = [c[0] for c in CHART if not c[3] and c[0] != "0001"] + ["TMP0"]
    have = {a["code"] for a in o.search_read("account.account", [["code", "in", leaves]], ["code"])}
    log("S1", "nas_accounts_created", have == set(leaves), {"created_now": created, "nas_leaf_accounts": len(have),
        "other_l10n_uz_accounts": o.x("account.account", "search_count", [["company_ids", "in", [cid]], ["code", "not in", leaves]])})
    # admin needs analytic accounting + "full accounting features" (CE hides account.group_account_user)
    for g in ("analytic.group_analytic_accounting", "account.group_account_user"):
        o.write("res.users", o.uid, {"group_ids": [(4, o.ref(g))]})
    # business units = analytic plan
    plan = o.one("account.analytic.plan", [["name", "=", "Business Unit"]])
    pid = plan["id"] if plan else o.create("account.analytic.plan", {"name": "Business Unit", "default_applicability": "optional"})
    for bu in BUSINESS_UNITS:
        if not o.one("account.analytic.account", [["code", "=", bu], ["plan_id", "=", pid]]):
            o.create("account.analytic.account", {"name": bu, "code": bu, "plan_id": pid, "company_id": cid})
    log("S1", "business_units_as_analytic_plan", True, BUSINESS_UNITS)
    # VAT: use l10n_uz taxes (12% sale -> 6411, 12% purchase -> 4411, 0% EX export)
    t_sale = o.one("account.tax", [["company_id", "=", cid], ["type_tax_use", "=", "sale"], ["amount", "=", 12]])["id"]
    t_pur = o.one("account.tax", [["company_id", "=", cid], ["type_tax_use", "=", "purchase"], ["amount", "=", 12]])["id"]
    log("S1", "vat12_taxes_from_l10n_uz", True, {"sale": t_sale, "purchase": t_pur})
    # journals
    def journal(code, name, typ, account, currency=None):
        j = o.one("account.journal", [["code", "=", code], ["company_id", "=", cid]])
        if j: return j["id"]
        v = {"code": code, "name": name, "type": typ, "company_id": cid, "default_account_id": acc(o, account)}
        if currency: v["currency_id"] = currency
        return o.create("account.journal", v)
    jb = journal("AUZS", "Asakabank UZS", "bank", "5110")
    ju = journal("AUSD", "Asakabank USD", "bank", "5210", usd)
    jc = journal("KASS", "Cash UZS", "cash", "5010")
    js = o.one("account.journal", [["code", "=", "STJ"], ["company_id", "=", cid]])
    js = js["id"] if js else o.create("account.journal", {"code": "STJ", "name": "Inventory Valuation", "type": "general",
                                                          "company_id": cid})
    for j in o.search_read("account.journal", [["company_id", "=", cid], ["type", "in", ["sale", "purchase"]]], ["id", "type"]):
        o.write("account.journal", j["id"], {"default_account_id": acc(o, "9010" if j["type"] == "sale" else "9430")})
    o.write("res.company", cid, {
        "income_currency_exchange_account_id": acc(o, "9540"), "expense_currency_exchange_account_id": acc(o, "9620"),
        "account_journal_suspense_account_id": acc(o, "5710"), "transfer_account_id": acc(o, "5710"),
        "account_production_wip_account_id": acc(o, "2010"), "account_production_wip_overhead_account_id": acc(o, "2010"),
        "account_stock_valuation_id": acc(o, "1010"), "income_account_id": acc(o, "9010"), "expense_account_id": acc(o, "9430"),
        "price_difference_account_id": acc(o, "9430"), "default_cash_difference_expense_account_id": acc(o, "9430"),
        "default_cash_difference_income_account_id": acc(o, "9540"),
        "inventory_valuation": "real_time", "cost_method": "average", "account_stock_journal_id": js,
        "account_sale_tax_id": t_sale, "account_purchase_tax_id": t_pur})
    log("S1", "journals_and_company_defaults", True, {"bank_uzs": jb, "bank_usd": ju, "cash": jc})
    return cid


if __name__ == "__main__":
    run(Odoo())
