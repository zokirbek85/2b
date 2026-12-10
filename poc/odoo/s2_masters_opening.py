"""Master data + S2 opening balances with analytics (Odoo 19 CE + OCA)."""
import sys, json, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from common.dataset import COMPANY, WAREHOUSES, ITEMS, SUPPLIERS, CUSTOMERS, OPENING, OPENING_DATE, RATES, BUSINESS_UNITS
from oclient import Odoo, OdooError, log, EVID

STATE = EVID / "state.json"
state = json.loads(STATE.read_text()) if STATE.exists() else {}


def once(key, fn):
    if key not in state:
        state[key] = fn()
        STATE.write_text(json.dumps(state, indent=1))
    return state[key]


def ctx(o):
    c = o.one("res.company", [["name", "=", COMPANY["name"]]])["id"]
    o.ctx["allowed_company_ids"] = [c]
    return c


def acc(o, code):
    return o.one("account.account", [["code", "=", code]])["id"]


def bu(o, code):
    return o.one("account.analytic.account", [["code", "=", code]])["id"]


def dist(o, code):
    return {str(bu(o, code)): 100}


def ensure(o, model, domain, vals):
    r = o.one(model, domain)
    return r["id"] if r else o.create(model, vals)


def loc(o, name):
    return o.one("stock.location", [["name", "=", name], ["company_id", "=", ctx(o)]])["id"]


def prod(o, code):
    return o.one("product.product", [["default_code", "=", code]])["id"]


def masters(o):
    cid = ctx(o)
    usd = o.one("res.currency", [["name", "=", "USD"]])["id"]
    for d, r in RATES.items():
        ensure(o, "res.currency.rate", [["name", "=", d], ["currency_id", "=", usd], ["company_id", "=", cid]],
               {"name": d, "currency_id": usd, "company_id": cid, "inverse_company_rate": float(r)})
    wh = ensure(o, "stock.warehouse", [["company_id", "=", cid]], {"name": "Demo Tekstil", "code": "DT", "company_id": cid})
    stock_loc = o.search_read("stock.warehouse", [["id", "=", wh]], ["lot_stock_id"])[0]["lot_stock_id"][0]
    for name in WAREHOUSES:
        ensure(o, "stock.location", [["name", "=", name], ["company_id", "=", cid]],
               {"name": name, "usage": "internal", "location_id": stock_loc, "company_id": cid})
    cats = {"Raw materials": "1010", "Fuel": "1050", "Finished goods": "2810"}
    cat_ids = {}
    for name, a in cats.items():
        cat_ids[name] = ensure(o, "product.category", [["name", "=", name]], {"name": name})
        o.write("product.category", cat_ids[name], {"property_valuation": "real_time", "property_cost_method": "average",
                "property_stock_valuation_account_id": acc(o, a), "property_account_income_categ_id": acc(o, "9010"),
                "property_account_expense_categ_id": acc(o, "9110")})
    cat_of = {"RAW-COTTON": "Raw materials", "DIESEL": "Fuel"}
    uom = {"Kg": o.ref("uom.product_uom_kgm"), "Litre": o.ref("uom.product_uom_litre"), "Nos": o.ref("uom.product_uom_unit")}
    for code, name, u, is_stock, batch, _w in ITEMS:
        if not o.one("product.product", [["default_code", "=", code]]):
            v = {"name": name, "default_code": code, "uom_id": uom[u], "company_id": False}
            if is_stock:
                v.update({"type": "consu", "is_storable": True, "tracking": "lot" if batch else "none",
                          "categ_id": cat_ids[cat_of.get(code, "Finished goods")]})
            else:
                v.update({"type": "service", "property_account_expense_id": acc(o, "2010" if code == "ELECTRICITY" else "9430")})
            o.create("product.template", v)
    for s in SUPPLIERS:
        ensure(o, "res.partner", [["name", "=", s]], {"name": s, "is_company": True, "supplier_rank": 1})
    for n, cur in CUSTOMERS:
        pid = ensure(o, "res.partner", [["name", "=", n]], {"name": n, "is_company": True, "customer_rank": 1})
        if cur == "USD":
            o.write("res.partner", pid, {"property_account_receivable_id": acc(o, "4011")})
    ensure(o, "product.pricelist", [["name", "=", "Export USD"]], {"name": "Export USD", "currency_id": usd, "company_id": cid})
    # inventory-adjustment location books to the temporary opening account during migration
    o.write("stock.location", loc(o, "Inventory adjustment"), {"valuation_account_id": acc(o, "TMP0")})
    log("MD", "masters", True, {"locations": len(WAREHOUSES), "items": len(ITEMS), "suppliers": len(SUPPLIERS),
                                "customers": len(CUSTOMERS)})


