"""S10 API integration + approval workflow + webhook, S11 roles/permissions/reversal, S6 stock count (ERPNext)."""
import sys, time, json, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from client import Frappe, FrappeError, log, EVID
from s1_setup import acc, C, ABBR
from s2_masters_opening import wh, cc, ensure
from s3_s7_transactions import once, submit_new, state

PWD = "PoC-Only-Pass1!"  # local PoC users only
USERS = {"integration@poc.local": ["Accounts User"], "accountant@poc.local": ["Accounts User"],
         "chief@poc.local": ["Accounts Manager", "Accounts User"], "auditor@poc.local": ["Auditor"],
         "storekeeper@poc.local": ["Stock User"]}


def users(f):
    for email, roles in USERS.items():
        if not f.exists("User", [["name", "=", email]]):
            f.insert({"doctype": "User", "email": email, "first_name": email.split("@")[0].title(),
                      "send_welcome_email": 0, "new_password": PWD, "user_type": "System User",
                      "roles": [{"role": r} for r in roles]})
    ensure(f, "User Permission", [["user", "=", "storekeeper@poc.local"], ["allow", "=", "Warehouse"]],
           {"user": "storekeeper@poc.local", "allow": "Warehouse", "for_value": wh("Yarn store"), "apply_to_all_doctypes": 1})
    log("S11", "users_and_roles", True, USERS)


def workflow(f):
    for st, style in [("Draft", ""), ("Pending Approval", "Warning"), ("Approved", "Success"), ("Rejected", "Danger")]:
        ensure(f, "Workflow State", [["name", "=", st]], {"workflow_state_name": st, "style": style})
    for a in ("Submit for Approval", "Approve", "Reject"):
        ensure(f, "Workflow Action Master", [["name", "=", a]], {"workflow_action_name": a})
    ensure(f, "Workflow", [["name", "=", "PI Approval"]], {
        "workflow_name": "PI Approval", "document_type": "Purchase Invoice", "is_active": 1,
        "workflow_state_field": "workflow_state", "send_email_alert": 0,
        "states": [{"state": "Draft", "doc_status": "0", "allow_edit": "Accounts User"},
                   {"state": "Pending Approval", "doc_status": "0", "allow_edit": "Accounts Manager"},
                   {"state": "Approved", "doc_status": "1", "allow_edit": "Accounts Manager"},
                   {"state": "Rejected", "doc_status": "0", "allow_edit": "Accounts User"}],
        "transitions": [{"state": "Draft", "action": "Submit for Approval", "next_state": "Pending Approval",
                         "allowed": "Accounts User", "allow_self_approval": 1},
                        {"state": "Pending Approval", "action": "Approve", "next_state": "Approved",
                         "allowed": "Accounts Manager", "allow_self_approval": 0},
                        {"state": "Pending Approval", "action": "Reject", "next_state": "Rejected",
                         "allowed": "Accounts Manager", "allow_self_approval": 0}]})
    log("S11", "approval_workflow_configured", True, "Draft -> Pending Approval (Accounts User) -> Approved (Accounts Manager)")


def expect_denied(scn, step, fn):
    try:
        res = fn()
        return log(scn, step, False, {"unexpected_success": str(res)[:200]})
    except FrappeError as e:
        return log(scn, step, True, {"denied": str(e)[:240]})


