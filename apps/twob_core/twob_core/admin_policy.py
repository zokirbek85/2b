"""D18 (PO, 2026-12-12): Administrator never performs business actions.

Technical administration does not grant business authority. Administrator (and Guest) cannot
submit, post, cancel or change after submission any business document: every submittable document
of the business modules, every approval-governed or cancel-governed document type, and transaction
deletion. This holds on every path: Desk / REST, server console, background jobs and scheduler.

Exceptions, all narrow:
- install / migrate / patch (framework operations, no user);
- system postings that the approval engine recognises by their calling routine (e.g. the configured
  depreciation schedule, an approved disposal's scrap entry); they run on the back of an approval;
- technical documents that ERPNext's scheduler submits as Administrator and that carry no business
  decision of their own (reposting, deferred-accounting runs, leave expiry). Their effects are the
  ones already approved on the source documents.
- G56 M1-B' (D47, decisions L1, L9, R2): the new GL Entry, Payment Ledger Entry and Advance Payment
  Ledger Entry rows (submit only) of a recorded stock repost run while the ledger archive is enabled and
  protected; conditions in twob_core.ledger.runs.ledger_row_allowed. Never a cancel, a change after
  submission or a Stock Ledger Entry. Refused on Desk, REST and ordinary jobs; on the server console it
  can be forged and is detected, not prevented (R1).

Approvals: Administrator can neither request nor approve (engine.assert_can_act) nor execute an
approved action (engine._require_approved). A refused attempt is written to the hash-chained audit
trail once the caller's transaction ends (after its rollback or commit), so the refusal is recorded
even though the attempted change is not.
"""

import frappe
from frappe import _

from twob_core.audit import context, log_when_settled

ADMIN_USERS = ("Administrator", "Guest")
BUSINESS_MODULES = {
	"Accounts", "Assets", "Buying", "Selling", "Stock", "Manufacturing", "Subcontracting", "Projects",
	"CRM", "Maintenance", "Quality Management", "Regional", "HR", "Payroll",
}
BUSINESS_EXTRA = {"Transaction Deletion Record"}  # deletes business transactions (module Setup)
# Submitted by ERPNext / Frappe HR scheduled jobs as Administrator; no business decision of their own
TECHNICAL_DOCTYPES = {
	"Repost Item Valuation", "Repost Payment Ledger", "Repost Accounting Ledger", "Process Deferred Accounting",
	"Process Payment Reconciliation", "BOM Update Log", "Leave Ledger Entry",
}


class AdminBusinessActionError(frappe.PermissionError):
	pass


def _skip() -> bool:
	fl = frappe.flags
	return bool(fl.in_install or fl.in_patch or fl.in_migrate)


def is_business_doctype(doctype: str) -> bool:
	if doctype in TECHNICAL_DOCTYPES:
		return False
	if doctype in BUSINESS_EXTRA:
		return True
	from twob_core.approvals.engine import CANCEL_GOVERNED, governed_doctypes

	if doctype in CANCEL_GOVERNED or doctype in governed_doctypes():
		return True
	return frappe.get_meta(doctype).module in BUSINESS_MODULES


ACTIONS = {"before_submit": "submit", "before_cancel": "cancel", "before_update_after_submit": "change after submission"}


def block_admin_business_action(doc, method=None):
	"""doc_events '*' before_submit / before_cancel / before_update_after_submit."""
	user = frappe.session.user
	if user not in ADMIN_USERS or _skip() or not is_business_doctype(doc.doctype):
		return
	from twob_core.approvals.engine import system_origin

	if system_origin(doc) or system_origin(doc, cancel=True):
		return  # the engine verifies the approval behind the system posting
	from twob_core.ledger.runs import ledger_row_allowed

	if ledger_row_allowed(doc, method):
		return  # G56 M1-B' (D47): new ledger rows of a recorded repost run, all conditions checked there
	action = ACTIONS.get(method, method or "post")
	log_when_settled("Administrator Action Refused", (doc.doctype, doc.name), user=user, comment=f"{action} refused ({context()})")
	frappe.throw(
		_("{0} cannot {1} business documents ({2} {3}). Technical administration does not grant business authority; "
		  "a named user with the 2B rights must do it.").format(user, _(action), _(doc.doctype), doc.name),
		AdminBusinessActionError, title=_("Not authorized"))