def opening(o):
    cid = ctx(o)
    tmp = acc(o, "TMP0")
    def stock():
        out = []
        for item, wname, qty, rate, batch in OPENING["stock"]:
            p = prod(o, item)
            have = o.search_read("stock.quant", [["product_id", "=", p], ["location_id", "=", loc(o, wname)]], ["quantity"])
            if sum(h["quantity"] for h in have) > 0:
                out.append("existing"); continue
            o.write("product.product", p, {"standard_price": float(rate)})
            v = {"product_id": p, "location_id": loc(o, wname), "inventory_quantity": float(qty),
                 "accounting_date": OPENING_DATE}
            if batch:
                v["lot_id"] = ensure(o, "stock.lot", [["name", "=", batch]], {"name": batch, "product_id": p, "company_id": cid})
            q = o.x("stock.quant", "create", [v])
            q = q[0] if isinstance(q, list) else q
            o.x("stock.quant", "action_apply_inventory", [q])
            out.append(q)
        return out
    once("s2_stock", stock)
    sv = o.search_read("account.move.line", [["account_id", "in", [acc(o, "1010"), acc(o, "2810")]],
                                             ["date", "=", OPENING_DATE], ["parent_state", "=", "posted"]], ["debit", "account_id"])
    log("S2", "opening_stock_valued_at_opening_date", abs(sum(l["debit"] for l in sv) - 385e6) < 0.01,
        {"lines": [(l["account_id"][1][:12], l["debit"]) for l in sv]})
    def inv(kind, partner, ref, amt):
        m = o.create("account.move", {"move_type": kind, "partner_id": o.one("res.partner", [["name", "=", partner]])["id"],
             "invoice_date": OPENING_DATE, "date": OPENING_DATE, "ref": ref,
             "invoice_line_ids": [(0, 0, {"name": f"Opening balance {ref}", "quantity": 1, "price_unit": float(amt),
                                          "account_id": tmp, "tax_ids": [(6, 0, [])], "analytic_distribution": dist(o, "ADM")})]})
        o.x("account.move", "action_post", [m])
        return m
    for p, ref, amt in OPENING["ar"]:
        once(f"s2_{ref}", lambda: inv("out_invoice", p, ref, amt))
    for p, ref, amt in OPENING["ap"]:
        once(f"s2_{ref}", lambda: inv("in_invoice", p, ref, amt))
    log("S2", "opening_ar_ap_by_document", True, {"ar": state.get("s2_OB-INV-001"), "ap": state.get("s2_OB-BILL-001")})
    def assets():
        misc = o.one("account.journal", [["type", "=", "general"], ["company_id", "=", cid]])["id"]
        prof = ensure(o, "account.asset.profile", [["name", "=", "Machinery"]], {"name": "Machinery", "company_id": cid,
            "account_asset_id": acc(o, "0130"), "account_depreciation_id": acc(o, "0230"),
            "account_expense_depreciation_id": acc(o, "9436"), "journal_id": misc, "method_number": 10, "method_period": "year"})
        ids = []
        for name, b, cost, accdep in OPENING["assets"]:
            a = o.create("account.asset", {"name": name, "profile_id": prof, "purchase_value": float(cost),
                         "date_start": "2022-01-01", "company_id": cid, "analytic_distribution": dist(o, b)})
            o.create("account.asset.line", {"asset_id": a, "type": "depreciate", "line_date": OPENING_DATE,
                     "amount": float(accdep), "init_entry": True, "name": "Accumulated depreciation migrated"})
            o.x("account.asset", "validate", [a])
            ids.append(a)
        return ids
    try:
        aids = once("s2_assets", assets)
        rows = o.search_read("account.asset", [["id", "in", aids]], ["name", "purchase_value", "value_depreciated",
                                                                    "value_residual", "state"])
        log("S2", "fixed_asset_cards", all(r["state"] == "open" for r in rows), rows)
    except OdooError as e:
        log("S2", "fixed_asset_cards", False, str(e)[:400])
    def je():
        usd = o.one("res.currency", [["name", "=", "USD"]])["id"]
        L = lambda a, d, c, **k: (0, 0, {"account_id": acc(o, a), "debit": d, "credit": c, "name": "Opening balance",
                                         "analytic_distribution": dist(o, "ADM"), **k})
        m = o.create("account.move", {"move_type": "entry", "date": OPENING_DATE, "ref": "S2 opening balances",
            "journal_id": o.one("account.journal", [["type", "=", "general"], ["company_id", "=", cid]])["id"],
            "line_ids": [L("0130", 900e6, 0), L("0230", 0, 180e6), L("5110", 200e6, 0), L("5010", 5e6, 0),
                         L("5210", 120e6, 0, currency_id=usd, amount_currency=float(OPENING["usd_bank"])),
                         L("8330", 0, float(OPENING["capital"])), L("8710", 0, float(OPENING["retained"])),
                         L("TMP0", 405e6, 0)]})
        o.x("account.move", "action_post", [m])
        return m
    once("s2_je", je)
    bal = sum(l["debit"] - l["credit"] for l in o.search_read("account.move.line", [["account_id", "=", tmp],
              ["parent_state", "=", "posted"]], ["debit", "credit"]))
    log("S2", "temporary_account_cleared", abs(bal) < 0.01, {"temporary_balance": bal})


if __name__ == "__main__":
    o = Odoo()
    masters(o)
    opening(o)
