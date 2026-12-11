"""2B universal approval engine (Sprint 1.1, PO policy "Approval & Permission Policy: Final Decisions").

Enforcement lives in document hooks (``hooks.doc_events["*"]``), so it applies to every entry
point that ends in ``Document.submit()``: Desk UI, REST (/api/resource, frappe.client.submit),
RPC, Data Import, background jobs, scheduler and integrations. No user, including
Administrator, can post a governed document without an Approved request whose fingerprint
matches the document being posted.

Rules are data (``TwoB Approval Rule``): per company, document type, amount band, currency,
business unit (cost center) and an optional condition, each with one or more approval
levels. Nothing about thresholds or approvers is hardcoded here.
"""

from __future__ import annotations

import hashlib
import json
import sys

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime
from frappe.utils.safe_exec import safe_eval

RULE = "TwoB Approval Rule"
REQ = "TwoB Approval Request"
LOG = "TwoB Approval Log"

OPEN = ("Pending", "Approved")


class ApprovalRequiredError(frappe.PermissionError):
	"""Raised when a governed action is attempted without a valid approval (HTTP 403)."""


class SelfApprovalError(frappe.PermissionError):
	pass


# --------------------------------------------------------------------------- amounts

# doctype -> (amount field in document currency, amount field in company currency, currency field)
DEFAULT_AMOUNT = {
	"Purchase Invoice": ("grand_total", "base_grand_total", "currency"),
	"Sales Invoice": ("grand_total", "base_grand_total", "currency"),
	"Purchase Order": ("grand_total", "base_grand_total", "currency"),
	"Sales Order": ("grand_total", "base_grand_total", "currency"),
	"Purchase Receipt": ("grand_total", "base_grand_total", "currency"),
	"Delivery Note": ("grand_total", "base_grand_total", "currency"),
	"Journal Entry": ("total_debit", "total_debit", None),
	"Asset": ("net_purchase_amount", "net_purchase_amount", None),  # ERPNext v16 field
	"Asset Value Adjustment": ("difference_amount", "difference_amount", None),
	"Stock Reconciliation": ("difference_amount", "difference_amount", None),
}


def company_currency(doc) -> str | None:
	return frappe.get_cached_value("Company", doc.get("company"), "default_currency") if doc.get("company") else None


def doc_amounts(doc, override_field: str | None = None) -> tuple[float, float, str | None]:
	"""Return (amount in document currency, amount in company currency, document currency)."""
	ccy = company_currency(doc)
	if override_field:
		v = abs(flt(doc.get(override_field)))
		return v, v, ccy
	if doc.doctype == "Payment Entry":
		if doc.payment_type == "Receive":
			return flt(doc.received_amount), flt(doc.base_received_amount), doc.paid_to_account_currency or ccy
		return flt(doc.paid_amount), flt(doc.base_paid_amount), doc.paid_from_account_currency or ccy
	if doc.doctype == "Stock Entry":
		v = max(abs(flt(doc.total_outgoing_value)), abs(flt(doc.total_incoming_value)))
		return v, v, ccy
	spec = DEFAULT_AMOUNT.get(doc.doctype)
	if not spec:
		return 0.0, 0.0, ccy
	amt, base, cfield = spec
	return abs(flt(doc.get(amt))), abs(flt(doc.get(base))), (doc.get(cfield) if cfield else None) or ccy


SPECIFIC_CURRENCY = "Only documents in a specific currency"


def rule_currency(rule) -> str | None:
	"""Currency a rule is restricted to, or None for "any currency". Uses the explicit mode, never
	the bare Link value (Frappe pre-fills Link fields with user/global defaults)."""
	return rule.currency if rule.currency_mode == SPECIFIC_CURRENCY and rule.currency else None


def rule_amount(doc, rule) -> float | None:
	"""Amount the rule's band is compared with, or None if the rule's currency does not apply."""
	amount, base, ccy = doc_amounts(doc, rule.amount_field or None)
	if rule_currency(rule):
		return amount if ccy == rule_currency(rule) else None
	return base


def doc_cost_centers(doc) -> set[str]:
	out = {doc.get("cost_center")} if doc.get("cost_center") else set()
	for tdf in doc.meta.get_table_fields():
		for row in doc.get(tdf.fieldname) or []:
			if row.get("cost_center"):
				out.add(row.get("cost_center"))
	return out


# --------------------------------------------------------------------------- rules

