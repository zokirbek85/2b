"""G51 over HTTP: one person cannot post in a company that has no active approval rule.

Audit finding: the same accountant was refused in the company with rules and posted 900 million UZS alone in the
company without. "2B Second Co" has a rule for purchase invoices only (conftest.py).
"""
import pytest

from policy_lib import COMPANY2, activate, denied, docstatus, gl, one, payment, purchase_invoice
from policy_lib import approve, request

AMOUNT = 900_000_000
APPROVAL = "ApprovalRequiredError"
RULE = "TB2 G51 payments"

WAYS = {
	"client.submit": lambda x, n: x.submit("Payment Entry", n),
	"REST docstatus": lambda x, n: x.update("Payment Entry", n, {"docstatus": 1}),
	"run_doc_method": lambda x, n: x.call("run_doc_method", dt="Payment Entry", dn=n, method="submit"),
	"bulk submit": lambda x, n: x.call("frappe.desk.doctype.bulk_update.bulk_update.submit_cancel_or_update_docs", doctype="Payment Entry",
	                                   docnames=[n], action="submit"),
	"Desk form": lambda x, n: x.call("frappe.desk.form.save.savedocs", doc={**x.get("Payment Entry", n), "docstatus": 1}, action="Submit"),
}


@pytest.fixture
def no_payment_rule(admin, s):
	"""A rule of an earlier run is disabled by two persons, as an administrator would do it."""
	_switch(admin, s, 0)


def _switch(admin, s, enabled):
	if not admin.exists("TwoB Approval Rule", [["name", "=", RULE]]):
		if not enabled:
			return
		s["sysadmin2"].insert({"doctype": "TwoB Approval Rule", "rule_name": RULE, "company": COMPANY2, "document_type": "Payment Entry",
		                       "enabled": 1, "submit_on_final_approval": 1, "levels": [{"approver_role": "2B Director"}]})
	elif admin.get("TwoB Approval Rule", RULE)["enabled"] != enabled:
		s["sysadmin2"].update("TwoB Approval Rule", RULE, {"enabled": enabled})
	else:
		return
	activate(s["sysadmin"], "TwoB Approval Rule", RULE)


@pytest.mark.parametrize("way", WAYS)
def test_one_person_posts_no_payment_in_a_company_without_rules(admin, s, setup, no_payment_rule, way):
	from frappe_client import FrappeError

	pe = payment(s["accountant_tb2"], setup, AMOUNT, company=COMPANY2, cash=setup["cash2"])
	try:
		WAYS[way](s["accountant_tb2"], pe)
	except FrappeError as e:
		assert e.exc_type == APPROVAL, e
	else:
		assert way == "bulk submit", "only the bulk action answers with a list of failures"
	assert docstatus(admin, "Payment Entry", pe) == 0, "one person posted 900 million"
	assert not gl(admin, pe)


def test_customer_receipts_and_journal_entries_are_closed_too(admin, s, setup, no_payment_rule):
	acc = s["accountant_tb2"]
	pe = payment(acc, setup, AMOUNT, company=COMPANY2, cash=setup["cash2"], ptype="Receive")
	denied(acc.submit, "Payment Entry", pe, exc=APPROVAL)
	expense = one(admin, "Account", [["company", "=", COMPANY2], ["is_group", "=", 0], ["root_type", "=", "Expense"], ["account_type", "=", ""]])
	je = acc.insert({"doctype": "Journal Entry", "company": COMPANY2, "posting_date": "2026-12-10", "accounts": [
		{"account": expense, "debit_in_account_currency": AMOUNT, "cost_center": "Main - TB2"},
		{"account": setup["cash2"], "credit_in_account_currency": AMOUNT, "cost_center": "Main - TB2"}]})["name"]
	denied(acc.submit, "Journal Entry", je, exc=APPROVAL)
	assert not gl(admin, pe) and not gl(admin, je)


def test_a_rule_opens_the_company_and_disabling_it_closes_it_again(admin, s, setup):
	acc = s["accountant_tb2"]
	_switch(admin, s, 1)
	pe = payment(acc, setup, AMOUNT, company=COMPANY2, cash=setup["cash2"])
	denied(acc.submit, "Payment Entry", pe, exc=APPROVAL)
	assert approve(s["director_tb2"], request(acc, "Payment Entry", pe)["request"])["posted"] is True
	assert docstatus(admin, "Payment Entry", pe) == 1 and gl(admin, pe)
	_switch(admin, s, 0)
	pe = payment(acc, setup, AMOUNT, company=COMPANY2, cash=setup["cash2"])
	denied(acc.submit, "Payment Entry", pe, exc=APPROVAL)
	assert not gl(admin, pe)


def test_amounts_below_the_limit_of_a_rule_still_post(admin, s):
	pi = purchase_invoice(s["accountant_tb2"], 500_000, company=COMPANY2)  # the rule starts at 1 million
	s["accountant_tb2"].submit("Purchase Invoice", pi)
	assert gl(admin, pi)


def test_the_final_check_is_for_administrators(admin, s):
	r = s["sysadmin"].call("twob_core.readiness.report")
	assert not r["ready"] and any(p.startswith(f"company {COMPANY2} cannot post") for p in r["problems"])
	for who in ("accountant", "auditor", "coadmin"):
		denied(s[who].call, "twob_core.readiness.report")


def test_stock_operations_are_limited_from_the_installation_on(admin):
	"""G49: no step of a second person is needed; conftest.py does not activate anything."""
	st = admin.get("TwoB Security Settings", "TwoB Security Settings")
	assert st["activation_status"] == "Active" and "Material Transfer" in st["active_config"]
