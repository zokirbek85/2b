"""S3 procurement, S6 transfer, S7 production, S4 sales (Odoo 19 CE + OCA) — same data as ERPNext run."""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from common.dataset import GINNING, ginning_allocation, RATES
from oclient import Odoo, OdooError, log
from s2_masters_opening import ctx, acc, bu, dist, ensure, loc, prod, once, state


def partner(o, n): return o.one("res.partner", [["name", "=", n]])["id"]
def journal(o, code): return o.one("account.journal", [["code", "=", code], ["company_id", "=", ctx(o)]])["id"]
def tax(o, use, amount, name=None):
    d = [["company_id", "=", ctx(o)], ["type_tax_use", "=", use], ["amount", "=", amount]]
    if name: d.append(["name", "=", name])
    return o.one("account.tax", d)["id"]


def validate_picking(o, pick, lines):
    """lines: {product_code: dict(qty=, lot=, lot_name=, src=, dest=)} — set done quantities then validate."""
    for mv in o.search_read("stock.move", [["picking_id", "=", pick]], ["id", "product_id", "move_line_ids"]):
        code = o.search_read("product.product", [["id", "=", mv["product_id"][0]]], ["default_code"])[0]["default_code"]
        spec = lines[code]
        o.write("stock.move.line", mv["move_line_ids"], {"quantity": 0}) if mv["move_line_ids"] else None
        ml = {"move_id": mv["id"], "picking_id": pick, "product_id": mv["product_id"][0], "quantity": spec["qty"],
              "location_id": spec["src"], "location_dest_id": spec["dest"]}
        if spec.get("lot"): ml["lot_id"] = spec["lot"]
        if spec.get("lot_name"): ml["lot_name"] = spec["lot_name"]
        if mv["move_line_ids"]:
            o.write("stock.move.line", mv["move_line_ids"][0], {k: v for k, v in ml.items() if k not in ("move_id", "picking_id", "product_id")})
            if len(mv["move_line_ids"]) > 1:
                o.x("stock.move.line", "unlink", mv["move_line_ids"][1:])
        else:
            o.create("stock.move.line", ml)
        o.write("stock.move", mv["id"], {"picked": True})
    res = o.x("stock.picking", "button_validate", [pick])
    st = o.search_read("stock.picking", [["id", "=", pick]], ["state"])[0]["state"]
    if st != "done":
        raise OdooError(f"picking {pick} not done: {st} {res}")
    return pick


def bill_from_po(o, po, date, ref):
    o.x("purchase.order", "action_create_invoice", [po])
    m = o.search_read("purchase.order", [["id", "=", po]], ["invoice_ids"])[0]["invoice_ids"][-1]
    o.write("account.move", m, {"invoice_date": date, "date": date, "ref": ref})
    o.x("account.move", "action_post", [m])
    return m


def custom_fields(o):
    mid = o.one("ir.model", [["model", "=", "stock.move"]])["id"]
    for fn, label, ft in [("x_physical_weight_kg", "Physical weight (kg)", "float"), ("x_moisture_pct", "Moisture %", "float"),
                          ("x_trash_pct", "Trash %", "float"), ("x_cotton_grade", "Cotton grade", "char")]:
        ensure(o, "ir.model.fields", [["model", "=", "stock.move"], ["name", "=", fn]],
               {"model_id": mid, "name": fn, "field_description": label, "ttype": ft, "state": "manual"})
    log("S3", "custom_fields_conditioning", True, "x_ fields on stock.move (no Studio needed via API)")