def s10_s11(f):
    f.update("Accounts Settings", "Accounts Settings", {"check_supplier_invoice_uniqueness": 1})
    users(f)
    workflow(f)
    # Run-1 finding: a workflow does not remove the role's Submit right -> align permissions before go-live.
    for ptype in ("submit", "cancel", "amend"):
        f.call("frappe.core.page.permission_manager.permission_manager.update", doctype="Purchase Invoice",
               role="Accounts User", permlevel=0, ptype=ptype, value=0)
    log("S11", "accounts_user_submit_cancel_removed_on_PI", True, "aligned with workflow")
    ensure(f, "Webhook", [["webhook_doctype", "=", "Purchase Invoice"]], {
        "__newname": "PI submitted to 2B hub", "name": "PI submitted to 2B hub",
        "webhook_doctype": "Purchase Invoice", "webhook_docevent": "on_submit", "enabled": 1,
        "request_url": f"http://twob-erpnext-webhook:8095/erpnext/{f.site}/purchase-invoice-submitted",
        "request_method": "POST", "request_structure": "JSON",
        "webhook_json": '{"name": "{{ doc.name }}", "supplier": "{{ doc.supplier }}", "bill_no": "{{ doc.bill_no }}", '
                        '"grand_total": {{ doc.grand_total }}, "workflow_state": "{{ doc.workflow_state }}"}'})
    # integration user authenticates with an API token (no password)
    keys = once("s10_api_keys", lambda: {"key": f.get("User", "integration@poc.local").get("api_key") or None,
        "secret": f.call("frappe.core.doctype.user.user.generate_keys", user="integration@poc.local")["api_secret"]})
    if not keys["key"]:
        keys["key"] = f.get("User", "integration@poc.local")["api_key"]
        state["s10_api_keys"] = keys
    api = Frappe(user=None); api.use_token(keys["key"], keys["secret"])
    tax = f.get("Purchase Taxes and Charges Template", f"VAT 12% purchase - {ABBR}")["taxes"]
    doc = {"doctype": "Purchase Invoice", "company": C, "supplier": "Agro Supply MChJ", "posting_date": "2026-11-26",
           "set_posting_time": 1, "bill_no": "EXT-API-0001", "bill_date": "2026-11-26", "due_date": "2026-12-10",
           "taxes_and_charges": f"VAT 12% purchase - {ABBR}", "taxes": [{k: t[k] for k in
           ("charge_type", "account_head", "rate", "description", "category", "add_deduct_tax")} for t in tax],
           "items": [{"item_code": "TRANSPORT", "qty": 1, "rate": 5e6, "expense_account": acc("9430"),
                      "cost_center": cc("AGR")}]}
    pi = once("s10_api_pi", lambda: api.insert(dict(doc))["name"])
    log("S10", "api_token_creates_draft", f.get("Purchase Invoice", pi)["docstatus"] == 0,
        {"pi": pi, "owner": f.get("Purchase Invoice", pi)["owner"]})
    expect_denied("S10", "idempotent_retry_rejected_duplicate_bill_no", lambda: api.insert(dict(doc)))
    acct = Frappe(user="accountant@poc.local", pwd=PWD)
    chief = Frappe(user="chief@poc.local", pwd=PWD)
    if f.get("Purchase Invoice", pi)["workflow_state"] in (None, "", "Draft"):
        api.call("frappe.model.workflow.apply_workflow", doc=api.get("Purchase Invoice", pi), action="Submit for Approval")
    expect_denied("S11", "accountant_cannot_submit_pending_invoice", lambda: acct.submit("Purchase Invoice", pi))
    expect_denied("S11", "accountant_cannot_approve", lambda: acct.call("frappe.model.workflow.apply_workflow",
                  doc=acct.get("Purchase Invoice", pi), action="Approve"))
    if f.get("Purchase Invoice", pi)["docstatus"] == 0:
        chief.call("frappe.model.workflow.apply_workflow", doc=chief.get("Purchase Invoice", pi), action="Approve")
    d = f.get("Purchase Invoice", pi)
    poster = (f.get_list("GL Entry", [["voucher_no", "=", pi]], ["owner"], limit=1) or [{"owner": None}])[0]["owner"]
    log("S10", "approved_by_chief_and_posted", d["docstatus"] == 1 and d["workflow_state"] == "Approved"
        and poster == "chief@poc.local", {"pi": pi, "state": d["workflow_state"], "grand_total": d["grand_total"],
                                          "gl_posted_by": poster})
    hooks = []
    for _ in range(20):
        p = EVID.parent / "webhooks.jsonl"
        hooks = [json.loads(l) for l in p.read_text().splitlines() if f"{f.site}/purchase-invoice-submitted" in l
                 and pi in l] if p.exists() else []
        if hooks: break
        time.sleep(2)
    log("S10", "webhook_delivered", bool(hooks), hooks[-1]["body"] if hooks else
        f.get_list("Webhook Request Log", [], ["name", "error", "response"], limit=3))

    # S11 — posted documents cannot be edited; auditor read-only; storekeeper restricted
    expect_denied("S11", "accountant_cannot_edit_posted_invoice",
                  lambda: acct.update("Purchase Invoice", state["s3_pi_diesel"], {"bill_no": "CHANGED"}))
    aud = Frappe(user="auditor@poc.local", pwd=PWD)
    n = len(aud.get_list("GL Entry", [["company", "=", C]], ["name"]))
    log("S11", "auditor_can_read_ledger", n > 0, {"gl_rows_visible": n})
    expect_denied("S11", "auditor_cannot_create_journal", lambda: aud.insert({"doctype": "Journal Entry", "company": C,
        "posting_date": "2026-11-27", "accounts": [{"account": acc("9430"), "debit_in_account_currency": 1, "cost_center": cc("ADM")},
        {"account": acc("5010"), "credit_in_account_currency": 1, "cost_center": cc("ADM")}]}))
    sk = Frappe(user="storekeeper@poc.local", pwd=PWD)
    whs = {r["warehouse"] for r in sk.get_list("Stock Ledger Entry", [], ["warehouse"])}
    log("S11", "storekeeper_sees_only_own_warehouse", whs == {wh("Yarn store")}, {"visible_warehouses": sorted(whs)})
    expect_denied("S11", "storekeeper_cannot_open_other_warehouse", lambda: sk.get("Warehouse", wh("Raw cotton yard")))

    # correction by reversal: erroneous JE posted then cancelled
    je = once("s11_wrong_je", lambda: chief.insert({"doctype": "Journal Entry", "company": C, "posting_date": "2026-11-27",
        "user_remark": "S11 erroneous entry (to be reversed)", "docstatus": 1,
        "accounts": [{"account": acc("9430"), "debit_in_account_currency": 1e6, "cost_center": cc("ADM")},
                     {"account": acc("5010"), "credit_in_account_currency": 1e6, "cost_center": cc("ADM")}]})["name"])
    if f.get("Journal Entry", je)["docstatus"] == 1:
        chief.cancel("Journal Entry", je)
    gle = f.get_list("GL Entry", [["voucher_no", "=", je]], ["account", "debit", "credit", "is_cancelled", "creation"])
    versions = f.get_list("Version", [["ref_doctype", "=", "Journal Entry"], ["docname", "=", je]], ["name", "owner"])
    net = sum(g["debit"] - g["credit"] for g in gle)
    log("S11", "correction_by_reversal_keeps_trail", len(gle) >= 4 and abs(net) < 0.01 and versions,
        {"je": je, "gl_rows": len(gle), "net": net, "versions": len(versions),
         "rows": [(g["account"][:4], g["debit"], g["credit"], g["is_cancelled"]) for g in gle]})
    # can a privileged user delete the cancelled voucher (and its ledger trail)?
    try:
        chief.call("frappe.client.delete", doctype="Journal Entry", name=je)
        left = f.get_list("GL Entry", [["voucher_no", "=", je]], ["name"])
        log("S11", "cancelled_voucher_delete_control", False,
            {"finding": "Accounts Manager CAN delete a cancelled JE", "gl_rows_left": len(left),
             "deleted_documents_log": f.get_list("Deleted Document", [["deleted_name", "=", je]], ["name"])})
    except FrappeError as e:
        log("S11", "cancelled_voucher_delete_control", True, {"denied": str(e)[:200]})


