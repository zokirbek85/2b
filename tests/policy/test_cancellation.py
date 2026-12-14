"""D14: cancellation of posted financial and stock documents requires approval.

Mandatory reason, separation of duties, configurable levels, no deletion, reversal entries instead of
deleting ledger history, an additional level for closed periods, and a full audit trail.
"""
import pytest
from frappe_client import FrappeError
from frappe_client import SITE
from policy_lib import (COMPANY, approve, bench_execute, denied, docstatus, journal, logs, reject, request, status, uniq)

from test_stock_assets_accounts import receipt

APPROVAL = "ApprovalRequiredError"
ADMIN = "AdminBusinessActionError"  # D18: refused before any approval check
SELF = "SelfApprovalError"


def posted_journal(s, setup, amount=1_000_000):
	je = journal(s["accountant"], setup, amount=amount)
	r = request(s["accountant"], "Journal Entry", je)
	for who in ("chief", "cfo")[: r["levels"]]:
		approve(s[who], r["request"])
	return je


def all_gl(admin, voucher):
	return admin.get_list("GL Entry", [["voucher_no", "=", voucher]],
	                      ["name", "debit", "credit", "is_cancelled", "posting_date"], limit=0)


def test_direct_cancel_is_blocked_for_everyone_including_administrator(admin, s, setup):
	je = posted_journal(s, setup)
	for who in ("accountant", "chief", "cfo"):
		denied(s[who].call, "frappe.client.cancel", doctype="Journal Entry", name=je, exc=APPROVAL)
	denied(admin.call, "frappe.client.cancel", doctype="Journal Entry", name=je, exc=ADMIN)
	assert docstatus(admin, "Journal Entry", je) == 1
	assert all(not g["is_cancelled"] for g in all_gl(admin, je))


def test_posted_document_is_never_deleted(admin, s, setup):
	je = posted_journal(s, setup)
	for sess in (s["chief"], s["cfo"], admin):
		with pytest.raises(FrappeError):
			sess.call("frappe.client.delete", doctype="Journal Entry", name=je)
	assert docstatus(admin, "Journal Entry", je) == 1


def test_cancellation_reason_is_mandatory(admin, s, setup):
	je = posted_journal(s, setup)
	for blank in (None, "", "   "):
		e = denied(request, s["accountant"], "Journal Entry", je, "Cancel", blank, exc="ValidationError")
		assert "reason" in e.message.lower()


def test_cancellation_needs_cancel_right_to_request(admin, s, setup):
	je = posted_journal(s, setup)
	denied(request, s["director"], "Journal Entry", je, "Cancel", "wrong amount")  # read-only role


def test_approved_cancellation_posts_reversal_entries_with_full_audit_trail(admin, s, setup):
	je = posted_journal(s, setup)
	before = all_gl(admin, je)
	assert status(s["auditor"], "Journal Entry", je)["cancel_governed"]
	r = request(s["chief"], "Journal Entry", je, "Cancel", "duplicate entry")
	assert r["levels"] == 1 and r["rule"].endswith("Journal Entry cancel") and not r["closed_period"]
	denied(approve, s["chief"], r["request"], exc=SELF)  # separation of duties: requester cannot approve
	denied(approve, s["accountant"], r["request"])        # wrong role
	denied(approve, admin, r["request"])                  # Administrator never approves
	assert docstatus(admin, "Journal Entry", je) == 1
	res = approve(s["chief2"], r["request"], "agreed")
	assert res["status"] == "Approved" and res["posted"] is True
	doc = admin.get("Journal Entry", je)
	assert doc["docstatus"] == 2 and doc["modified_by"] == s["chief"].user  # executed as the requester
	after = all_gl(admin, je)
	# immutable ledger: original rows stay, reversal rows are added (nothing is deleted)
	assert {g["name"] for g in before} <= {g["name"] for g in after}
	assert len(after) == 2 * len(before)
	assert sum(g["debit"] - g["credit"] for g in after) == 0
	assert sum(g["debit"] for g in after) == 2 * sum(g["debit"] for g in before)
	# audit trail: posting, cancellation request, approval, reversal
	trail = logs(admin, "Journal Entry", je)
	assert trail[-3:] == ["Requested", "Final Approval", "Cancelled"], trail
	req = admin.get("TwoB Approval Request", r["request"])
	assert req["purpose"] == "Cancel" and req["reason"] == "duplicate entry" and req["posted_on"]
	cancelled = admin.get_list("TwoB Approval Log", [["request", "=", r["request"]], ["action", "=", "Cancelled"]],
	                           ["comment", "user"], limit=0)
	assert len(cancelled) == 1 and "duplicate entry" in cancelled[0]["comment"]


