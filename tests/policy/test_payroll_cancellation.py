"""Sprint 1.3B / B3: end-to-end approved payroll cancellation, plus the PO's posting rules (2026-12-12).

A posted payroll is cancelled only as a whole, through an approved cancellation request on its
Payroll Entry: every salary slip is cancelled and kept (never deleted), every payroll journal entry
is reversed with ERPNext's immutable ledger (original ledger rows unchanged, reversal rows added),
all in one transaction. Any failure leaves the payroll fully posted, the approval unconsumed and a
committed "Cancellation Failed" entry in the hash-chained audit trail.
"""
import pytest
from frappe_client import SITE
from policy_lib import COMPANY, approve, bench_execute, denied, docstatus, ensure_rule, request
from test_payroll import approve_posting, masters, payroll, payroll_jes, run_payroll, slips  # noqa: F401
from test_payroll_failures import arm, assert_chain_ok, no_faults, snapshot  # noqa: F401

APPROVAL = "ApprovalRequiredError"
FAULT = "FaultInjected"
REASON = "wrong payment days in December"


def posted_payroll(s, admin, masters, bases, **kw):
	pe, _e = payroll(s, admin, masters, bases=bases, **kw)
	assert approve(s["hrm2"], request(s["hrm"], "Payroll Entry", pe)["request"])["posted"] is True
	r = approve_posting(s, pe)
	assert approve(s["cfo"], r["request"])["posted"] is True
	assert all(x["docstatus"] == 1 for x in slips(admin, pe))
	return pe


def ledger(admin, jes):
	return {g["name"]: g for g in admin.get_list(
		"GL Entry", [["voucher_type", "=", "Journal Entry"], ["voucher_no", "in", jes]],
		["name", "voucher_no", "account", "debit", "credit", "posting_date"], limit=0)}


def all_slips(admin, pe):
	return admin.get_list("Salary Slip", [["payroll_entry", "=", pe]], ["name", "docstatus"], limit=0)


def logs(admin, ref, action=None):
	flt = [["reference_name", "=", ref]] + ([["action", "=", action]] if action else [])
	return admin.get_list("TwoB Approval Log", flt, ["action", "user", "comment", "request"], limit=0)


def assert_still_posted(admin, pe, slip_names, jes, rows, before):
	assert snapshot(admin) == before, "a failed cancellation changed ledger or payroll rows"
	assert docstatus(admin, "Payroll Entry", pe) == 1
	assert {x["name"]: x["docstatus"] for x in all_slips(admin, pe)} == {n: 1 for n in slip_names}
	assert all(docstatus(admin, "Journal Entry", j) == 1 for j in jes)
	assert ledger(admin, jes).keys() == rows.keys(), "reversal rows left behind"


# --------------------------------------------------------------------------- end to end