def governed_doctypes() -> set[str]:
	return set(
		frappe.cache.get_value(
			"twob_governed_doctypes",
			lambda: frappe.get_all(RULE, filters={"enabled": 1}, pluck="document_type", distinct=True),
		)
		or []
	)


def clear_rule_cache():
	frappe.cache.delete_value("twob_governed_doctypes")


def _readonly_view(value):
	"""Plain attribute-only snapshot of a document for rule conditions: no methods, so a
	condition cannot call save/submit/db_set on the real document."""
	from types import SimpleNamespace

	if isinstance(value, dict):
		return SimpleNamespace(**{k: _readonly_view(v) for k, v in value.items() if not str(k).startswith("_")})
	if isinstance(value, list):
		return [_readonly_view(v) for v in value]
	return value


def _condition_ok(rule, doc, amount) -> bool:
	if not (rule.condition or "").strip():
		return True
	try:
		return bool(
			safe_eval(
				rule.condition.strip(),
				# globals (not locals) so names are visible inside generator expressions
				{"doc": _readonly_view(doc.as_dict(convert_dates_to_str=True)), "amount": amount,
				 "any": any, "all": all, "abs": abs, "len": len, "flt": flt, "cint": cint},
			)
		)
	except Exception as e:  # fail closed: a broken condition must not silently disable a control
		frappe.throw(
			_("Approval rule {0} has an invalid condition: {1}").format(rule.name, e),
			title=_("Approval rule error"),
		)


def find_rule(doc, purpose: str = "Submit"):
	"""The strictest matching enabled rule: highest priority, then most approval levels, then the
	more specific one (currency-specific, then business-unit-specific), then the higher minimum.
	Amount bands of rules in different currencies are never compared with each other directly."""
	if not doc.get("company") or doc.doctype not in governed_doctypes():
		return None
	names = frappe.get_all(
		RULE,
		filters={"enabled": 1, "document_type": doc.doctype, "purpose": purpose, "company": doc.company},
		pluck="name",
	)
	best, best_key = None, None
	for name in names:
		rule = frappe.get_doc(RULE, name)
		amount = rule_amount(doc, rule)
		if amount is None or amount < flt(rule.min_amount):
			continue
		if flt(rule.max_amount) and amount >= flt(rule.max_amount):
			continue
		if rule.cost_center and rule.cost_center not in doc_cost_centers(doc):
			continue
		if not _condition_ok(rule, doc, amount):
			continue
		key = (cint(rule.priority), len(rule.levels), 1 if rule_currency(rule) else 0, 1 if rule.cost_center else 0,
		       flt(rule.min_amount) if not rule_currency(rule) else 0.0)
		if best_key is None or key > best_key:
			best, best_key = rule, key
	return best


# --------------------------------------------------------------------------- fingerprint

HASH_TYPES = {"Currency", "Float", "Int", "Percent", "Check", "Link", "Dynamic Link", "Select", "Data", "Date"}
EXCLUDE_FIELDS = {
	"workflow_state", "status", "amended_from", "naming_series", "title", "posting_time",
	"set_posting_time", "due_date", "remarks", "user_remark",
}
EXCLUDE_TABLES = {"payment_schedule", "packed_items", "pricing_rules"}


def _norm(df, v):
	if df.fieldtype in ("Currency", "Float", "Percent"):
		return round(flt(v), 6)
	if df.fieldtype in ("Int", "Check"):
		return cint(v)
	return "" if v is None else str(v)


def _material(d, meta, header: bool) -> dict:
	out = {}
	for df in meta.fields:
		if df.fieldtype not in HASH_TYPES or df.read_only or df.fieldname in EXCLUDE_FIELDS:
			continue
		if df.fieldname.startswith("twob_"):
			continue
		if df.fieldtype == "Date":
			if not header:
				continue
			# posting_date is reset to "today" on submit unless the user fixed it explicitly
			if df.fieldname == "posting_date" and meta.has_field("set_posting_time") and not d.get("set_posting_time"):
				continue
		out[df.fieldname] = _norm(df, d.get(df.fieldname))
	return out


def fingerprint(doc) -> str:
	"""SHA-256 over the user-editable, material content of a document and its rows."""
	data = _material(doc, doc.meta, True)
	for tdf in doc.meta.get_table_fields():
		if tdf.fieldname in EXCLUDE_TABLES:
			continue
		cmeta = frappe.get_meta(tdf.options)
		data[tdf.fieldname] = [_material(r, cmeta, False) for r in doc.get(tdf.fieldname) or []]
	_a, base, ccy = doc_amounts(doc)
	data["__amount"] = round(base, 2)
	data["__currency"] = ccy or ""
	data["__name"] = doc.name
	raw = json.dumps(data, sort_keys=True, default=str)
	return hashlib.sha256(raw.encode()).hexdigest()


