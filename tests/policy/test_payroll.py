"""D15 (Frappe HR, local development only): payroll approval and the payroll-to-ledger workflow.

Flow under test (hrms v16):
  salary change (Salary Structure Assignment)  -> approval [HR Manager, CFO]
  Payroll Entry submit (creates draft slips)    -> approval [HR Manager]
  posting the slips + accrual Journal Entry     -> "Post Payroll" approval [HR Manager, CFO] that
                                                   fingerprints the computed slips
Bypass attempts: direct slip submit, submit_salary_slips without approval, Administrator,
recalculation after approval, cancellation without approval; payroll permission separation.
"""
import json

import pytest
from frappe_client import SITE, FrappeError
from policy_lib import COMPANY, approve, bench_execute, denied, docstatus, request, uniq

APPROVAL = "ApprovalRequiredError"
ADMIN = "AdminBusinessActionError"  # D18: refused before any approval check
SELF = "SelfApprovalError"
PERIOD = {"start_date": "2026-12-01", "end_date": "2026-12-31", "posting_date": "2026-12-10"}


@pytest.fixture(scope="module")
def masters():
	out = bench_execute(SITE, "twob_core.tests.payroll_setup.ensure_payroll_masters", company=COMPANY)
	return json.loads(out.strip().splitlines()[-1])


def doc_method(sess, doctype, name, method):
	return sess.call("run_doc_method", dt=doctype, dn=name, method=method)


def slips(admin, pe):
	return admin.get_list("Salary Slip", [["payroll_entry", "=", pe]],
	                      ["name", "docstatus", "gross_pay", "net_pay", "journal_entry"], limit=0)


def gl_for(admin, voucher):
	return admin.get_list("GL Entry", [["voucher_no", "=", voucher], ["is_cancelled", "=", 0]],
	                      ["account", "debit", "credit"], limit=0)


def hire(s, admin, masters, branch, base):
	"""Employee + salary structure assignment, approved by HR Manager (2nd person) and CFO."""
	emp = s["hrm"].insert({"doctype": "Employee", "first_name": uniq("Emp"), "gender": "Female",
	                       "date_of_birth": "1990-01-01", "date_of_joining": "2025-01-01", "status": "Active",
	                       "company": COMPANY, "branch": branch})["name"]
	ssa = s["hrm"].insert({"doctype": "Salary Structure Assignment", "employee": emp, "company": COMPANY,
	                       "salary_structure": masters["structure"], "from_date": PERIOD["start_date"], "base": base,
	                       "currency": "UZS", "payroll_payable_account": masters["payable"]})["name"]
	denied(s["hrm"].submit, "Salary Structure Assignment", ssa, exc=APPROVAL)  # salary change needs approval
	r = request(s["hrm"], "Salary Structure Assignment", ssa)
	assert r["levels"] == 2
	denied(approve, s["hrm"], r["request"], exc=SELF)
	approve(s["hrm2"], r["request"])
	assert approve(s["cfo"], r["request"])["posted"] is True
	assert docstatus(admin, "Salary Structure Assignment", ssa) == 1
	return emp


def payroll(s, admin, masters, bases=(10_000_000, 12_000_000), branch_prefix="TB Branch"):
	branch = uniq(branch_prefix)
	admin.insert({"doctype": "Branch", "branch": branch})
	emps = [hire(s, admin, masters, branch, b) for b in bases]
	pe = s["hrm"].insert({"doctype": "Payroll Entry", "company": COMPANY, **PERIOD, "payroll_frequency": "Monthly",
	                      "currency": "UZS", "exchange_rate": 1, "payroll_payable_account": masters["payable"],
	                      "cost_center": masters["cost_center"], "branch": branch,
	                      "employees": [{"employee": e} for e in emps]})["name"]
	return pe, emps


def run_payroll(s, admin, masters, **kw):
	"""Payroll Entry approved and submitted: draft slips exist."""
	pe, emps = payroll(s, admin, masters, **kw)
	r = request(s["hrm"], "Payroll Entry", pe)
	assert approve(s["hrm2"], r["request"])["posted"] is True
	assert docstatus(admin, "Payroll Entry", pe) == 1
	return pe, emps


def journal_of(admin, pe):
	names = {x["journal_entry"] for x in slips(admin, pe) if x.get("journal_entry")}
	return names.pop() if len(names) == 1 else None


