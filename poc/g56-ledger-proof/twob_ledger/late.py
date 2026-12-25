"""Late stock entries: who, why and with whose approval; and the cause of every repost."""

import frappe
from frappe import _
from frappe.utils import cint, date_diff, get_datetime, getdate, now_datetime

APPROVERS = {"2B Chief Accountant", "2B Chief Financial Officer"}


class LateEntryError(frappe.ValidationError):
	pass


def enforced() -> bool:
	"""The restriction has a switch of its own: the number of days is decision L3."""
	return bool(cint(frappe.conf.get("twob_late_control")))


def allowed_days() -> int:
	return cint(frappe.conf.get("twob_late_days", 3))


def _pairs(doc) -> set:
	if doc.doctype in ("Purchase Invoice", "Sales Invoice") and not doc.get("update_stock"):
		return set()
	rows = [*(doc.get("items") or []), *(doc.get("packed_items") or [])]
	return {(r.get("item_code"), r.get(f)) for r in rows for f in ("warehouse", "s_warehouse", "t_warehouse", "rejected_warehouse")
	        if r.get("item_code") and r.get(f)}


def later_documents(doc) -> list:
	"""Posted documents with a stock movement of the same item and warehouse after this one."""
	at, found = get_datetime(f"{doc.posting_date} {doc.posting_time or '00:00:00'}"), {}
	for item, wh in _pairs(doc):
		for r in frappe.db.sql("""select voucher_type, voucher_no, posting_datetime from `tabStock Ledger Entry`
			where item_code=%s and warehouse=%s and is_cancelled=0 and posting_datetime > %s and voucher_no <> %s""",
			(item, wh, at, doc.name), as_dict=True):
			found[r.voucher_no] = r
	return sorted(found.values(), key=lambda r: r.posting_datetime)


def lateness(doc) -> dict:
	days = date_diff(getdate(now_datetime()), getdate(doc.posting_date)) if _pairs(doc) else 0
	later = later_documents(doc) if _pairs(doc) else []
	return {"days": days, "later": later, "late": bool(later) or days > allowed_days(), "needs_approval": days > allowed_days()}


def _entries(doc):
	from twob_core.approvals.engine import fingerprint

	return frappe.db.sql("""select action, user, reason from twob_late_entry where voucher_type=%s and voucher_no=%s
		and fingerprint=%s order by id""", (doc.doctype, doc.name, fingerprint(doc)), as_dict=True)


def _add(doc, action, reason):
	from twob_core.approvals.engine import fingerprint

	frappe.db.sql("insert into twob_late_entry (voucher_type, voucher_no, action, user, reason, fingerprint) values (%s,%s,%s,%s,%s,%s)",
	              (doc.doctype, doc.name, action, frappe.session.user, reason, fingerprint(doc)))


def _draft(doctype, name, ptype):
	if frappe.session.user in ("Administrator", "Guest"):
		frappe.throw(_("Administrator takes no part in late entries."), frappe.PermissionError)
	doc = frappe.get_doc(doctype, name)
	doc.check_permission(ptype)
	if doc.docstatus != 0:
		frappe.throw(_("The document is not a draft."), LateEntryError)
	return doc


@frappe.whitelist(methods=["POST"])
def request_late_entry(doctype: str, name: str, reason: str):
	doc = _draft(doctype, name, "write")
	if len((reason or "").strip()) < 5:
		frappe.throw(_("A late entry needs a reason."), LateEntryError)
	_add(doc, "Requested", reason.strip())
	state = lateness(doc)
	return {"days": state["days"], "needs_approval": state["needs_approval"], "later": [r.voucher_no for r in state["later"]]}


@frappe.whitelist(methods=["POST"])
def approve_late_entry(doctype: str, name: str, comment: str | None = None):
	doc, user = _draft(doctype, name, "read"), frappe.session.user
	requested = [e for e in _entries(doc) if e.action == "Requested"]
	if not requested:
		frappe.throw(_("No late entry was requested for the present content of the document."), LateEntryError)
	if not APPROVERS & set(frappe.get_roles(user)) or user == doc.owner or user in {e.user for e in requested}:
		frappe.throw(_("You cannot approve this late entry."), frappe.PermissionError)
	_add(doc, "Approved", comment)


def _set_cause(doc, action, reason):
	frappe.flags.twob_ledger_cause = (doc.doctype, doc.name, action, frappe.session.user, reason)
	# posting shifts the balances of later stock rows at once, before any repost: name the document in the archive
	frappe.db.sql("set @twob_run = %s", f"{doc.doctype} {doc.name}"[:140])
	frappe.db.after_rollback.add(forget_cause)


def forget_cause(doc=None, method=None):
	frappe.flags.twob_ledger_cause = None
	frappe.db.sql("set @twob_run = null")


def on_before_submit(doc, method=None):
	reason = None
	if enforced() and (state := lateness(doc))["late"]:
		entries = _entries(doc)
		asked = [e for e in entries if e.action == "Requested"]
		if not asked:
			frappe.throw(_("This document is {0} days late and changes the cost of {1} later documents. State a reason first.").format(
				state["days"], len(state["later"])), LateEntryError)
		if state["needs_approval"] and not any(e.action == "Approved" for e in entries):
			frappe.throw(_("This document is later than the {0} days allowed and needs an approval.").format(allowed_days()), LateEntryError)
		reason = asked[-1].reason
	_set_cause(doc, "Submit", reason)


def on_before_cancel(doc, method=None):
	from twob_core.approvals.engine import latest_request

	req = latest_request(doc.doctype, doc.name, "Cancel")
	_set_cause(doc, "Cancel", req.reason if req else None)


def on_repost_created(doc, method=None):
	"""Second line: a repost without a known source is refused, and so is the operation behind it."""
	cause = frappe.flags.twob_ledger_cause
	if not cause and frappe.flags.through_repost_item_valuation and doc.reposting_reference:
		cause = ("Repost Item Valuation", doc.reposting_reference, "Part of", frappe.session.user, None)
	if not cause:
		frappe.throw(_("A recalculation of stock value needs a source document."), LateEntryError)
	frappe.db.sql("insert into twob_ledger_cause (repost, voucher_type, voucher_no, action, user, reason) values (%s,%s,%s,%s,%s,%s)",
	              (doc.name, *cause))
