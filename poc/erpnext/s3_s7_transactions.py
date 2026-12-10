"""S3 procurement, S4 sales, S6 inventory, S7 production (ERPNext) — executed in posting-date order.
State of created documents is kept in evidence/state.json so the script is re-runnable."""
import json, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from common.dataset import GINNING, ginning_allocation, RATES
from client import Frappe, log, EVID
from s1_setup import acc, C, ABBR
from s2_masters_opening import wh, cc, ensure

STATE = EVID / "state.json"
state = json.loads(STATE.read_text()) if STATE.exists() else {}


def once(key, fn):
    if key not in state:
        state[key] = fn()
        STATE.write_text(json.dumps(state, indent=1))
    return state[key]


def mapped(f, method, source, **extra):
    doc = f.call(method, source_name=source)
    doc.update(extra)
    return doc


def submit_new(f, doc):
    doc["docstatus"] = 1
    return f.insert(doc)["name"]


def custom_fields(f):
    for fn, label, ft in [("physical_weight_kg", "Physical weight (kg)", "Float"),
                          ("moisture_pct", "Moisture %", "Float"), ("trash_pct", "Trash %", "Float"),
                          ("cotton_grade", "Cotton grade", "Data")]:
        ensure(f, "Custom Field", [["dt", "=", "Purchase Receipt Item"], ["fieldname", "=", fn]],
               {"dt": "Purchase Receipt Item", "fieldname": fn, "label": label, "fieldtype": ft, "insert_after": "qty"})
    log("S3", "custom_fields_conditioning", True, "physical weight, moisture, trash, grade on Purchase Receipt Item")


def s3(f):
    custom_fields(f)
    # raw cotton from farmer: physical 10,000 kg -> conditioned (zachyotniy) 9,500 kg
    po = once("s3_po_cotton", lambda: submit_new(f, {"doctype": "Purchase Order", "company": C, "supplier": "Fermer Olim",
        "transaction_date": "2026-11-02", "schedule_date": "2026-11-03", "cost_center": cc("GIN"),
        "items": [{"item_code": "RAW-COTTON", "qty": 9500, "rate": 8000, "warehouse": wh("Raw cotton yard"),
                   "schedule_date": "2026-11-03", "cost_center": cc("GIN")}]}))
    def pr_cotton():
        ensure(f, "Batch", [["name", "=", "RC-2611-I"]], {"batch_id": "RC-2611-I", "item": "RAW-COTTON"})
        d = mapped(f, "erpnext.buying.doctype.purchase_order.purchase_order.make_purchase_receipt", po,
                   posting_date="2026-11-03", set_posting_time=1)
        d["items"][0].update({"use_serial_batch_fields": 1, "batch_no": "RC-2611-I", "physical_weight_kg": 10000,
                              "moisture_pct": 4.0, "trash_pct": 1.0, "cotton_grade": "I"})
        return submit_new(f, d)
    pr = once("s3_pr_cotton", pr_cotton)
    pi = once("s3_pi_cotton", lambda: submit_new(f, mapped(f,
        "erpnext.stock.doctype.purchase_receipt.purchase_receipt.make_purchase_invoice", pr,
        posting_date="2026-11-03", set_posting_time=1, bill_no="FO-2611-01", bill_date="2026-11-03", due_date="2026-11-10")))
    log("S3", "raw_cotton_PO_PR_PI", True, {"po": po, "pr": pr, "pi": pi})
    # diesel with VAT 12%
    po2 = once("s3_po_diesel", lambda: submit_new(f, {"doctype": "Purchase Order", "company": C,
        "supplier": "Agro Supply MChJ", "transaction_date": "2026-11-04", "schedule_date": "2026-11-04",
        "cost_center": cc("AGR"), "taxes_and_charges": f"VAT 12% purchase - {ABBR}",
        "taxes": f.get("Purchase Taxes and Charges Template", f"VAT 12% purchase - {ABBR}")["taxes"],
        "items": [{"item_code": "DIESEL", "qty": 2000, "rate": 12000, "warehouse": wh("Materials store"),
                   "schedule_date": "2026-11-04", "cost_center": cc("AGR")}]}))
    pr2 = once("s3_pr_diesel", lambda: submit_new(f, mapped(f,
        "erpnext.buying.doctype.purchase_order.purchase_order.make_purchase_receipt", po2,
        posting_date="2026-11-04", set_posting_time=1)))
    pi2 = once("s3_pi_diesel", lambda: submit_new(f, mapped(f,
        "erpnext.stock.doctype.purchase_receipt.purchase_receipt.make_purchase_invoice", pr2,
        posting_date="2026-11-04", set_posting_time=1, bill_no="AS-2611-07", bill_date="2026-11-04", due_date="2026-11-20")))
    log("S3", "diesel_PO_PR_PI_vat12", True, {"po": po2, "pr": pr2, "pi": pi2,
        "grand_total": f.get("Purchase Invoice", pi2)["grand_total"]})
    ob_pi = f.get_list("Purchase Invoice", [["bill_no", "=", "OB-BILL-001"], ["docstatus", "=", 1]])[0]["name"]
    pe = once("s3_payment_farmer", lambda: submit_new(f, {"doctype": "Payment Entry", "company": C,
        "payment_type": "Pay", "posting_date": "2026-11-05", "party_type": "Supplier", "party": "Fermer Olim",
        "paid_from": acc("5110"), "paid_to": acc("6010"), "paid_amount": 106e6, "received_amount": 106e6,
        "source_exchange_rate": 1, "target_exchange_rate": 1, "reference_no": "PP-0001", "reference_date": "2026-11-05",
        "cost_center": cc("GIN"),
        "references": [{"reference_doctype": "Purchase Invoice", "reference_name": ob_pi, "allocated_amount": 30e6},
                       {"reference_doctype": "Purchase Invoice", "reference_name": pi, "allocated_amount": 76e6}]}))
    out = {d["name"]: d["outstanding_amount"] for d in
           f.get_list("Purchase Invoice", [["supplier", "=", "Fermer Olim"]], ["name", "outstanding_amount"])}
    log("S3", "payment_allocated_to_invoices", all(v == 0 for v in out.values()), {"pe": pe, "outstanding": out})