def s6_count(f):
    sr = once("s6_count", lambda: submit_new(f, {"doctype": "Stock Reconciliation", "company": C,
        "purpose": "Stock Reconciliation", "posting_date": "2026-11-28", "set_posting_time": 1, "posting_time": "18:00:00",
        "expense_account": acc("9430"), "cost_center": cc("SPN"),
        "items": [{"item_code": "YARN-30-1", "warehouse": wh("Yarn store"), "qty": 1990, "valuation_rate": 45000}]}))
    gle = f.get_list("GL Entry", [["voucher_no", "=", sr], ["is_cancelled", "=", 0]], ["account", "debit", "credit"])
    loss = sum(g["debit"] for g in gle if g["account"] == acc("9430"))
    log("S6", "stock_count_variance_posted", abs(loss - 450000) < 0.01, {"sr": sr, "gl": gle})
    # batch traceability: where did opening batch RC-OB-I go?
    trace = f.get_list("Stock Ledger Entry", [["item_code", "=", "RAW-COTTON"], ["is_cancelled", "=", 0]],
                       ["voucher_type", "voucher_no", "warehouse", "actual_qty", "posting_date", "serial_and_batch_bundle"],
                       order_by="posting_date asc, creation asc")
    log("S6", "batch_trace_raw_cotton", len(trace) >= 4, trace)


if __name__ == "__main__":
    f = Frappe()
    s10_s11(f)
    s6_count(f)