def test_approved_cancellation_reverses_the_whole_payroll_and_keeps_the_originals(admin, s, masters):
	pe = posted_payroll(s, admin, masters, (5_100_000, 5_200_000, 5_300_000))
	slip_names = sorted(x["name"] for x in slips(admin, pe))
	jes = payroll_jes(admin, pe)
	original = ledger(admin, jes)
	assert original
	# nothing outside the approved 2B workflow can cancel it
	for sess in (s["hrm"], admin):
		denied(sess.call, "frappe.client.cancel", doctype="Payroll Entry", name=pe, exc=APPROVAL)
	denied(s["cfo"].call, "frappe.client.cancel", doctype="Payroll Entry", name=pe)  # no cancel right at all
	denied(s["hrm"].call, "run_doc_method", dt="Payroll Entry", dn=pe, method="_cancel")
	denied(request, s["hrs"], "Payroll Entry", pe, "Cancel", REASON)   # HR staff has no cancel right
	denied(request, admin, "Payroll Entry", pe, "Cancel", REASON)
	r = request(s["hrm"], "Payroll Entry", pe, "Cancel", REASON)
	assert r["levels"] == 2
	denied(approve, s["hrm"], r["request"], exc="SelfApprovalError")
	denied(approve, admin, r["request"])
	approve(s["hrm2"], r["request"])
	assert docstatus(admin, "Payroll Entry", pe) == 1  # first level only
	res = approve(s["cfo"], r["request"], "confirmed with HR")
	assert res["status"] == "Approved" and res["posted"] is True

	# every slip cancelled and kept; payroll entry and journal entries cancelled
	assert docstatus(admin, "Payroll Entry", pe) == 2
	assert {x["name"]: x["docstatus"] for x in all_slips(admin, pe)} == {n: 2 for n in slip_names}
	assert all(docstatus(admin, "Journal Entry", j) == 2 for j in jes)
	# original ledger rows unchanged; reversal rows added that net every account to zero
	after = ledger(admin, jes)
	for name, row in original.items():
		assert after[name]["debit"] == row["debit"] and after[name]["credit"] == row["credit"], name
	reversals = [g for n, g in after.items() if n not in original]
	assert len(reversals) == len(original)
	for acc in {g["account"] for g in original.values()}:
		assert sum(g["debit"] - g["credit"] for g in after.values() if g["account"] == acc) == pytest.approx(0), acc
	# audit trail: request, both approvals, system cancellations of every slip and entry, one "Cancelled"
	actions = [x["action"] for x in logs(admin, pe) if x["request"] == r["request"]]
	assert actions.count("Requested") == 1 and actions.count("Approved") == 1 and actions.count("Final Approval") == 1
	cancelled = logs(admin, pe, "Cancelled")
	assert len(cancelled) == 1 and cancelled[0]["request"] == r["request"]
	c = cancelled[0]["comment"]
	assert REASON in c and "3 salary slips kept as cancelled" in c and all(j in c for j in jes)
	assert f"Requested by {s['hrm'].user}; approved by {s['hrm2'].user}, {s['cfo'].user}; executed by {s['cfo'].user}" in c
	for ref in slip_names + jes:
		assert logs(admin, ref, "System Cancellation"), f"no system cancellation logged for {ref}"
	assert admin.get("TwoB Approval Request", r["request"])["posted_on"]
	# used once: nothing left to cancel, no second request
	denied(request, s["hrm"], "Payroll Entry", pe, "Cancel", REASON, exc="ValidationError")
	assert_chain_ok(s)


def test_slip_and_accrual_entry_of_a_posted_payroll_cannot_be_cancelled_alone(admin, s, masters):
	pe = posted_payroll(s, admin, masters, (4_700_000, 4_800_000))
	slip = slips(admin, pe)[0]["name"]
	je = payroll_jes(admin, pe)[0]
	for sess in (s["hrm"], s["cfo"], s["chief"], admin):
		denied(sess.call, "frappe.client.cancel", doctype="Salary Slip", name=slip)
		denied(sess.call, "frappe.client.cancel", doctype="Journal Entry", name=je)
	denied(request, s["hrm"], "Salary Slip", slip, "Cancel", REASON, exc="ValidationError")
	denied(request, s["chief"], "Journal Entry", je, "Cancel", REASON, exc="ValidationError")
	assert docstatus(admin, "Salary Slip", slip) == 1 and docstatus(admin, "Journal Entry", je) == 1


# --------------------------------------------------------------------------- failure injection

@pytest.mark.parametrize("point,target", [
	("payroll_cancel.after_slip", "second slip"),
	("payroll_cancel.journal_on_cancel", "payroll"),
	("payroll_cancel.before_log", "payroll"),
])
def test_cancellation_failure_leaves_the_payroll_fully_posted(admin, s, masters, point, target):
	pe = posted_payroll(s, admin, masters, (3_600_000, 3_700_000, 3_800_000))
	slip_names = sorted(x["name"] for x in slips(admin, pe))
	jes = payroll_jes(admin, pe)
	rows = ledger(admin, jes)
	r = request(s["hrm"], "Payroll Entry", pe, "Cancel", REASON)
	approve(s["hrm2"], r["request"])
	before = snapshot(admin)
	arm(point, slip_names[1] if target == "second slip" else pe)
	e = denied(approve, s["cfo"], r["request"], exc=FAULT)
	assert point in e.message
	assert_still_posted(admin, pe, slip_names, jes, rows, before)
	req = admin.get("TwoB Approval Request", r["request"])
	assert req["status"] == "Pending" and not req.get("posted_on"), "the cancellation approval was consumed"
	failed = logs(admin, pe, "Cancellation Failed")
	assert len(failed) == 1 and failed[0]["user"] == s["cfo"].user and failed[0]["request"] == r["request"]
	assert not logs(admin, pe, "Cancelled")
	assert_chain_ok(s)
	# fault cleared: the same approval completes
	bench_execute(SITE, "twob_core.testing.clear_faults")
	assert approve(s["cfo"], r["request"])["posted"] is True
	assert docstatus(admin, "Payroll Entry", pe) == 2
	assert {x["name"]: x["docstatus"] for x in all_slips(admin, pe)} == {n: 2 for n in slip_names}


