"""S11b — re-test approval control after aligning role permissions with the workflow (ERPNext)."""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from client import Frappe, FrappeError, log
from s1_setup import acc, C, ABBR
from s2_masters_opening import cc
from s3_s7_transactions import once, state
from s6_s10_s11 import PWD, expect_denied

f = Frappe()
if f.site == "t1.localhost": log("S11", "CORRECTION_previous_approval_result", False, {
    "pi": state["s10_api_pi"], "finding": "Accounts User submitted the Pending Approval invoice via API "
    "frappe.client.submit; Frappe auto-set workflow_state=Approved and posted GL as accountant@poc.local. "
    "The earlier 'approved_by_chief_and_posted' PASS was wrong: the chief never approved it.",
    "cause": "Workflow does not remove the role's Submit permission; Accounts User keeps submit on Purchase Invoice."})

PM = "frappe.core.page.permission_manager.permission_manager.update"
for ptype in ("submit", "cancel", "amend"):
    f.call(PM, doctype="Purchase Invoice", role="Accounts User", permlevel=0, ptype=ptype, value=0)
log("S11", "hardening_remove_submit_cancel_from_accounts_user", True, "Purchase Invoice: submit/cancel/amend = 0 for Accounts User")

keys = state["s10_api_keys"]
api = Frappe(user=None); api.use_token(keys["key"], keys["secret"])
acct = Frappe(user="accountant@poc.local", pwd=PWD)
chief = Frappe(user="chief@poc.local", pwd=PWD)
tax = f.get("Purchase Taxes and Charges Template", f"VAT 12% purchase - {ABBR}")["taxes"]
pi2 = once("s11b_pi", lambda: api.insert({"doctype": "Purchase Invoice", "company": C, "supplier": "Agro Supply MChJ",
    "posting_date": "2026-11-26", "set_posting_time": 1, "bill_no": "EXT-API-0002", "bill_date": "2026-11-26",
    "due_date": "2026-12-10", "items": [{"item_code": "TRANSPORT", "qty": 1, "rate": 2e6,
    "expense_account": acc("9430"), "cost_center": cc("AGR")}]})["name"])
if f.get("Purchase Invoice", pi2)["workflow_state"] in (None, "", "Draft"):
    api.call("frappe.model.workflow.apply_workflow", doc=api.get("Purchase Invoice", pi2), action="Submit for Approval")
expect_denied("S11", "after_hardening_accountant_cannot_submit_pending", lambda: acct.submit("Purchase Invoice", pi2))
expect_denied("S11", "after_hardening_integration_user_cannot_submit", lambda: api.submit("Purchase Invoice", pi2))
d = f.get("Purchase Invoice", pi2)
if d["workflow_state"] == "Pending Approval":
    chief.call("frappe.model.workflow.apply_workflow", doc=chief.get("Purchase Invoice", pi2), action="Reject")
d = f.get("Purchase Invoice", pi2)
gl = f.get_list("GL Entry", [["voucher_no", "=", pi2]], ["name"])
log("S11", "chief_rejects_no_ledger_effect", d["docstatus"] == 0 and d["workflow_state"] == "Rejected" and not gl,
    {"pi": pi2, "state": d["workflow_state"], "docstatus": d["docstatus"], "gl_rows": len(gl)})
