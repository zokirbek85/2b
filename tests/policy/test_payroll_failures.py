"""Sprint 1.3B / B2: failure injection for atomic payroll posting.

Every failure during posting must leave no partial effect: no submitted salary slip, no journal
entry, no ledger or payment-ledger row, an unconsumed approval, and a committed "Posting Failed"
entry in the hash-chained audit trail. Faults are armed from the server console through
twob_core.testing (inert unless the site has allow_tests; refused from web requests).
"""
import pytest
from frappe_client import SITE
from policy_lib import COMPANY, approve, bench_execute, denied, ensure_rule, request
from test_payroll import approve_posting, masters, payroll, payroll_jes, run_payroll, slips  # noqa: F401

APPROVAL = "ApprovalRequiredError"
FAULT = "FaultInjected"
LEDGER = ("GL Entry", "Payment Ledger Entry", "Journal Entry", "Journal Entry Account")


@pytest.fixture(autouse=True)
def no_faults():
	bench_execute(SITE, "twob_core.testing.clear_faults")
	yield
	bench_execute(SITE, "twob_core.testing.clear_faults")


def arm(point, name="*"):
	bench_execute(SITE, "twob_core.testing.set_fault", point=point, name=name)


def count(admin, doctype, filters=None):
	return admin.call("frappe.client.get_count", doctype=doctype, filters=filters or [])


def snapshot(admin):
	"""Global counts of every ledger-like table (tests run serially, so nothing else writes)."""
	return {dt: count(admin, dt) for dt in LEDGER} | {
		"submitted slips": count(admin, "Salary Slip", [["docstatus", "=", 1]])}


def assert_nothing_posted(admin, pe, req, before, expected_status="Pending"):
	assert snapshot(admin) == before, "a failed posting left ledger or payroll rows behind"
	assert all(x["docstatus"] == 0 for x in slips(admin, pe)), "a salary slip stayed posted"
	assert not payroll_jes(admin, pe)
	doc = admin.get("Payroll Entry", pe)
	assert doc["salary_slips_submitted"] == 0
	r = admin.get("TwoB Approval Request", req)
	assert r["status"] == expected_status and not r.get("posted_on"), "the approval was consumed"


def failure_logs(admin, req):
	return admin.get_list("TwoB Approval Log", [["request", "=", req], ["action", "=", "Posting Failed"]],
	                      ["comment", "reference_doctype", "reference_name", "user"], limit=0)


def assert_chain_ok(s):
	res = s["auditor"].call("twob_core.audit.verify_chain")
	assert res["ok"], res["problems"][:5]


# --------------------------------------------------------------------------- tests

def test_fault_injection_is_refused_from_web_requests(s, admin):
	for sess in (admin, s["sysadmin"]):
		denied(sess.call, "twob_core.testing.set_fault", point="payroll.before_mark_used")
		denied(sess.call, "twob_core.testing.clear_faults")


def test_negative_net_pay_on_one_slip_posts_nothing(admin, s, masters):
	pe, _e = run_payroll(s, admin, masters, bases=(4_000_000, 4_100_000, 4_200_000))
	bad = sorted(x["name"] for x in slips(admin, pe))[1]
	doc = s["hrm"].get("Salary Slip", bad)
	doc["deductions"].append({"salary_component": "TB Salary Advance", "amount": 9_000_000})
	s["hrm"].update("Salary Slip", bad, {"deductions": doc["deductions"]})
	assert next(x for x in slips(admin, pe) if x["name"] == bad)["net_pay"] < 0
	r = approve_posting(s, pe)
	before = snapshot(admin)
	e = denied(approve, s["cfo"], r["request"], exc="ValidationError")
	assert "net pay is negative" in e.message and bad in e.message
	assert_nothing_posted(admin, pe, r["request"], before)
	logs = failure_logs(admin, r["request"])
	assert len(logs) == 1 and bad in logs[0]["comment"] and logs[0]["user"] == s["cfo"].user
	assert logs[0]["reference_doctype"] == "Payroll Entry" and logs[0]["reference_name"] == pe
	assert_chain_ok(s)


def test_slip_failure_mid_posting_rolls_back_the_slips_already_submitted(admin, s, masters):
	"""The last of three slips fails while being submitted: the first two were already submitted in
	the same transaction and must be undone."""
	pe, _e = run_payroll(s, admin, masters, bases=(3_100_000, 3_200_000, 3_300_000))
	last = sorted(x["name"] for x in slips(admin, pe))[-1]
	r = approve_posting(s, pe)
	before = snapshot(admin)
	arm("salary_slip.before_submit", last)
	e = denied(approve, s["cfo"], r["request"], exc=FAULT)
	assert last in e.message
	assert_nothing_posted(admin, pe, r["request"], before)
	assert len(failure_logs(admin, r["request"])) == 1
	# fault cleared: the same approval completes and posts all three
	bench_execute(SITE, "twob_core.testing.clear_faults")
	assert approve(s["cfo"], r["request"])["posted"] is True
	assert len(slips(admin, pe)) == 3 and all(x["docstatus"] == 1 for x in slips(admin, pe))
	assert_chain_ok(s)