# --------------------------------------------------------------------------- state helpers

def latest_request(doctype: str, name: str, purpose: str = "Submit"):
	n = frappe.get_all(
		REQ,
		filters={"reference_doctype": doctype, "reference_name": name, "purpose": purpose},
		order_by="creation desc, name desc",
		pluck="name",
		limit=1,
	)
	return frappe.get_doc(REQ, n[0]) if n else None


def _log(action, doc_or_req, user=None, level=0, comment=None, request=None, doc_hash=None, ref=None):
	ref_doctype, ref_name = ref or (doc_or_req.reference_doctype, doc_or_req.reference_name)
	log = frappe.get_doc(
		{
			"doctype": LOG,
			"request": request,
			"reference_doctype": ref_doctype,
			"reference_name": ref_name,
			"action": action,
			"level": level,
			"user": user or frappe.session.user,
			"timestamp": now_datetime(),
			"doc_hash": doc_hash,
			"comment": comment,
		}
	)
	log.flags.twob_engine = True
	log.insert(ignore_permissions=True)
	return log


def _save_request(req):
	req.flags.twob_engine = True
	if req.is_new():
		req.insert(ignore_permissions=True)
	else:
		req.save(ignore_permissions=True)


def _mirror_status(doctype, name, status, request):
	"""Copy engine state to the read-only custom fields on the document (display only;
	the engine never trusts these fields)."""
	meta = frappe.get_meta(doctype)
	if meta.has_field("twob_approval_status"):
		frappe.db.set_value(
			doctype,
			name,
			{"twob_approval_status": status, "twob_approval_request": request},
			update_modified=False,
		)


def _new_request(doc, rule, purpose, user, comment=None):
	_amount, base, ccy = doc_amounts(doc, rule.amount_field or None)
	shown_amount = rule_amount(doc, rule)
	levels = sorted(rule.levels, key=lambda r: cint(r.level))
	req = frappe.get_doc(
		{
			"doctype": REQ,
			"reference_doctype": doc.doctype,
			"reference_name": doc.name,
			"purpose": purpose,
			"company": doc.get("company"),
			"status": "Pending",
			"rule": rule.name,
			"current_level": 1,
			"total_levels": len(levels),
			"amount": shown_amount,
			"currency": rule_currency(rule) or company_currency(doc),
			"requested_by": user,
			"requested_on": now_datetime(),
			"doc_hash": fingerprint(doc),
			"levels": [
				{"level": i + 1, "approver_role": lv.approver_role, "approver_user": lv.approver_user, "label": lv.label}
				for i, lv in enumerate(levels)
			],
		}
	)
	_save_request(req)
	_log("Requested", req, user=user, level=0, comment=comment, request=req.name, doc_hash=req.doc_hash)
	return req


def _invalidate(req, reason, user=None):
	req.status = "Invalidated"
	req.completed_on = now_datetime()
	_save_request(req)
	_log("Invalidated", req, user=user, level=req.current_level, comment=reason, request=req.name, doc_hash=req.doc_hash)


# --------------------------------------------------------------------------- system postings

# ERPNext functions that create and submit Journal Entries as a deterministic consequence of an
# already-controlled action (configured depreciation schedule; scrapping, which 2B gates behind
# an approved Dispose request). Detected from the call stack, which a client cannot forge.
SYSTEM_ORIGINS = {
	("erpnext.assets.doctype.asset.depreciation", "_make_journal_entry_for_depreciation"),
	("erpnext.assets.doctype.asset.depreciation", "create_journal_entry_for_scrap"),
	("erpnext.assets.doctype.asset.depreciation", "create_reverse_depreciation_entry"),
	# revaluation JE created by an (approval-governed) Asset Value Adjustment on its submit
	("erpnext.assets.doctype.asset_value_adjustment.asset_value_adjustment", "make_asset_revaluation_entry"),
	# exchange gain/loss booked while reconciling already-posted documents
	("erpnext.accounts.utils", "create_gain_loss_journal"),
	# scheduled deferred revenue/expense recognition from posted invoices
	("erpnext.accounts.deferred_revenue", "book_revenue_via_journal_entry"),
	# common-party advance netting created on submit of a posted invoice
	("erpnext.controllers.accounts_controller", "create_advance_and_reconcile"),
}