# --------------------------------------------------------------------------- tests

def test_payroll_entry_needs_approval_and_creates_draft_slips_only(admin, s, masters):
	pe, emps = payroll(s, admin, masters)
	denied(s["hrm"].submit, "Payroll Entry", pe, exc=APPROVAL)
	denied(admin.submit, "Payroll Entry", pe, exc=ADMIN)
	r = request(s["hrm"], "Payroll Entry", pe)
	denied(approve, s["hrm"], r["request"], exc=SELF)
	denied(approve, s["hrs"], r["request"])  # HR staff is not an approver
	approve(s["hrm2"], r["request"])
	ss = slips(admin, pe)
	assert len(ss) == len(emps) and all(x["docstatus"] == 0 for x in ss)
	assert all(x["gross_pay"] > 0 for x in ss)
	assert not journal_of(admin, pe)


def test_full_payroll_to_ledger_after_post_payroll_approval(admin, s, masters):
	pe, emps = run_payroll(s, admin, masters, bases=(10_000_000, 12_000_000))
	# posting without the payroll posting approval leaves the slips in draft and the ledger untouched
	# Frappe HR's own bulk submission is refused on 2B (B1): nothing is posted
	denied(doc_method, s["hrm"], "Payroll Entry", pe, "submit_salary_slips", exc=APPROVAL)
	assert all(x["docstatus"] == 0 for x in slips(admin, pe)) and not journal_of(admin, pe)
	denied(request, s["hrs"], "Payroll Entry", pe, "Post Payroll")  # HR staff has no posting right
	r = request(s["hrm"], "Payroll Entry", pe, "Post Payroll")
	assert r["levels"] == 2
	denied(approve, s["hrm"], r["request"], exc=SELF)
	approve(s["hrm2"], r["request"])
	assert all(x["docstatus"] == 0 for x in slips(admin, pe))  # first level only: still nothing posted
	denied(approve, admin, r["request"])
	res = approve(s["cfo"], r["request"], "payroll December")
	assert res["status"] == "Approved" and res["posted"] is True
	ss = slips(admin, pe)
	assert all(x["docstatus"] == 1 for x in ss)
	assert admin.get("Payroll Entry", pe)["salary_slips_submitted"] == 1
	je = journal_of(admin, pe)
	assert je and docstatus(admin, "Journal Entry", je) == 1
	rows = gl_for(admin, je)
	gross = sum(x["gross_pay"] for x in ss)
	assert sum(g["debit"] for g in rows) == pytest.approx(gross)
	assert sum(g["debit"] - g["credit"] for g in rows) == pytest.approx(0)
	assert any(g["account"].startswith("Salary - ") and g["debit"] == pytest.approx(gross) for g in rows)
	assert any(g["account"].startswith("TB Income Tax Withheld") for g in rows)
	# audit trail: the accrual entry is a system posting on the back of the approval, which is used once
	je_log = [x["action"] for x in admin.get_list("TwoB Approval Log", [["reference_doctype", "=", "Journal Entry"],
	          ["reference_name", "=", je]], ["action"], limit=0)]
	assert "System Posting" in je_log
	req = admin.get("TwoB Approval Request", r["request"])
	assert req["posted_on"] and req["purpose"] == "Post Payroll"
	assert admin.get("Payroll Entry", pe)["modified_by"] in (s["hrm"].user, admin.user)


def test_salary_slip_cannot_be_posted_directly(admin, s, masters):
	pe, _e = run_payroll(s, admin, masters, bases=(9_000_000,))
	slip = slips(admin, pe)[0]["name"]
	for sess, exc in ((s["hrm"], APPROVAL), (admin, ADMIN)):
		denied(sess.submit, "Salary Slip", slip, exc=exc)
	assert docstatus(admin, "Salary Slip", slip) == 0
	denied(admin.call, "run_doc_method", dt="Payroll Entry", dn=pe, method="make_accrual_jv_entry")


def test_administrator_cannot_post_payroll(admin, s, masters):
	pe, _e = run_payroll(s, admin, masters, bases=(9_500_000,))
	denied(doc_method, admin, "Payroll Entry", pe, "submit_salary_slips", exc=APPROVAL)
	denied(admin.call, "twob_core.approvals.payroll.post_approved_payroll", payroll_entry=pe)
	assert all(x["docstatus"] == 0 for x in slips(admin, pe)) and not journal_of(admin, pe)
	denied(request, admin, "Payroll Entry", pe, "Post Payroll")


