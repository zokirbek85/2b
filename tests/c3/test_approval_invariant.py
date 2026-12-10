"""C3 — approval invariant: a document under an approval workflow can never be submitted (posted)
outside a permitted workflow transition, through any API path. ERPNext default role permissions
are kept (Accounts User still has Submit), so these tests exercise the twob_core guard.

PoC reference: S11 run 1 — accountant posted a Pending invoice via frappe.client.submit.
"""
import pytest
from conftest import FrappeError, gl_rows


def pending(session, admin, new_invoice):
	pi = new_invoice(session)
	session.apply_workflow("Purchase Invoice", pi, "Submit for Approval")
	assert admin.get("Purchase Invoice", pi)["workflow_state"] == "Pending Approval"
	return pi


def assert_not_posted(admin, pi):
	d = admin.get("Purchase Invoice", pi)
	assert d["docstatus"] == 0, d["workflow_state"]
	assert not gl_rows(admin, pi)


def test_accountant_cannot_submit_pending_via_client_submit(admin, sessions, new_invoice):
	pi = pending(sessions["accountant"], admin, new_invoice)
	with pytest.raises(FrappeError) as e:
		sessions["accountant"].submit("Purchase Invoice", pi)
	assert e.value.status == 403 or "Approval required" in str(e.value) or "transition" in str(e.value)
	assert_not_posted(admin, pi)


def test_accountant_cannot_submit_pending_with_forged_state(admin, sessions, new_invoice):
	pi = pending(sessions["accountant"], admin, new_invoice)
	with pytest.raises(FrappeError):
		sessions["accountant"].submit("Purchase Invoice", pi, workflow_state="Approved")
	assert_not_posted(admin, pi)


def test_accountant_cannot_submit_via_rest_docstatus(admin, sessions, new_invoice):
	pi = pending(sessions["accountant"], admin, new_invoice)
	with pytest.raises(FrappeError):
		sessions["accountant"].update("Purchase Invoice", pi, {"docstatus": 1})
	assert_not_posted(admin, pi)


def test_integration_user_cannot_submit_pending(admin, sessions, new_invoice):
	pi = pending(sessions["integration"], admin, new_invoice)
	with pytest.raises(FrappeError):
		sessions["integration"].submit("Purchase Invoice", pi)
	assert_not_posted(admin, pi)


def test_accountant_cannot_approve(admin, sessions, new_invoice):
	pi = pending(sessions["accountant"], admin, new_invoice)
	with pytest.raises(FrappeError):
		sessions["accountant"].apply_workflow("Purchase Invoice", pi, "Approve")
	assert_not_posted(admin, pi)


def test_draft_cannot_skip_approval_even_for_manager(admin, sessions, new_invoice):
	pi = new_invoice(sessions["chief"])
	with pytest.raises(FrappeError):
		sessions["chief"].submit("Purchase Invoice", pi)
	assert_not_posted(admin, pi)


def test_no_self_approval(admin, sessions, new_invoice):
	pi = pending(sessions["chief"], admin, new_invoice)
	with pytest.raises(FrappeError):
		sessions["chief"].apply_workflow("Purchase Invoice", pi, "Approve")
	with pytest.raises(FrappeError):
		sessions["chief"].submit("Purchase Invoice", pi)
	assert_not_posted(admin, pi)


def test_manager_approval_posts(admin, sessions, new_invoice):
	pi = pending(sessions["accountant"], admin, new_invoice)
	sessions["chief"].apply_workflow("Purchase Invoice", pi, "Approve")
	d = admin.get("Purchase Invoice", pi)
	assert d["docstatus"] == 1 and d["workflow_state"] == "Approved"
	assert gl_rows(admin, pi)


def test_rejected_invoice_has_no_ledger_effect(admin, sessions, new_invoice):
	pi = pending(sessions["accountant"], admin, new_invoice)
	sessions["chief"].apply_workflow("Purchase Invoice", pi, "Reject")
	with pytest.raises(FrappeError):
		sessions["accountant"].submit("Purchase Invoice", pi)
	d = admin.get("Purchase Invoice", pi)
	assert d["workflow_state"] == "Rejected"
	assert_not_posted(admin, pi)


def test_doctype_without_workflow_unaffected(admin, sessions, company):
	"""Control: the guard only acts where a workflow exists (Journal Entry has none here)."""
	accs = admin.get_list("Account", [["company", "=", company], ["is_group", "=", 0], ["account_type", "=", "Cash"]], ["name"])
	exp = admin.get_list("Account", [["company", "=", company], ["is_group", "=", 0], ["root_type", "=", "Expense"]], ["name"], limit=1)
	cc = admin.get_list("Cost Center", [["company", "=", company], ["is_group", "=", 0]], ["name"], limit=1)
	je = sessions["accountant"].insert({"doctype": "Journal Entry", "company": company, "posting_date": "2026-12-10",
		"accounts": [{"account": exp[0]["name"], "debit_in_account_currency": 1000, "cost_center": cc[0]["name"]},
		             {"account": accs[0]["name"], "credit_in_account_currency": 1000, "cost_center": cc[0]["name"]}]})["name"]
	sessions["accountant"].submit("Journal Entry", je)
	assert admin.get("Journal Entry", je)["docstatus"] == 1