def system_origin(doc) -> str | None:
	if doc.doctype != "Journal Entry":
		return None
	f = sys._getframe(1)
	while f is not None:
		key = (f.f_globals.get("__name__"), f.f_code.co_name)
		if key in SYSTEM_ORIGINS:
			return key[1]
		f = f.f_back
	return None


# --------------------------------------------------------------------------- hooks

def _skip() -> bool:
	fl = frappe.flags
	return bool(fl.in_install or fl.in_patch or fl.in_migrate)


def on_validate(doc, method=None):
	"""Draft save: keep display fields truthful and invalidate approvals after a material change."""
	if _skip() or doc.docstatus != 0 or doc.doctype not in governed_doctypes():
		return
	if doc.meta.has_field("twob_approval_status"):
		# never trust client-supplied values
		doc.twob_approval_status = None
		doc.twob_approval_request = None
	if doc.is_new():
		return
	req = latest_request(doc.doctype, doc.name, "Submit")
	if not req:
		return
	if req.status in OPEN and fingerprint(doc) != req.doc_hash:
		_invalidate(req, _("Material change after the request; approval restarts from level 1"))
		rule = find_rule(doc, "Submit")
		if rule:
			req = _new_request(doc, rule, "Submit", frappe.session.user, comment=_("Automatic restart after change"))
	if doc.meta.has_field("twob_approval_status"):
		doc.twob_approval_status = req.status
		doc.twob_approval_request = req.name


def check_submit(doc, method=None):
	"""before_submit and on_submit: a governed document is posted only with a valid approval."""
	if _skip():
		return
	origin = system_origin(doc)
	if origin:
		if method == "on_submit":
			_log("System Posting", None, comment=origin, ref=(doc.doctype, doc.name))
		return
	if doc.doctype not in governed_doctypes():
		return
	req = latest_request(doc.doctype, doc.name, "Submit")
	if req and req.status == "Rejected":
		# a rejected document stays blocked even if an edit moved it below every threshold
		frappe.throw(
			_("{0} {1} was rejected ({2}) and cannot be posted.").format(_(doc.doctype), doc.name, req.name),
			ApprovalRequiredError,
			title=_("Rejected"),
		)
	rule = find_rule(doc, "Submit")
	if not rule:
		return
	status = req.status if req else _("Not requested")
	if not req or req.status != "Approved":
		frappe.throw(
			_("{0} {1} requires approval under rule {2} before posting (approval status: {3}).").format(
				_(doc.doctype), doc.name, frappe.bold(rule.name), frappe.bold(_(status))
			),
			ApprovalRequiredError,
			title=_("Approval required"),
		)
	if req.posted_on:
		frappe.throw(_("Approval {0} has already been used.").format(req.name), ApprovalRequiredError)
	if req.rule != rule.name:
		frappe.throw(
			_("Approval {0} was granted under rule {1}, but rule {2} now applies. Request approval again.").format(
				req.name, req.rule, rule.name
			),
			ApprovalRequiredError,
			title=_("Approval required"),
		)
	if fingerprint(doc) != req.doc_hash:
		frappe.throw(
			_("{0} {1} changed after approval {2}. Request approval again.").format(_(doc.doctype), doc.name, req.name),
			ApprovalRequiredError,
			title=_("Approval required"),
		)
	if method == "on_submit":
		req.posted_on = now_datetime()
		_save_request(req)
		_log("Posted", req, request=req.name, doc_hash=req.doc_hash)
		if doc.meta.has_field("twob_approval_status"):
			doc.db_set({"twob_approval_status": "Approved", "twob_approval_request": req.name}, update_modified=False)


def on_cancel(doc, method=None):
	if _skip() or doc.doctype not in governed_doctypes():
		return
	req = latest_request(doc.doctype, doc.name, "Submit")
	if req:
		_log("Cancelled", req, request=req.name, doc_hash=req.doc_hash)


def on_update_after_submit(doc, method=None):
	"""A submitted asset changed: invalidate a pending/unused disposal approval."""
	if _skip() or doc.doctype not in governed_doctypes() or frappe.flags.twob_executing_dispose == doc.name:
		return
	req = latest_request(doc.doctype, doc.name, "Dispose")
	if req and req.status in OPEN and not req.posted_on and fingerprint(doc) != req.doc_hash:
		_invalidate(req, _("Asset changed after the disposal request"))


# --------------------------------------------------------------------------- authority

def _approvers_so_far(req) -> set[str]:
	return set(
		frappe.get_all(LOG, filters={"request": req.name, "action": ["in", ["Approved", "Final Approval"]]}, pluck="user")
	)