def s3(o):
    cid = ctx(o); custom_fields(o)
    yard, mats = loc(o, "Raw cotton yard"), loc(o, "Materials store")
    vend = o.one("stock.location", [["usage", "=", "supplier"]])["id"]
    def po_cotton():
        po = o.create("purchase.order", {"partner_id": partner(o, "Fermer Olim"), "date_order": "2026-11-02 09:00:00",
            "order_line": [(0, 0, {"product_id": prod(o, "RAW-COTTON"), "product_qty": 9500, "price_unit": 8000,
                                   "tax_ids": [(6, 0, [])], "analytic_distribution": dist(o, "GIN")})]})
        o.x("purchase.order", "button_confirm", [po]); return po
    po = once("s3_po_cotton", po_cotton)
    def rcpt():
        pick = o.search_read("purchase.order", [["id", "=", po]], ["picking_ids"])[0]["picking_ids"][0]
        mv = o.search_read("stock.move", [["picking_id", "=", pick]], ["id"])[0]["id"]
        o.write("stock.move", mv, {"x_physical_weight_kg": 10000, "x_moisture_pct": 4.0, "x_trash_pct": 1.0, "x_cotton_grade": "I"})
        return validate_picking(o, pick, {"RAW-COTTON": {"qty": 9500, "lot_name": "RC-2611-I", "src": vend, "dest": yard}})
    pick = once("s3_receipt_cotton", rcpt)
    bill = once("s3_bill_cotton", lambda: bill_from_po(o, po, "2026-11-03", "FO-2611-01"))
    log("S3", "raw_cotton_PO_receipt_bill", True, {"po": po, "picking": pick, "bill": bill})
    def po_diesel():
        p = o.create("purchase.order", {"partner_id": partner(o, "Agro Supply MChJ"), "date_order": "2026-11-04 09:00:00",
            "order_line": [(0, 0, {"product_id": prod(o, "DIESEL"), "product_qty": 2000, "price_unit": 12000,
                                   "tax_ids": [(6, 0, [tax(o, "purchase", 12)])], "analytic_distribution": dist(o, "AGR")})]})
        o.x("purchase.order", "button_confirm", [p]); return p
    po2 = once("s3_po_diesel", po_diesel)
    once("s3_receipt_diesel", lambda: validate_picking(o, o.search_read("purchase.order", [["id", "=", po2]], ["picking_ids"])[0]["picking_ids"][0],
         {"DIESEL": {"qty": 2000, "src": vend, "dest": mats}}))
    b2 = once("s3_bill_diesel", lambda: bill_from_po(o, po2, "2026-11-04", "AS-2611-07"))
    log("S3", "diesel_PO_receipt_bill_vat12", True, {"po": po2, "bill": b2,
        "amount_total": o.search_read("account.move", [["id", "=", b2]], ["amount_total"])[0]["amount_total"]})
    def pay():
        ob = state["s2_OB-BILL-001"]
        w = o.x("account.payment.register", "create", [{"payment_date": "2026-11-05", "journal_id": journal(o, "AUZS"),
                "group_payment": True}], context={"active_model": "account.move", "active_ids": [ob, bill]})
        w = w[0] if isinstance(w, list) else w
        r = o.x("account.payment.register", "action_create_payments", [w],
                context={"active_model": "account.move", "active_ids": [ob, bill]})
        return o.search_read("account.payment", [["partner_id", "=", partner(o, "Fermer Olim")]], ["id"])[-1]["id"]
    pid = once("s3_payment_farmer", pay)
    p = o.search_read("account.payment", [["id", "=", pid]], ["amount", "state", "move_id", "date"])[0]
    bills = o.search_read("account.move", [["id", "in", [state["s2_OB-BILL-001"], bill]]], ["name", "payment_state", "amount_residual"])
    log("S3", "payment_registered", abs(p["amount"] - 106e6) < 0.01, {"payment": p, "bills": bills})


def s6_transfer(o):
    def tr():
        it = o.one("stock.picking.type", [["code", "=", "internal"], ["company_id", "=", ctx(o)], ["active", "in", [True, False]]])
        if not it:
            raise OdooError("no internal picking type")
        o.write("stock.picking.type", it["id"], {"active": True})
        pick = o.create("stock.picking", {"picking_type_id": it["id"], "location_id": loc(o, "Raw cotton yard"),
            "location_dest_id": loc(o, "Gin floor"), "move_ids": [(0, 0, {"product_id": prod(o, "RAW-COTTON"),
            "product_uom_qty": 10000, "location_id": loc(o, "Raw cotton yard"), "location_dest_id": loc(o, "Gin floor")})]})
        o.x("stock.picking", "action_confirm", [pick])
        lot = o.one("stock.lot", [["name", "=", "RC-OB-I"]])["id"]
        return validate_picking(o, pick, {"RAW-COTTON": {"qty": 10000, "lot": lot, "src": loc(o, "Raw cotton yard"),
                                                         "dest": loc(o, "Gin floor")}})
    log("S6", "warehouse_transfer_with_lot", True, once("s6_transfer", tr))