def s6_transfer(f):
    se = once("s6_transfer", lambda: submit_new(f, {"doctype": "Stock Entry", "company": C,
        "stock_entry_type": "Material Transfer", "posting_date": "2026-11-10", "set_posting_time": 1,
        "items": [{"item_code": "RAW-COTTON", "qty": 10000, "s_warehouse": wh("Raw cotton yard"),
                   "t_warehouse": wh("Gin floor"), "use_serial_batch_fields": 1, "batch_no": "RC-OB-I",
                   "cost_center": cc("GIN")}]}))
    log("S6", "warehouse_transfer_with_batch", True, se)


def s7(f):
    el = once("s7_electricity_pi", lambda: submit_new(f, {"doctype": "Purchase Invoice", "company": C,
        "supplier": "Hududiy Elektr Tarmoqlari", "posting_date": "2026-11-14", "set_posting_time": 1,
        "bill_no": "HET-2611", "bill_date": "2026-11-14", "due_date": "2026-11-30",
        "items": [{"item_code": "ELECTRICITY", "qty": 1, "rate": 4e6, "expense_account": acc("2010"),
                   "cost_center": cc("GIN")}]}))
    total, alloc = ginning_allocation()
    pct = {k: float(v / total * 100) for k, v in alloc.items()}
    def bom():
        outs = {i: (q, p) for i, q, p in GINNING["outputs"]}
        return submit_new(f, {"doctype": "BOM", "company": C, "item": "FIBER", "quantity": float(outs["FIBER"][0]),
            "is_active": 1, "is_default": 1, "rm_cost_as_per": "Valuation Rate", "with_operations": 0,
            "items": [{"item_code": "RAW-COTTON", "qty": float(GINNING["input_qty"]), "rate": float(GINNING["input_rate"]),
                       "source_warehouse": wh("Gin floor")}],
            "secondary_items": [
                {"item_code": "SEED", "secondary_item_type": "Co-Product", "qty": float(outs["SEED"][0]),
                 "stock_qty": float(outs["SEED"][0]), "cost_allocation_per": pct["SEED"],
                 "valuation_type": "% of Component Cost"},
                {"item_code": "LINTER", "secondary_item_type": "Co-Product", "qty": float(outs["LINTER"][0]),
                 "stock_qty": float(outs["LINTER"][0]), "cost_allocation_per": pct["LINTER"],
                 "valuation_type": "% of Component Cost"},
                {"item_code": "GIN-WASTE", "secondary_item_type": "Scrap", "qty": float(outs["GIN-WASTE"][0]),
                 "stock_qty": float(outs["GIN-WASTE"][0]), "cost": 0,
                 # Finding: an invalid rm_cost_as_per value gives HTTP 500 UnboundLocalError instead of a validation message (v16.62)
                 "valuation_type": "Manual"}]})
    b = once("s7_bom", bom)
    bd = f.get("BOM", b)
    log("S7", "bom_with_coproducts", True, {"bom": b, "fg_alloc_pct": bd.get("cost_allocation_per"),
        "secondary": [(s["item_code"], s["secondary_item_type"], s.get("cost_allocation_per")) for s in bd.get("secondary_items", [])],
        "requested_pct": pct})
    wo = once("s7_work_order", lambda: submit_new(f, {"doctype": "Work Order", "company": C, "production_item": "FIBER",
        "bom_no": b, "qty": float(GINNING["outputs"][0][1]), "skip_transfer": 1,
        "source_warehouse": wh("Gin floor"), "wip_warehouse": wh("Gin floor"), "fg_warehouse": wh("Fiber store"),
        "planned_start_date": "2026-11-15 08:00:00"}))
    def manufacture():
        se = f.call("erpnext.manufacturing.doctype.work_order.work_order.make_stock_entry",
                    work_order_id=wo, purpose="Manufacture", qty=float(GINNING["outputs"][0][1]))
        se.update({"posting_date": GINNING["date"], "set_posting_time": 1, "posting_time": "18:00:00"})
        for r in se["items"]:
            if r["item_code"] == "RAW-COTTON":
                r.update({"use_serial_batch_fields": 1, "batch_no": "RC-OB-I"})
            if r["item_code"] == "SEED":
                r["t_warehouse"] = wh("Seed store")
            r["cost_center"] = cc("GIN")
        se["additional_costs"] = [{"expense_account": acc("2010"), "description": "Electricity Nov (HET-2611)",
                                   "amount": float(GINNING["processing_cost"])}]
        return submit_new(f, se)
    se = once("s7_manufacture", manufacture)
    sed = f.get("Stock Entry", se)
    got = {r["item_code"]: (r["qty"], r["valuation_rate"], r["amount"]) for r in sed["items"] if r.get("t_warehouse")}
    diffs = {i: round(got.get(i, (0, 0, 0))[2] - float(alloc[i]), 2) for i in alloc}
    ok = all(abs(d) <= 1.0 for d in diffs.values())
    log("S7", "ginning_joint_cost_allocation", ok, {"stock_entry": se, "outputs(qty,rate,amount)": got,
        "diff_vs_oracle_uzs": diffs, "yield_fiber_pct": round(got.get("FIBER", (0,))[0] / float(GINNING["input_qty"]) * 100, 2)})