def _level_row(req):
	for row in req.levels:
		if cint(row.level) == cint(req.current_level):
			return row
	frappe.throw(_("Approval request {0} has no level {1}").format(req.name, req.current_level))


def assert_can_act(req, user: str, doc=None):
	"""Authority + separation of duties for acting on the current level."""
	if user in ("Administrator", "Guest"):
		frappe.throw(_("{0} cannot approve or reject. Approvals require a named user.").format(user), frappe.PermissionError)
	row = _level_row(req)
	if row.approver_role not in frappe.get_roles(user):
		frappe.throw(
			_("Level {0} of {1} must be decided by role {2}.").format(req.current_level, req.name, frappe.bold(row.approver_role)),
			frappe.PermissionError,
			title=_("Not authorized"),
		)
	if row.approver_user and row.approver_user != user:
		frappe.throw(_("Level {0} is assigned to {1}.").format(req.current_level, row.approver_user), frappe.PermissionError)
	doc = doc or frappe.get_doc(req.reference_doctype, req.reference_name)
	if not frappe.has_permission(doc.doctype, "read", doc, user=user):
		frappe.throw(_("No access to {0} {1}").format(_(doc.doctype), doc.name), frappe.PermissionError)
	if user in (req.requested_by, doc.owner):
		frappe.throw(_("Self-approval is not allowed: you created or requested this document."), SelfApprovalError, title=_("Separation of duties"))
	if user in _approvers_so_far(req):
		frappe.throw(_("You already approved an earlier level of this request; another person must decide this level."), SelfApprovalError, title=_("Separation of duties"))
	return row


def can_act(req, user) -> bool:
	try:
		assert_can_act(req, user)
		return True
	except frappe.PermissionError:
		frappe.clear_last_message()
		return False


# --------------------------------------------------------------------------- execution

def _execute(req, doc):
	"""Perform the approved action in the approver's transaction (if posting fails, the final
	approval is rolled back with it).

	The posting runs under the requester's identity: the approval authorizes the action on the
	governed document itself (hence ignore_permissions on that document only), while documents
	ERPNext creates as a consequence (e.g. Asset Movement) are created with the requester's own
	rights. The approval grants nobody rights they did not already have. The approver is
	recorded in the log entry for the final approval."""
	approver = frappe.session.user
	frappe.set_user(req.requested_by)
	try:
		if req.purpose == "Submit":
			doc = frappe.get_doc(doc.doctype, doc.name)
			doc.flags.ignore_permissions = True
			doc.submit()
		elif req.purpose == "Dispose":
			from twob_core.overrides.assets import execute_scrap

			execute_scrap(doc.name, req)
	finally:
		frappe.set_user(approver)


# --------------------------------------------------------------------------- API

@frappe.whitelist(methods=["POST"])
def request_approval(doctype: str, name: str, purpose: str = "Submit", comment: str | None = None):
	user = frappe.session.user
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("write")
	if purpose == "Submit" and doc.docstatus != 0:
		frappe.throw(_("Only draft documents can be sent for approval."))
	if purpose == "Dispose":
		if doctype != "Asset" or doc.docstatus != 1 or doc.status in ("Scrapped", "Sold", "Cancelled", "Capitalized"):
			frappe.throw(_("Only an active submitted Asset can be sent for disposal approval."))
	elif purpose != "Submit":
		frappe.throw(_("Unknown approval purpose {0}").format(purpose))
	rule = find_rule(doc, purpose)
	if not rule:
		frappe.throw(_("No approval rule applies to {0} {1} ({2}).").format(_(doctype), name, purpose))
	h = fingerprint(doc)
	prev = latest_request(doctype, name, purpose)
	if prev and prev.status in OPEN and not prev.posted_on:
		if prev.doc_hash == h:
			frappe.throw(_("Approval {0} is already {1}.").format(prev.name, _(prev.status)))
		_invalidate(prev, _("Superseded by a new request after change"), user)
	if prev and prev.status == "Rejected" and prev.doc_hash == h:
		frappe.throw(
			_("{0} {1} was rejected ({2}). Change the document before requesting approval again.").format(_(doctype), name, prev.name),
			title=_("Rejected"),
		)
	req = _new_request(doc, rule, purpose, user, comment)
	if purpose == "Submit":
		_mirror_status(doctype, name, "Pending", req.name)
	return {"request": req.name, "rule": rule.name, "levels": req.total_levels}