def test_accrual_failure_after_ledger_rows_were_written_leaves_no_ledger_rows(admin, s, masters):
	"""The accrual Journal Entry fails in on_submit, after its GL and payment-ledger rows exist."""
	pe, _e = run_payroll(s, admin, masters, bases=(2_600_000, 2_700_000))
	r = approve_posting(s, pe)
	before = snapshot(admin)
	arm("payroll.accrual_on_submit", pe)
	e = denied(approve, s["cfo"], r["request"], exc=FAULT)
	assert "payroll.accrual_on_submit" in e.message
	assert_nothing_posted(admin, pe, r["request"], before)
	assert len(failure_logs(admin, r["request"])) == 1
	assert_chain_ok(s)


def test_failure_after_everything_was_posted_does_not_consume_the_approval(admin, s, masters):
	"""All slips and the accrual entry were posted and verified; the request fails before it is marked used."""
	pe, _e = run_payroll(s, admin, masters, bases=(2_100_000, 2_200_000))
	r = approve_posting(s, pe)
	before = snapshot(admin)
	arm("payroll.before_mark_used", pe)
	denied(approve, s["cfo"], r["request"], exc=FAULT)
	assert_nothing_posted(admin, pe, r["request"], before)
	assert not admin.get_list("TwoB Approval Log", [["request", "=", r["request"]], ["action", "=", "Posted"]], limit=0)
	bench_execute(SITE, "twob_core.testing.clear_faults")
	assert approve(s["cfo"], r["request"])["posted"] is True
	assert len(admin.get_list("TwoB Approval Log", [["request", "=", r["request"]], ["action", "=", "Posted"]],
	                          ["name"], limit=0)) == 1
	assert_chain_ok(s)


def test_fault_on_another_payroll_does_not_affect_this_one(admin, s, masters):
	pe, _e = run_payroll(s, admin, masters, bases=(1_900_000,))
	r = approve_posting(s, pe)
	arm("payroll.before_mark_used", "HR-PRUN-NOT-THIS-ONE")
	assert approve(s["cfo"], r["request"])["posted"] is True
	assert all(x["docstatus"] == 1 for x in slips(admin, pe)) and payroll_jes(admin, pe)


MANUAL = "TB Manual Post"


@pytest.fixture(scope="module")
def manual_rule(s):
	"""A Post Payroll rule without auto-post, for payrolls of branches starting with MANUAL."""
	ensure_rule(s["coadmin"], s["sysadmin"], {
		"rule_name": "TBT Payroll posting manual", "company": COMPANY, "document_type": "Payroll Entry",
		"purpose": "Post Payroll", "priority": 60, "min_amount": 0, "submit_on_final_approval": 0,
		"condition": f"(doc.branch or '').startswith('{MANUAL}')",
		"levels": [{"approver_role": "2B HR Manager"}, {"approver_role": "2B Chief Financial Officer"}]})
	return True


def test_manual_posting_failure_keeps_the_approval_and_retry_posts_once(admin, s, masters, manual_rule):
	pe, _e = payroll(s, admin, masters, bases=(1_500_000, 1_600_000), branch_prefix=MANUAL)
	r0 = request(s["hrm"], "Payroll Entry", pe)
	assert approve(s["hrm2"], r0["request"])["posted"] is True
	r = approve_posting(s, pe)
	res = approve(s["cfo"], r["request"])
	assert res["status"] == "Approved" and not res.get("posted"), "manual rule must not auto-post"
	assert all(x["docstatus"] == 0 for x in slips(admin, pe))
	before = snapshot(admin)
	post = lambda sess: sess.call("twob_core.approvals.payroll.post_approved_payroll", payroll_entry=pe)  # noqa: E731
	for who in ("hrs", "cfo", "accountant"):  # no posting rights (CFO approves payroll but cannot submit slips)
		denied(post, s[who])
	denied(post, admin)
	arm("payroll.before_mark_used", pe)
	denied(post, s["hrm"], exc=FAULT)
	assert_nothing_posted(admin, pe, r["request"], before, expected_status="Approved")
	logs = failure_logs(admin, r["request"])
	assert len(logs) == 1 and logs[0]["user"] == s["hrm"].user
	bench_execute(SITE, "twob_core.testing.clear_faults")
	out = post(s["hrm"])
	assert sorted(out["salary_slips"]) == sorted(x["name"] for x in slips(admin, pe))
	assert all(x["docstatus"] == 1 for x in slips(admin, pe)) and payroll_jes(admin, pe)
	denied(post, s["hrm"])  # used once
	assert admin.get("TwoB Approval Request", r["request"])["posted_on"]
	assert_chain_ok(s)