def s7(o):
    cid = ctx(o)
    o.write("stock.location", o.one("stock.location", [["usage", "=", "production"], ["company_id", "=", cid]])["id"],
            {"valuation_account_id": acc(o, "2010")})
    def el():
        m = o.create("account.move", {"move_type": "in_invoice", "partner_id": partner(o, "Hududiy Elektr Tarmoqlari"),
            "invoice_date": "2026-11-14", "date": "2026-11-14", "ref": "HET-2611",
            "invoice_line_ids": [(0, 0, {"product_id": prod(o, "ELECTRICITY"), "quantity": 1, "price_unit": 4e6,
                "account_id": acc(o, "2010"), "tax_ids": [(6, 0, [])], "analytic_distribution": dist(o, "GIN")})]})
        o.x("account.move", "action_post", [m]); return m
    once("s7_electricity_bill", el)
    total, alloc = ginning_allocation()
    pct = {k: float(v / total * 100) for k, v in alloc.items()}
    outs = {i: q for i, q, _ in GINNING["outputs"]}
    def bom():
        tmpl = o.search_read("product.product", [["id", "=", prod(o, "FIBER")]], ["product_tmpl_id"])[0]["product_tmpl_id"][0]
        return o.create("mrp.bom", {"product_tmpl_id": tmpl, "product_qty": float(outs["FIBER"]), "type": "normal",
            "product_uom_id": o.ref("uom.product_uom_kgm"),
            "company_id": cid, "bom_line_ids": [(0, 0, {"product_id": prod(o, "RAW-COTTON"), "product_qty": float(GINNING["input_qty"])})],
            "byproduct_ids": [(0, 0, {"product_id": prod(o, "SEED"), "product_qty": float(outs["SEED"]), "cost_share": pct["SEED"]}),
                              (0, 0, {"product_id": prod(o, "LINTER"), "product_qty": float(outs["LINTER"]), "cost_share": pct["LINTER"]}),
                              (0, 0, {"product_id": prod(o, "GIN-WASTE"), "product_qty": float(outs["GIN-WASTE"]), "cost_share": 0})]})
    b = once("s7_bom", bom)
    bp = o.search_read("mrp.bom.byproduct", [["bom_id", "=", b]], ["product_id", "cost_share"])
    log("S7", "bom_with_byproducts", True, {"bom": b, "stored_cost_share": [(x["product_id"][1], x["cost_share"]) for x in bp],
                                             "requested_pct": pct})
    def mo():
        m = o.create("mrp.production", {"product_id": prod(o, "FIBER"), "product_qty": float(outs["FIBER"]), "bom_id": b,
             "product_uom_id": o.ref("uom.product_uom_kgm"),
             "location_src_id": loc(o, "Gin floor"), "location_dest_id": loc(o, "Fiber store"), "company_id": cid,
             "date_start": f"{GINNING['date']} 08:00:00",
             "extra_cost": float(GINNING["processing_cost"]) / float(outs["FIBER"])})
        o.x("mrp.production", "action_confirm", [m])
        lot = o.one("stock.lot", [["name", "=", "RC-OB-I"]])["id"]
        raw = o.search_read("stock.move", [["raw_material_production_id", "=", m]], ["id", "move_line_ids"])[0]
        if raw["move_line_ids"]:
            o.write("stock.move.line", raw["move_line_ids"], {"lot_id": lot, "quantity": float(GINNING["input_qty"]),
                                                              "location_id": loc(o, "Gin floor")})
        else:
            o.create("stock.move.line", {"move_id": raw["id"], "product_id": prod(o, "RAW-COTTON"), "lot_id": lot,
                     "quantity": float(GINNING["input_qty"]), "location_id": loc(o, "Gin floor"),
                     "location_dest_id": o.one("stock.location", [["usage", "=", "production"], ["company_id", "=", cid]])["id"]})
        o.write("stock.move", raw["id"], {"picked": True})
        for bm in o.search_read("stock.move", [["production_id", "=", m]], ["id", "product_id"]):
            if bm["product_id"][0] == prod(o, "SEED"):
                o.write("stock.move", bm["id"], {"location_dest_id": loc(o, "Seed store")})
        o.write("mrp.production", m, {"qty_producing": float(outs["FIBER"])})
        # Odoo dates stock valuation entries 'today' unless force_period_date is passed (not exposed in the UI)
        o.x("mrp.production", "button_mark_done", [m], context={"force_period_date": GINNING["date"]})
        return m
    m = once("s7_mo", mo)
    st = o.search_read("mrp.production", [["id", "=", m]], ["state", "name"])[0]
    vals = {}
    for mv in o.search_read("stock.move", [["production_id", "=", m], ["state", "=", "done"]], ["product_id", "quantity", "value"]):
        code = o.search_read("product.product", [["id", "=", mv["product_id"][0]]], ["default_code"])[0]["default_code"]
        vals[code] = (mv["quantity"], round(mv["value"], 2))
    diffs = {i: round(vals.get(i, (0, 0))[1] - float(alloc[i]), 2) for i in alloc}
    dates = sorted({l["date"] for l in o.search_read("account.move", [["ref", "ilike", st["name"]]], ["date"])})
    log("S7", "ginning_joint_cost_allocation", all(abs(d) <= 1.0 for d in diffs.values()),
        {"mo": st, "outputs(qty,value)": vals, "diff_vs_oracle_uzs": diffs, "accounting_dates": dates})