@frappe.whitelist(methods=["POST"])
def approve(request: str, comment: str | None = None):
	user = frappe.session.user
	req = frappe.get_doc(REQ, request)
	if req.status != "Pending":
		frappe.throw(_("Approval {0} is {1}, not Pending.").format(req.name, _(req.status)))
	doc = frappe.get_doc(req.reference_doctype, req.reference_name)
	assert_can_act(req, user, doc)
	expected_docstatus = 0 if req.purpose == "Submit" else 1
	if doc.docstatus != expected_docstatus or fingerprint(doc) != req.doc_hash:
		_invalidate(req, _("Document changed or posted outside the approval"), user)
		frappe.db.commit()  # keep the invalidation even though this call fails
		frappe.throw(_("{0} {1} changed since the request; it was invalidated.").format(_(doc.doctype), doc.name), ApprovalRequiredError)
	final = cint(req.current_level) >= cint(req.total_levels)
	_log("Final Approval" if final else "Approved", req, level=req.current_level, comment=comment, request=req.name, doc_hash=req.doc_hash)
	if final:
		req.status = "Approved"
		req.completed_on = now_datetime()
	else:
		req.current_level = cint(req.current_level) + 1
	_save_request(req)
	if req.purpose == "Submit":
		_mirror_status(doc.doctype, doc.name, req.status, req.name)
	posted = False
	if final and cint(frappe.db.get_value(RULE, req.rule, "submit_on_final_approval")):
		_execute(req, doc)
		posted = True
	return {"request": req.name, "status": req.status, "current_level": req.current_level, "posted": posted}


@frappe.whitelist(methods=["POST"])
def reject(request: str, reason: str):
	if not (reason or "").strip():
		frappe.throw(_("A reason is required to reject."))
	user = frappe.session.user
	req = frappe.get_doc(REQ, request)
	if req.status != "Pending":
		frappe.throw(_("Approval {0} is {1}, not Pending.").format(req.name, _(req.status)))
	assert_can_act(req, user)
	req.status = "Rejected"
	req.completed_on = now_datetime()
	_save_request(req)
	_log("Rejected", req, level=req.current_level, comment=reason, request=req.name, doc_hash=req.doc_hash)
	if req.purpose == "Submit":
		_mirror_status(req.reference_doctype, req.reference_name, "Rejected", req.name)
	return {"request": req.name, "status": req.status}


@frappe.whitelist()
def get_status(doctype: str, name: str):
	"""Current approval state and full history for one document (form sidebar / API)."""
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("read")
	user = frappe.session.user
	reqs = frappe.get_all(
		REQ,
		filters={"reference_doctype": doctype, "reference_name": name},
		fields=["name", "purpose", "status", "rule", "current_level", "total_levels", "requested_by", "requested_on", "posted_on"],
		order_by="creation desc",
	)
	history = frappe.get_all(
		LOG,
		filters={"reference_doctype": doctype, "reference_name": name},
		fields=["name", "request", "action", "level", "user", "timestamp", "comment"],
		order_by="timestamp asc, name asc",
	)
	latest = reqs[0] if reqs else None
	can = False
	if latest and latest.status == "Pending":
		can = can_act(frappe.get_doc(REQ, latest.name), user)
	rules = {p: (r.name if (r := find_rule(doc, p)) else None) for p in (["Submit", "Dispose"] if doctype == "Asset" else ["Submit"])}
	return {"rules": rules, "latest": latest, "requests": reqs, "history": history, "can_decide": can}


@frappe.whitelist()
def get_my_pending_approvals():
	"""Pending requests the current user may decide now (dashboard)."""
	user = frappe.session.user
	roles = set(frappe.get_roles(user))
	out = []
	for r in frappe.get_all(REQ, filters={"status": "Pending"}, pluck="name", order_by="requested_on asc"):
		req = frappe.get_doc(REQ, r)
		row = next((x for x in req.levels if cint(x.level) == cint(req.current_level)), None)
		if not row or row.approver_role not in roles:
			continue
		if not can_act(req, user):
			continue
		out.append(
			{
				"request": req.name,
				"reference_doctype": req.reference_doctype,
				"reference_name": req.reference_name,
				"purpose": req.purpose,
				"company": req.company,
				"amount": req.amount,
				"currency": req.currency,
				"level": req.current_level,
				"total_levels": req.total_levels,
				"approver_role": row.approver_role,
				"requested_by": req.requested_by,
				"requested_on": req.requested_on,
				"rule": req.rule,
			}
		)
	return out
