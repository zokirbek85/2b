"""Master data + S2 opening balances with analytics (ERPNext). Idempotent-ish (checks existence)."""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from common.dataset import (COMPANY, WAREHOUSES, ITEMS, SUPPLIERS, CUSTOMERS, OPENING, OPENING_DATE, RATES)
from client import Frappe, log
from s1_setup import acc, C, ABBR

def wh(name): return f"{name} - {ABBR}"
def cc(bu): return f"{bu} - {ABBR}"


def ensure(f, doctype, filters, doc):
    if f.exists(doctype, filters):
        return f.get_list(doctype, filters)[0]["name"]
    return f.insert({"doctype": doctype, **doc})["name"]


def masters(f: Frappe):
    f.update("Stock Settings", "Stock Settings", {"enable_serial_and_batch_no_for_item": 1,
             "valuation_method": "Moving Average", "allow_negative_stock": 0})
    for code, rate in RATES.items():
        ensure(f, "Currency Exchange", [["date", "=", code], ["from_currency", "=", "USD"], ["to_currency", "=", "UZS"]],
               {"date": code, "from_currency": "USD", "to_currency": "UZS", "exchange_rate": float(rate),
                "for_buying": 1, "for_selling": 1})
    for name, a in WAREHOUSES.items():
        ensure(f, "Warehouse", [["name", "=", wh(name)]],
               {"warehouse_name": name, "company": C, "parent_warehouse": f"All Warehouses - {ABBR}", "account": acc(a)})
    # Run-1 finding: SO->DN mapping drops the line cost centre; derive BU from item defaults instead.
    bu_def = {"RAW-COTTON": ("buying", "GIN"), "ELECTRICITY": ("buying", "GIN"), "DIESEL": ("buying", "AGR"),
              "TRANSPORT": ("buying", "AGR"), "YARN-30-1": ("selling", "SPN"), "FIBER": ("selling", "GIN"),
              "SEED": ("selling", "GIN"), "LINTER": ("selling", "GIN"), "GIN-WASTE": ("selling", "GIN")}
    groups = {"RAW-COTTON": "Raw Material", "DIESEL": "Consumable", "TRANSPORT": "Services", "ELECTRICITY": "Services"}
    for code, name, uom, is_stock, batch, dwh in ITEMS:
        ensure(f, "Item", [["name", "=", code]], {
            "item_code": code, "item_name": name, "stock_uom": uom, "is_stock_item": is_stock,
            "has_batch_no": batch, "item_group": groups.get(code, "Products"), "valuation_method": "Moving Average",
            "include_item_in_manufacturing": 1 if is_stock else 0,
            "item_defaults": [{"company": C, "default_warehouse": wh(dwh) if dwh else None,
                               f"{bu_def[code][0]}_cost_center": cc(bu_def[code][1])}]})
    ensure(f, "Item", [["name", "=", "FA-MACHINE"]], {"item_code": "FA-MACHINE", "item_name": "Production machinery",
           "stock_uom": "Nos", "is_stock_item": 0, "is_fixed_asset": 1, "item_group": "Products",
           "asset_category": ensure(f, "Asset Category", [["name", "=", "Machinery"]], {
               "asset_category_name": "Machinery", "accounts": [{"company_name": C,
               "fixed_asset_account": acc("0130"), "accumulated_depreciation_account": acc("0230"),
               "depreciation_expense_account": acc("9436")}]})})
    for s in SUPPLIERS:
        ensure(f, "Supplier", [["supplier_name", "=", s]], {"supplier_name": s, "supplier_group": "Local"})
    for cname, cur in CUSTOMERS:
        doc = {"customer_name": cname, "customer_group": "Commercial", "territory": "Uzbekistan" if cur == "UZS" else "Rest Of The World",
               "default_currency": cur}
        if cur == "USD":
            doc["accounts"] = [{"company": C, "account": acc("4011")}]
        ensure(f, "Customer", [["customer_name", "=", cname]], doc)
    ensure(f, "Purchase Taxes and Charges Template", [["name", "=", f"VAT 12% purchase - {ABBR}"]],
           {"title": "VAT 12% purchase", "company": C, "taxes": [{"charge_type": "On Net Total", "account_head": acc("4410"),
            "rate": 12, "description": "VAT 12%", "category": "Total", "add_deduct_tax": "Add"}]})
    ensure(f, "Sales Taxes and Charges Template", [["name", "=", f"VAT 12% - {ABBR}"]],
           {"title": "VAT 12%", "company": C, "taxes": [{"charge_type": "On Net Total", "account_head": acc("6410"),
            "rate": 12, "description": "VAT 12%"}]})
    ensure(f, "Location", [["name", "=", "Hazorasp site"]], {"location_name": "Hazorasp site"})
    log("MD", "masters", True, {"warehouses": len(WAREHOUSES), "items": len(ITEMS) + 1, "suppliers": len(SUPPLIERS),
                                "customers": len(CUSTOMERS)})