MANUAL = "TB Manual Cancel"


@pytest.fixture(scope="module")
def manual_cancel_rule(s):
	"""A payroll cancellation rule without auto-execution: an authorized user cancels after approval."""
	ensure_rule(s["coadmin"], s["sysadmin"], {
		"rule_name": "TBT Payroll cancel manual", "company": COMPANY, "document_type": "Payroll Entry",
		"purpose": "Cancel", "priority": 60, "min_amount": 0, "submit_on_final_approval": 0,
		"condition": f"(doc.branch or '').startswith('{MANUAL}')",
		"levels": [{"approver_role": "2B HR Manager"}, {"approver_role": "2B Chief Financial Officer"}]})
	return True


def test_manual_cancellation_uses_the_standard_cancel_under_the_approval(admin, s, masters, manual_cancel_rule):
	pe = posted_payroll(s, admin, masters, (3_300_000, 3_400_000), branch_prefix=MANUAL)
	slip_names = sorted(x["name"] for x in slips(admin, pe))
	jes = payroll_jes(admin, pe)
	rows = ledger(admin, jes)
	r = request(s["hrm"], "Payroll Entry", pe, "Cancel", REASON)
	approve(s["hrm2"], r["request"])
	res = approve(s["cfo"], r["request"])
	assert res["status"] == "Approved" and not res["posted"]
	cancel = lambda sess: sess.call("frappe.client.cancel", doctype="Payroll Entry", name=pe)  # noqa: E731
	for who in ("hrs", "accountant", "hrm_tb2"):
		denied(cancel, s[who])
	denied(cancel, admin)
	before = snapshot(admin)
	arm("payroll_cancel.after_slip", slip_names[0])
	denied(cancel, s["hrm2"], exc=FAULT)
	assert_still_posted(admin, pe, slip_names, jes, rows, before)
	assert admin.get("TwoB Approval Request", r["request"])["status"] == "Approved"
	# both refused attempts that reached the routine are in the trail: Administrator's and the injected fault
	assert sorted(x["user"] for x in logs(admin, pe, "Cancellation Failed")) == sorted(["Administrator", s["hrm2"].user])
	bench_execute(SITE, "twob_core.testing.clear_faults")
	cancel(s["hrm2"])  # any user with the cancel right on this company, here not the requester
	assert docstatus(admin, "Payroll Entry", pe) == 2
	assert all(docstatus(admin, "Journal Entry", j) == 2 for j in jes)
	c = logs(admin, pe, "Cancelled")[0]["comment"]
	assert f"executed by {s['hrm2'].user}" in c
	assert admin.get("TwoB Approval Request", r["request"])["posted_on"]
	assert_chain_ok(s)


# --------------------------------------------------------------------------- PO posting rules (2026-12-12)

def test_posting_and_cancelling_are_limited_to_the_company(admin, s, masters):
	"""An HR Manager of another company has the role but not the company: refused everywhere."""
	pe, _e = run_payroll(s, admin, masters, bases=(2_900_000,))
	other = s["hrm_tb2"]
	denied(other.get, "Payroll Entry", pe)
	denied(request, other, "Payroll Entry", pe, "Post Payroll")
	r = approve_posting(s, pe)
	denied(approve, other, r["request"])
	assert approve(s["cfo"], r["request"])["posted"] is True
	denied(request, other, "Payroll Entry", pe, "Cancel", REASON)
	rc = request(s["hrm"], "Payroll Entry", pe, "Cancel", REASON)
	denied(approve, other, rc["request"])
	denied(other.call, "frappe.client.cancel", doctype="Payroll Entry", name=pe)
	assert docstatus(admin, "Payroll Entry", pe) == 1
