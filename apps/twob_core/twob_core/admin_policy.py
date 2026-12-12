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

Approvals: Administrator can neither request nor approve (engine.assert_can_act) nor execute an
approved action (engine._require_approved). A refused attempt is written to the hash-chained audit
trail once the caller's transaction ends (after its rollback or commit), so the refusal is recorded
even though the attempted change is not.
"""

import frappe
from frappe import _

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
	action = ACTIONS.get(method, method or "post")
	_log_refusal_when_settled(doc.doctype, doc.name, action, user)
	frappe.throw(
		_("{0} cannot {1} business documents ({2} {3}). Technical administration does not grant business authority; "
		  "a named user with the 2B rights must do it.").format(user, _(action), _(doc.doctype), doc.name),
		AdminBusinessActionError, title=_("Not authorized"))


def _context() -> str:
	if getattr(frappe.local, "request", None):
		return "web"
	if getattr(frappe.local, "job", None):
		return "background job"
	return "console"


def _log_refusal_when_settled(doctype, name, action, user):
	"""Write the refusal after the caller's transaction ends: on rollback (usual) or commit."""
	from twob_core.approvals.engine import log_event

	done = []
	comment = f"{action} refused ({_context()})"

	def write():
		if done:
			return
		done.append(1)
		log_event("Administrator Action Refused", (doctype, name), user=user, comment=comment)
		frappe.db.commit()

	frappe.db.after_rollback.add(write)
	frappe.db.after_commit.add(write)