def opening(f: Frappe):
    temp = acc("0001")
    # stock by item / warehouse / batch
    if not f.exists("Stock Reconciliation", [["purpose", "=", "Opening Stock"], ["docstatus", "=", 1]]):
        rows = []
        for item, w, qty, rate, batch in OPENING["stock"]:
            if batch:
                ensure(f, "Batch", [["name", "=", batch]], {"batch_id": batch, "item": item})
            rows.append({"item_code": item, "warehouse": wh(w), "qty": float(qty), "valuation_rate": float(rate),
                         "use_serial_batch_fields": 1 if batch else 0, "batch_no": batch})
        f.insert({"doctype": "Stock Reconciliation", "company": C, "purpose": "Opening Stock",
                  "posting_date": OPENING_DATE, "set_posting_time": 1, "posting_time": "00:00:00",
                  "expense_account": temp, "cost_center": cc("ADM"), "items": rows, "docstatus": 1})
    log("S2", "opening_stock", True, [(i, w, str(q), str(r), b) for i, w, q, r, b in OPENING["stock"]])
    # receivables / payables by party + source document
    for cust, ref, amt in OPENING["ar"]:
        if not f.exists("Sales Invoice", [["po_no", "=", ref], ["docstatus", "=", 1]]):
            f.insert({"doctype": "Sales Invoice", "company": C, "customer": cust, "is_opening": "Yes",
                      "posting_date": OPENING_DATE, "set_posting_time": 1, "due_date": OPENING_DATE, "po_no": ref,
                      "items": [{"item_name": f"Opening balance {ref}", "description": ref, "qty": 1, "rate": float(amt),
                                 "uom": "Nos", "income_account": temp, "cost_center": cc("ADM")}], "docstatus": 1})
    for sup, ref, amt in OPENING["ap"]:
        if not f.exists("Purchase Invoice", [["bill_no", "=", ref], ["docstatus", "=", 1]]):
            f.insert({"doctype": "Purchase Invoice", "company": C, "supplier": sup, "is_opening": "Yes",
                      "posting_date": OPENING_DATE, "set_posting_time": 1, "due_date": OPENING_DATE, "bill_no": ref,
                      "bill_date": OPENING_DATE,
                      "items": [{"item_name": f"Opening balance {ref}", "description": ref, "qty": 1, "rate": float(amt),
                                 "uom": "Nos", "expense_account": temp, "cost_center": cc("ADM")}], "docstatus": 1})
    log("S2", "opening_ar_ap_by_document", True, {"ar": [r[1] for r in OPENING["ar"]], "ap": [r[1] for r in OPENING["ap"]]})
    # fixed assets by card (existing assets; GL comes from the opening JE)
    for name, bu, cost, accdep in OPENING["assets"]:
        if not f.exists("Asset", [["asset_name", "=", name], ["docstatus", "=", 1]]):
            f.insert({"doctype": "Asset", "company": C, "asset_name": name, "item_code": "FA-MACHINE",
                      "asset_category": "Machinery", "is_existing_asset": 1, "location": "Hazorasp site",
                      "purchase_date": "2022-01-01", "available_for_use_date": "2022-01-01",
                      "net_purchase_amount": float(cost), "gross_purchase_amount": float(cost),
                      "opening_accumulated_depreciation": float(accdep), "calculate_depreciation": 0,
                      "cost_center": cc(bu), "docstatus": 1})
    log("S2", "fixed_asset_cards", True, [(a[0], str(a[2]), str(a[3])) for a in OPENING["assets"]])
    # remaining balances: journal entry flagged as opening, offsetting the temporary account
    if not f.exists("Journal Entry", [["user_remark", "=", "S2 opening balances"], ["docstatus", "=", 1]]):
        usd = float(OPENING["usd_bank"]); r0 = float(RATES[OPENING_DATE])
        lines = [
            (acc("0130"), 900e6, 0), (acc("0230"), 0, 180e6), (acc("5110"), 200e6, 0), (acc("5010"), 5e6, 0),
            (acc("8330"), 0, float(OPENING["capital"])), (acc("8710"), 0, float(OPENING["retained"])),
            (temp, 405e6, 0)]
        accounts = [{"account": a, "debit_in_account_currency": d, "credit_in_account_currency": c,
                     "cost_center": cc("ADM")} for a, d, c in lines]
        accounts.append({"account": acc("5210"), "account_currency": "USD", "exchange_rate": r0,
                         "debit_in_account_currency": usd, "debit": usd * r0, "cost_center": cc("ADM")})
        f.insert({"doctype": "Journal Entry", "company": C, "voucher_type": "Opening Entry", "is_opening": "Yes",
                  "posting_date": OPENING_DATE, "multi_currency": 1, "user_remark": "S2 opening balances",
                  "accounts": accounts, "docstatus": 1})
    bal = f.balance(C, temp, OPENING_DATE)
    log("S2", "temporary_account_cleared", abs(bal or 0) < 0.01, {"temporary_balance": bal})


if __name__ == "__main__":
    f = Frappe()
    masters(f)
    opening(f)