def test_recalculation_after_approval_request_invalidates_it(admin, s, masters):
	pe, _e = run_payroll(s, admin, masters, bases=(8_000_000,))
	r = request(s["hrm"], "Payroll Entry", pe, "Post Payroll")
	slip = slips(admin, pe)[0]
	doc = s["hrm"].get("Salary Slip", slip["name"])
	doc["earnings"].append({"salary_component": "TB Basic Salary", "amount": 1_000_000, "additional_amount": 1_000_000})
	s["hrm"].update("Salary Slip", slip["name"], {"earnings": doc["earnings"]})
	assert slips(admin, pe)[0]["gross_pay"] != slip["gross_pay"], "slip was not recalculated"
	denied(approve, s["hrm2"], r["request"], exc=APPROVAL)
	assert admin.get("TwoB Approval Request", r["request"])["status"] == "Invalidated"
	assert all(x["docstatus"] == 0 for x in slips(admin, pe)) and not journal_of(admin, pe)
	# a fresh request over the recalculated slips can be approved and posts them
	r2 = request(s["hrm"], "Payroll Entry", pe, "Post Payroll")
	approve(s["hrm2"], r2["request"])
	assert approve(s["cfo"], r2["request"])["posted"] is True
	assert all(x["docstatus"] == 1 for x in slips(admin, pe))


def test_payroll_permissions_are_separated(admin, s, masters):
	pe, _e = run_payroll(s, admin, masters, bases=(7_000_000,))
	slip = slips(admin, pe)[0]["name"]
	for who in ("accountant", "wm", "sales", "procurement"):
		denied(s[who].get, "Salary Slip", slip)                    # salaries are not visible outside HR/finance leads
	for who in ("cfo", "chief"):                                    # read-only (approve / reconcile payroll)
		assert s[who].get("Salary Slip", slip)["name"] == slip
		denied(s[who].submit, "Salary Slip", slip)
	for who in ("hrm", "hrs"):
		denied(s[who].get_list, "GL Entry", [["voucher_type", "=", "Journal Entry"]])  # HR has no ledger access
	denied(s["hrs"].submit, "Payroll Entry", pe)
	denied(s["hrs"].insert, {"doctype": "Salary Structure", "name": uniq("X"), "company": COMPANY})


def test_payroll_cancellation_needs_approval(admin, s, masters):
	pe, _e = run_payroll(s, admin, masters, bases=(6_000_000,))
	r = request(s["hrm"], "Payroll Entry", pe, "Post Payroll")
	approve(s["hrm2"], r["request"])
	approve(s["cfo"], r["request"])
	slip = slips(admin, pe)[0]["name"]
	je = journal_of(admin, pe)
	for sess, exc in ((s["hrm"], APPROVAL), (admin, ADMIN)):
		denied(sess.call, "frappe.client.cancel", doctype="Salary Slip", name=slip, exc=exc)
		denied(sess.call, "frappe.client.cancel", doctype="Payroll Entry", name=pe, exc=APPROVAL)
	denied(s["chief"].call, "frappe.client.cancel", doctype="Journal Entry", name=je, exc=APPROVAL)
	e = denied(request, s["hrm"], "Payroll Entry", pe, "Cancel", None, exc="ValidationError")
	assert "reason" in e.message.lower()
	# B3: a slip or the accrual entry of a posted payroll is never cancelled on its own
	e = denied(request, s["hrm"], "Salary Slip", slip, "Cancel", "wrong payment days", exc="ValidationError")
	assert "cancellation of the Payroll Entry" in e.message
	e = denied(request, s["chief"], "Journal Entry", je, "Cancel", "wrong", exc="ValidationError")
	assert "cancellation of the Payroll Entry" in e.message
	rc = request(s["hrm"], "Payroll Entry", pe, "Cancel", "wrong payment days")
	assert rc["levels"] == 2  # HR Manager (another) + CFO
	assert docstatus(admin, "Salary Slip", slip) == 1 and docstatus(admin, "Journal Entry", je) == 1


# --------------------------------------------------------------------------- B1: atomic posting