def test_large_cancellation_needs_chief_then_cfo(admin, s, setup):
	je = posted_journal(s, setup, amount=150_000_000)
	r = request(s["accountant"], "Journal Entry", je, "Cancel", "booked to wrong period")
	assert r["levels"] == 2 and r["rule"].endswith("cancel large")
	assert approve(s["chief"], r["request"])["current_level"] == 2
	denied(s["chief"].call, "frappe.client.cancel", doctype="Journal Entry", name=je, exc=APPROVAL)
	assert approve(s["cfo"], r["request"])["posted"] is True
	assert docstatus(admin, "Journal Entry", je) == 2


def test_rejected_cancellation_is_permanently_blocked(admin, s, setup):
	je = posted_journal(s, setup)
	r = request(s["accountant"], "Journal Entry", je, "Cancel", "typo")
	reject(s["chief"], r["request"], "entry is correct")
	denied(request, s["accountant"], "Journal Entry", je, "Cancel", "typo again", exc=APPROVAL)
	denied(s["chief"].call, "frappe.client.cancel", doctype="Journal Entry", name=je, exc=APPROVAL)
	assert docstatus(admin, "Journal Entry", je) == 1


def test_closed_period_cancellation_needs_additional_authorization(admin, s, setup):
	je = posted_journal(s, setup)  # posting date 2026-12-10
	old = admin.get("Company", COMPANY).get("accounts_frozen_till_date")
	# freezing is refused while backdated stock reposting from earlier tests is still queued
	bench_execute(SITE, "erpnext.stock.doctype.repost_item_valuation.repost_item_valuation.repost_entries")
	admin.update("Company", COMPANY, {"accounts_frozen_till_date": "2026-12-10"})
	try:
		r = request(s["chief"], "Journal Entry", je, "Cancel", "error found after close")
		assert r["levels"] == 2 and r["closed_period"]
		req = admin.get("TwoB Approval Request", r["request"])
		assert req["levels"][-1]["approver_role"] == "2B Chief Financial Officer"
		assert approve(s["chief2"], r["request"])["current_level"] == 2
		assert docstatus(admin, "Journal Entry", je) == 1
		assert approve(s["cfo"], r["request"])["posted"] is True
		assert docstatus(admin, "Journal Entry", je) == 2
		# the reversal is dated in the open period, the closed period's rows stay untouched
		rev = [g for g in all_gl(admin, je) if str(g["posting_date"]) > "2026-12-10"]
		assert rev, "reversal rows must be posted in the open period"
	finally:
		admin.update("Company", COMPANY, {"accounts_frozen_till_date": old})


def test_stock_document_cancellation_needs_warehouse_manager_then_chief(admin, s, setup):
	pr = receipt(s["ws"], setup)
	s["ws"].submit("Purchase Receipt", pr)
	denied(s["wm"].call, "frappe.client.cancel", doctype="Purchase Receipt", name=pr, exc=APPROVAL)
	r = request(s["wm"], "Purchase Receipt", pr, "Cancel", "wrong supplier")
	assert r["levels"] == 2
	denied(approve, s["wm"], r["request"], exc=SELF)
	approve(s["wm2"], r["request"])
	assert approve(s["chief"], r["request"])["posted"] is True
	assert docstatus(admin, "Purchase Receipt", pr) == 2
	assert logs(admin, "Purchase Receipt", pr)[-1] == "Cancelled"


def test_changed_posted_document_invalidates_pending_cancellation(admin, s, setup):
	je = posted_journal(s, setup)
	r = request(s["accountant"], "Journal Entry", je, "Cancel", "wrong account")
	s["chief"].update("Journal Entry", je, {"pay_to_recd_from": uniq("changed")})  # allowed-on-submit field
	denied(approve, s["chief"], r["request"])
	assert admin.get("TwoB Approval Request", r["request"])["status"] in ("Invalidated", "Cancelled")
	assert docstatus(admin, "Journal Entry", je) == 1