def s4(f):
    so = once("s4_so_uzs", lambda: submit_new(f, {"doctype": "Sales Order", "company": C, "customer": "Textile Trade MChJ",
        "transaction_date": "2026-11-19", "delivery_date": "2026-11-20", "cost_center": cc("SPN"),
        "taxes_and_charges": f"VAT 12% - {ABBR}", "taxes": f.get("Sales Taxes and Charges Template", f"VAT 12% - {ABBR}")["taxes"],
        "items": [{"item_code": "YARN-30-1", "qty": 2000, "rate": 60000, "warehouse": wh("Yarn store"),
                   "delivery_date": "2026-11-20", "cost_center": cc("SPN")}]}))
    dn = once("s4_dn_uzs", lambda: submit_new(f, mapped(f, "erpnext.selling.doctype.sales_order.sales_order.make_delivery_note",
        so, posting_date="2026-11-20", set_posting_time=1)))
    si = once("s4_si_uzs", lambda: submit_new(f, mapped(f, "erpnext.stock.doctype.delivery_note.delivery_note.make_sales_invoice",
        dn, posting_date="2026-11-20", set_posting_time=1, due_date="2026-11-30")))
    log("S4", "domestic_SO_DN_SI_vat12", True, {"so": so, "dn": dn, "si": si, "grand_total": f.get("Sales Invoice", si)["grand_total"]})
    so2 = once("s4_so_usd", lambda: submit_new(f, {"doctype": "Sales Order", "company": C, "customer": "Global Yarn LLC",
        "currency": "USD", "conversion_rate": float(RATES["2026-11-20"]), "transaction_date": "2026-11-19",
        "delivery_date": "2026-11-20", "cost_center": cc("SPN"),
        "items": [{"item_code": "YARN-30-1", "qty": 1000, "rate": 5.5, "warehouse": wh("Yarn store"),
                   "delivery_date": "2026-11-20", "cost_center": cc("SPN")}]}))
    dn2 = once("s4_dn_usd", lambda: submit_new(f, mapped(f, "erpnext.selling.doctype.sales_order.sales_order.make_delivery_note",
        so2, posting_date="2026-11-20", set_posting_time=1, conversion_rate=float(RATES["2026-11-20"]))))
    si2 = once("s4_si_usd", lambda: submit_new(f, mapped(f, "erpnext.stock.doctype.delivery_note.delivery_note.make_sales_invoice",
        dn2, posting_date="2026-11-20", set_posting_time=1, due_date="2026-12-20", conversion_rate=float(RATES["2026-11-20"]))))
    s = f.get("Sales Invoice", si2)
    log("S4", "export_SO_DN_SI_usd", s["debit_to"] == acc("4011") and abs(s["base_grand_total"] - 66_550_000) < 0.01,
        {"so": so2, "dn": dn2, "si": si2, "grand_total_usd": s["grand_total"], "base_grand_total": s["base_grand_total"],
         "rate": s["conversion_rate"], "debit_to": s["debit_to"]})


if __name__ == "__main__":
    f = Frappe()
    steps = {"s3": s3, "s6t": s6_transfer, "s7": s7, "s4": s4}
    for k in (sys.argv[1:] or steps):
        steps[k](f)