def payroll_jes(admin, pe):
	return sorted({r["name"] for r in admin.get_list("Journal Entry", [["Journal Entry Account", "reference_type", "=", "Payroll Entry"],
	               ["Journal Entry Account", "reference_name", "=", pe], ["docstatus", "<", 2]], ["name"], limit=0)})


def approve_posting(s, pe):
	r = request(s["hrm"], "Payroll Entry", pe, "Post Payroll")
	approve(s["hrm2"], r["request"])
	return r


def test_frappe_hr_bulk_submission_is_refused_on_every_path(admin, s, masters):
	pe, _e = run_payroll(s, admin, masters, bases=(5_000_000, 5_500_000))
	for sess in (s["hrm"], s["cfo"], admin):
		denied(doc_method, sess, "Payroll Entry", pe, "submit_salary_slips")
	# not even with an approval in progress, and the approved-posting API needs a final approval
	approve_posting(s, pe)
	denied(doc_method, s["hrm"], "Payroll Entry", pe, "submit_salary_slips", exc=APPROVAL)
	denied(s["hrm"].call, "twob_core.approvals.payroll.post_approved_payroll", payroll_entry=pe, exc=APPROVAL)
	assert all(x["docstatus"] == 0 for x in slips(admin, pe)) and not payroll_jes(admin, pe)


def test_atomic_posting_posts_every_slip_and_the_accrual_together(admin, s, masters):
	pe, emps = run_payroll(s, admin, masters, bases=(4_000_000, 4_500_000, 5_000_000))
	r = approve_posting(s, pe)
	assert approve(s["cfo"], r["request"])["posted"] is True
	ss = slips(admin, pe)
	jes = payroll_jes(admin, pe)
	assert len(ss) == 3 and all(x["docstatus"] == 1 for x in ss)
	assert jes and all(x["journal_entry"] in jes for x in ss)
	assert all(docstatus(admin, "Journal Entry", j) == 1 for j in jes)
	assert admin.get("Payroll Entry", pe)["salary_slips_submitted"] == 1
	posted = admin.get_list("TwoB Approval Log", [["request", "=", r["request"]], ["action", "=", "Posted"]],
	                        ["comment"], limit=0)
	assert len(posted) == 1 and "atomically: 3 salary slips" in posted[0]["comment"]
	# requester, approvers and executor are recorded separately (PO, 2026-12-12)
	assert f"Requested by {s['hrm'].user}; approved by {s['hrm2'].user}, {s['cfo'].user}; executed by {s['cfo'].user} " \
	       f"with the rights of {s['hrm'].user}." in posted[0]["comment"], posted[0]["comment"]
	# the approval is used once: no second posting, no new request
	denied(request, s["hrm"], "Payroll Entry", pe, "Post Payroll")
	denied(s["hrm"].call, "twob_core.approvals.payroll.post_approved_payroll", payroll_entry=pe)


def test_accrual_failure_rolls_back_every_slip(admin, s, masters):
	"""A Journal Entry error after all slips were submitted in the transaction must undo the slips."""
	pe, _e = run_payroll(s, admin, masters, bases=(3_000_000, 3_500_000))
	r = approve_posting(s, pe)
	comp = admin.get("Salary Component", "TB Basic Salary")
	saved = [dict(company=a["company"], account=a["account"]) for a in comp["accounts"]]
	admin.update("Salary Component", "TB Basic Salary", {"accounts": [a for a in saved if a["company"] != COMPANY]})
	try:
		e = denied(approve, s["cfo"], r["request"], exc="ValidationError")
		# raised by PayrollEntry.get_salary_component_account, i.e. in the accrual step that runs after
		# every slip was already submitted inside the same transaction
		assert "Please set account in Salary Component" in e.message, e.message
	finally:
		admin.update("Salary Component", "TB Basic Salary", {"accounts": saved})
	assert all(x["docstatus"] == 0 for x in slips(admin, pe)), "slips stayed posted after the accrual failed"
	assert not payroll_jes(admin, pe) and admin.get("Payroll Entry", pe)["salary_slips_submitted"] == 0
	req = admin.get("TwoB Approval Request", r["request"])
	assert req["status"] == "Pending" and not req.get("posted_on")  # the final approval was rolled back too
	# with the configuration fixed, the same request completes and posts everything
	assert approve(s["cfo"], r["request"])["posted"] is True
	assert all(x["docstatus"] == 1 for x in slips(admin, pe)) and payroll_jes(admin, pe)