def s4(o):
    cid = ctx(o)
    yarn = loc(o, "Yarn store"); cust = o.one("stock.location", [["usage", "=", "customer"]])["id"]
    def sale(partner_name, price, taxes, pricelist=None, qty=2000):
        v = {"partner_id": partner(o, partner_name), "date_order": "2026-11-19 09:00:00", "company_id": cid,
             "order_line": [(0, 0, {"product_id": prod(o, "YARN-30-1"), "product_uom_qty": qty, "price_unit": price,
                                    "tax_ids": [(6, 0, taxes)], "analytic_distribution": dist(o, "SPN")})]}
        if pricelist: v["pricelist_id"] = pricelist
        so = o.create("sale.order", v); o.x("sale.order", "action_confirm", [so]); return so
    def deliver(so, qty):
        pick = o.search_read("sale.order", [["id", "=", so]], ["picking_ids"])[0]["picking_ids"][0]
        o.write("stock.picking", pick, {"location_id": yarn})
        return validate_picking(o, pick, {"YARN-30-1": {"qty": qty, "src": yarn, "dest": cust}})
    def invoice(so, date):
        w = o.x("sale.advance.payment.inv", "create", [{"advance_payment_method": "delivered"}],
                context={"active_model": "sale.order", "active_ids": [so]})
        w = w[0] if isinstance(w, list) else w
        o.x("sale.advance.payment.inv", "create_invoices", [w], context={"active_model": "sale.order", "active_ids": [so]})
        m = o.search_read("sale.order", [["id", "=", so]], ["invoice_ids"])[0]["invoice_ids"][-1]
        o.write("account.move", m, {"invoice_date": date, "date": date})
        o.x("account.move", "action_post", [m]); return m
    so = once("s4_so_uzs", lambda: sale("Textile Trade MChJ", 60000, [tax(o, "sale", 12)]))
    once("s4_dn_uzs", lambda: deliver(so, 2000))
    inv = once("s4_inv_uzs", lambda: invoice(so, "2026-11-20"))
    r = o.search_read("account.move", [["id", "=", inv]], ["amount_total", "name"])[0]
    log("S4", "domestic_SO_delivery_invoice_vat12", abs(r["amount_total"] - 134.4e6) < 0.01, {"so": so, "invoice": r})
    pl = o.one("product.pricelist", [["name", "=", "Export USD"]])["id"]
    so2 = once("s4_so_usd", lambda: sale("Global Yarn LLC", 5.5, [tax(o, "sale", 0, "0% EX")], pl, 1000))
    once("s4_dn_usd", lambda: deliver(so2, 1000))
    inv2 = once("s4_inv_usd", lambda: invoice(so2, "2026-11-20"))
    r2 = o.search_read("account.move", [["id", "=", inv2]], ["amount_total", "amount_total_signed", "currency_id", "name"])[0]
    recv = o.search_read("account.move.line", [["move_id", "=", inv2], ["account_id.account_type", "=", "asset_receivable"]], ["account_id"])
    log("S4", "export_SO_delivery_invoice_usd", abs(r2["amount_total_signed"] - 66_550_000) < 0.01 and
        recv and o.search_read("account.account", [["id", "=", recv[0]["account_id"][0]]], ["code"])[0]["code"] == "4011", {"so": so2, "invoice": r2, "receivable": recv})


if __name__ == "__main__":
    o = Odoo()
    steps = {"s3": s3, "s6t": s6_transfer, "s7": s7, "s4": s4}
    for k in (sys.argv[1:] or steps):
        steps[k](o)
