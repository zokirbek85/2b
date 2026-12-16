"""2B universal approval engine.

Policy: "Approval & Permission Policy: Final Decisions" (D12), with D13 clarifications and the
cancellation policy (D14).

Enforcement lives in document hooks (``hooks.doc_events["*"]``), so it applies to every entry
point that ends in ``Document.submit()`` or ``Document.cancel()``: Desk UI, REST, RPC, Data Import,
background jobs, scheduler and integrations. Nobody, including Administrator, can post or cancel
a governed document without an approved request whose fingerprint matches the document.

Rules are data (``TwoB Approval Rule``). The engine evaluates only a rule's *active
configuration*, which a second authorized person has activated (dual control, see
``twob_core.dual_control``). Draft edits to a rule have no effect until then.
"""

from __future__ import annotations

import hashlib
import json
import sys

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, now_datetime
from frappe.utils.safe_exec import safe_eval

RULE = "TwoB Approval Rule"
REQ = "TwoB Approval Request"
LOG = "TwoB Approval Log"

OPEN = ("Pending", "Approved")
PURPOSES = ("Submit", "Cancel", "Dispose", "Post Payroll")
# purpose -> permission the requester must hold, at request time and again at execution
PURPOSE_PTYPE = {"Submit": "submit", "Cancel": "cancel", "Dispose": "write", "Post Payroll": "write"}

# Posted financial and stock documents: cancellation always needs an approved request. With no
# matching Cancel rule the cancellation is refused (fail closed).
CANCEL_GOVERNED = {
	"Journal Entry", "Payment Entry", "Purchase Invoice", "Sales Invoice", "POS Invoice",
	"Purchase Receipt", "Delivery Note", "Stock Entry", "Stock Reconciliation", "Landed Cost Voucher",
	"Asset", "Asset Value Adjustment", "Asset Capitalization", "Asset Repair", "Period Closing Voucher",
	"Exchange Rate Revaluation", "Invoice Discounting", "Payroll Entry", "Salary Slip",
	"Expense Claim", "Subcontracting Receipt", "Salary Structure Assignment", "Additional Salary",
}

# G51: document types of the approval policy (D12, D15). A company posts them only when it has an active
# posting rule for the type (fail closed, like cancellation). The amount limits stay data of the rules.
SUBMIT_GOVERNED = {
	"Payment Entry", "Journal Entry", "Purchase Invoice", "Sales Invoice", "Asset", "Asset Value Adjustment",
	"Stock Reconciliation", "Stock Entry", "Payroll Entry", "Salary Slip", "Salary Structure Assignment", "Additional Salary",
}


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
	"Payroll Entry": (None, None, "currency"),  # computed from salary slips, see doc_amounts
	"Salary Slip": ("gross_pay", "base_gross_pay", "currency"),
	"Salary Structure Assignment": ("base", "base", "currency"),
	"Additional Salary": ("amount", "amount", "currency"),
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
	if doc.doctype == "Payroll Entry":
		if doc.is_new():
			return 0.0, 0.0, doc.get("currency") or ccy
		v = flt(frappe.db.sql("select coalesce(sum(gross_pay),0) from `tabSalary Slip` where payroll_entry=%s and docstatus<2",
		                      doc.name)[0][0])
		rate = flt(doc.get("exchange_rate")) or 1
		return v, v * rate, doc.get("currency") or ccy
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


# --------------------------------------------------------------------------- closed periods

def closed_period_reason(doc) -> str | None:
	"""Why the document's posting date lies in a closed accounting period, or None."""
	date = doc.get("posting_date") or doc.get("transaction_date") or doc.get("purchase_date")
	company = doc.get("company")
	if not date or not company:
		return None
	date = getdate(date)
	frozen = frappe.db.get_value("Company", company, "accounts_frozen_till_date")
	if frozen and date <= getdate(frozen):
		return _("accounts frozen up to {0}").format(frozen)
	ap = frappe.db.sql(
		"""select ap.name from `tabAccounting Period` ap join `tabClosed Document` cd on cd.parent = ap.name
		where ap.company=%s and %s between ap.start_date and ap.end_date and cd.document_type=%s and cd.closed=1
		limit 1""",
		(company, date, doc.doctype),
	)
	if ap:
		return _("accounting period {0} is closed").format(ap[0][0])
	pcv = frappe.db.sql(
		"""select name from `tabPeriod Closing Voucher` where company=%s and docstatus=1
		and %s <= period_end_date limit 1""",
		(company, date),
	)
	if pcv:
		return _("period closed by {0}").format(pcv[0][0])
	return None


# --------------------------------------------------------------------------- rules (active configuration only)

def _active_rules() -> list[frappe._dict]:
	def load():
		out = []
		for r in frappe.get_all(RULE, filters={"active_config": ["is", "set"]}, fields=["name", "active_config"]):
			cfg = json.loads(r.active_config)
			cfg["name"] = r.name
			out.append(cfg)
		return out

	rows = frappe.cache.get_value("twob_active_rules", load) or []
	rules = []
	for cfg in rows:
		rule = frappe._dict(cfg)
		rule.levels = [frappe._dict(lv) for lv in cfg.get("levels") or []]
		rules.append(rule)
	return rules


def get_active_rule(name):
	return next((r for r in _active_rules() if r.name == name), None)


def governed_doctypes() -> set[str]:
	return {r.document_type for r in _active_rules() if cint(r.enabled)}


def clear_rule_cache():
	frappe.cache.delete_value("twob_active_rules")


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
	"""The strictest matching active rule: highest priority, then most approval levels, then the
	more specific one (currency-specific, then business-unit-specific), then the higher minimum.
	Amount bands of rules in different currencies are never compared with each other directly."""
	if not doc.get("company"):
		return None
	best, best_key = None, None
	for rule in _active_rules():
		if not (cint(rule.enabled) and rule.document_type == doc.doctype and rule.purpose == purpose
		        and rule.company == doc.company):
			continue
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


def has_posting_rule(company: str | None, doctype: str) -> bool:
	return bool(company) and any(cint(r.enabled) and r.company == company and r.document_type == doctype and r.purpose == "Submit"
	                             for r in _active_rules())


def is_governed(doc, purpose) -> bool:
	if doc.doctype in {"Cancel": CANCEL_GOVERNED, "Submit": SUBMIT_GOVERNED}.get(purpose, ()):
		return True
	return doc.doctype in governed_doctypes()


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


def fingerprint(doc, purpose=None) -> str:
	"""SHA-256 over the user-editable, material content of a document and its rows.

	For a "Post Payroll" approval it also covers the computed salary slips of the Payroll Entry
	(the Submit approval of the entry is given before the slips exist)."""
	data = _material(doc, doc.meta, True)
	for tdf in doc.meta.get_table_fields():
		if tdf.fieldname in EXCLUDE_TABLES:
			continue
		cmeta = frappe.get_meta(tdf.options)
		data[tdf.fieldname] = [_material(r, cmeta, False) for r in doc.get(tdf.fieldname) or []]
	if purpose == "Post Payroll" and doc.doctype == "Payroll Entry" and not doc.is_new():
		# the computed salary slips are what gets posted: any recalculation changes the fingerprint
		data["__slips"] = [list(r) for r in frappe.db.sql(
			"""select name, employee, round(gross_pay, 2), round(total_deduction, 2), round(net_pay, 2), payment_days
			from `tabSalary Slip` where payroll_entry=%s and docstatus < 2 order by name""", doc.name)]
	# a Payroll Entry's amount is the sum of its slips: material only for the posting approval
	_a, base, ccy = doc_amounts(doc) if (doc.doctype != "Payroll Entry" or purpose == "Post Payroll") else (0, 0, None)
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


def log_event(action, ref, user=None, level=0, comment=None, request=None, doc_hash=None):
	"""Append to the hash-chained audit trail (TwoB Approval Log)."""
	log = frappe.get_doc(
		{
			"doctype": LOG,
			"request": request,
			"reference_doctype": ref[0],
			"reference_name": ref[1],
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


def _log(action, req, user=None, level=0, comment=None):
	return log_event(action, (req.reference_doctype, req.reference_name), user=user, level=level, comment=comment,
	                 request=req.name, doc_hash=req.doc_hash)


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


def _levels_for(rule, doc, purpose):
	levels = [frappe._dict(lv) for lv in sorted(rule.levels, key=lambda r: cint(r.level))]
	reason = closed_period_reason(doc) if purpose in ("Cancel", "Submit") else None
	if reason:
		extra = rule.closed_period_role or "2B Chief Financial Officer"
		levels.append(frappe._dict(approver_role=extra, approver_user=None,
		                           label=_("Closed period ({0})").format(reason)))
	return levels, reason


def _new_request(doc, rule, purpose, user, comment=None):
	levels, closed = _levels_for(rule, doc, purpose)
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
			"amount": rule_amount(doc, rule),
			"currency": rule_currency(rule) or company_currency(doc),
			"requested_by": user,
			"requested_on": now_datetime(),
			"reason": comment,
			"closed_period": closed,
			"doc_hash": fingerprint(doc, purpose),
			"levels": [
				{"level": i + 1, "approver_role": lv.approver_role, "approver_user": lv.approver_user, "label": lv.label}
				for i, lv in enumerate(levels)
			],
		}
	)
	_save_request(req)
	_log("Requested", req, user=user, level=0, comment=comment)
	return req


def _invalidate(req, reason, user=None):
	req.status = "Invalidated"
	req.completed_on = now_datetime()
	_save_request(req)
	_log("Invalidated", req, user=user, level=req.current_level, comment=reason)


# --------------------------------------------------------------------------- system postings

# ERPNext/HRMS functions that submit or cancel Journal Entries as a deterministic consequence of an
# already-controlled action. Detected from the call stack, which a client cannot forge.
SYSTEM_ORIGINS = {
	# configured depreciation schedule; scrap of an approved disposal; depreciation reversal
	("erpnext.assets.doctype.asset.depreciation", "_make_journal_entry_for_depreciation"),
	("erpnext.assets.doctype.asset.depreciation", "create_journal_entry_for_scrap"),
	("erpnext.assets.doctype.asset.depreciation", "create_reverse_depreciation_entry"),
	# revaluation JE created by an (approval-governed) Asset Value Adjustment on its submit
	("erpnext.assets.doctype.asset_value_adjustment.asset_value_adjustment", "make_asset_revaluation_entry"),
	# exchange gain/loss booked while reconciling already-posted documents, and its reversal
	("erpnext.accounts.utils", "create_gain_loss_journal"),
	("erpnext.accounts.utils", "cancel_exchange_gain_loss_journal"),
	# scheduled deferred revenue/expense recognition from posted invoices
	("erpnext.accounts.deferred_revenue", "book_revenue_via_journal_entry"),
	# common-party advance netting created / reversed with a posted invoice
	("erpnext.controllers.accounts_controller", "create_advance_and_reconcile"),
	("erpnext.accounts.utils", "cancel_common_party_journal"),
	# payroll accrual / employer contribution entries; allowed only inside the atomic 2B posting (B1)
	("hrms.payroll.doctype.payroll_entry.payroll_entry", "make_accrual_jv_entry"),
}
# Salary slips posted by a payroll run: the atomic 2B routine (allowed under its approval) and
# Frappe HR's own bulk routine (detected so that it is refused with a clear reason)
SYSTEM_SLIP_ORIGINS = {
	("twob_core.approvals.payroll", "post_payroll"),
	("hrms.payroll.doctype.payroll_entry.payroll_entry", "submit_salary_slips_for_employees"),
}


# Payroll cancellation (B3): the slips and accrual entries of a payroll are cancelled only by the
# Payroll Entry's own cancellation, while the 2B routine cancels it under its approved request.
PAYROLL_CANCEL_ORIGINS = {
	("twob_core.overrides.payroll", "delete_linked_salary_slips"),
	("hrms.payroll.doctype.payroll_entry.payroll_entry", "delete_linked_salary_slips"),  # detected and refused
	("hrms.payroll.doctype.payroll_entry.payroll_entry", "cancel_linked_journal_entries"),
}


def system_origin(doc, cancel: bool = False):
	"""(function name, frame) of the ERPNext/HRMS routine that is posting (or, with cancel, cancelling)
	this document, or None."""
	if doc.doctype == "Journal Entry":
		origins = SYSTEM_ORIGINS | PAYROLL_CANCEL_ORIGINS if cancel else SYSTEM_ORIGINS
	elif doc.doctype == "Salary Slip":
		origins = PAYROLL_CANCEL_ORIGINS if cancel else SYSTEM_SLIP_ORIGINS
	else:
		return None
	f = sys._getframe(1)
	while f is not None:
		key = (f.f_globals.get("__name__"), f.f_code.co_name)
		if key in origins:
			return key[1], f
		f = f.f_back
	return None


def payroll_posting_request(payroll_entry_name):
	"""The approved, unused, still-matching Post Payroll request for a Payroll Entry, else throw."""
	pe = frappe.get_doc("Payroll Entry", payroll_entry_name)
	req = latest_request("Payroll Entry", pe.name, "Post Payroll")
	if not req or req.status != "Approved" or req.posted_on:
		frappe.throw(
			_("Posting payroll {0} requires an approved payroll posting request (status: {1}).").format(
				pe.name, _(req.status) if req else _("Not requested")),
			ApprovalRequiredError, title=_("Approval required"),
		)
	if fingerprint(pe, "Post Payroll") != req.doc_hash:
		frappe.throw(_("Salary slips of {0} changed after approval {1} (recalculation or salary change). Request approval again.").format(
			pe.name, req.name), ApprovalRequiredError, title=_("Approval required"))
	return req


def _origin_ok(doc, origin) -> bool:
	"""A system routine may post only on the back of the approval that governs its source.

	Payroll (B1): slips and accrual entries are system postings only while the atomic 2B routine
	posts that Payroll Entry; it has already verified the approval and the slip fingerprint after
	locking the slips. Anything else, including Frappe HR's own bulk submission, is refused."""
	from twob_core.approvals.payroll import posting_in_progress

	name, frame = origin
	if name in ("post_payroll", "submit_salary_slips_for_employees"):
		if name == "post_payroll" and posting_in_progress(doc.payroll_entry):
			return True
		frappe.throw(_("Salary slips are posted only together with the payroll accrual through an approved payroll "
		               "posting request ({0}).").format(doc.payroll_entry or _("no payroll")), ApprovalRequiredError,
		             title=_("Approval required"))
	if name == "make_accrual_jv_entry":
		pe = frame.f_locals["self"].name
		if not posting_in_progress(pe):
			frappe.throw(_("Payroll accounting entries for {0} are created only by the approved atomic payroll posting.").format(pe),
			             ApprovalRequiredError, title=_("Approval required"))
		return True
	return True


def _cancel_origin_ok(doc, origin) -> bool:
	"""Payroll (B3): slips and payroll journal entries are cancelled by a system routine only while
	the 2B routine cancels that Payroll Entry under its approved cancellation request."""
	from twob_core.approvals.payroll import cancellation_in_progress

	name, frame = origin
	if (name, frame.f_globals.get("__name__")) == ("delete_linked_salary_slips", "twob_core.overrides.payroll") or \
	   name == "cancel_linked_journal_entries":
		pe = frame.f_locals["self"].name
		if cancellation_in_progress(pe) and (doc.doctype != "Salary Slip" or doc.payroll_entry == pe):
			return True
	if name in ("delete_linked_salary_slips", "cancel_linked_journal_entries"):
		frappe.throw(_("Salary slips and payroll entries are cancelled only together, through an approved cancellation "
		               "of their Payroll Entry."), ApprovalRequiredError, title=_("Approval required"))
	return True


def payroll_posted_slip(doc) -> bool:
	"""A salary slip posted by a payroll run (its accrual is in the payroll's journal entry)."""
	return doc.doctype == "Salary Slip" and bool(doc.get("payroll_entry")) and bool(doc.get("journal_entry"))


def payroll_journal(doc) -> str | None:
	"""The Payroll Entry whose accrual / employer-contribution entry this Journal Entry is, else None."""
	if doc.doctype != "Journal Entry":
		return None
	return next((a.reference_name for a in doc.get("accounts") or [] if a.reference_type == "Payroll Entry"), None)


def parties(req) -> dict:
	"""Requester and the approvers so far, from the request and its audit trail."""
	approvers = frappe.get_all(LOG, filters={"request": req.name, "action": ["in", ("Approved", "Final Approval")]},
	                           fields=["user"], order_by="creation", pluck="user")
	return {"requested_by": req.requested_by, "approved_by": approvers}


# --------------------------------------------------------------------------- hooks

def _skip() -> bool:
	fl = frappe.flags
	return bool(fl.in_install or fl.in_patch or fl.in_migrate)


def on_validate(doc, method=None):
	"""Draft save: keep display fields truthful; rejected drafts are frozen; a material change
	invalidates pending/approved requests and restarts the approval."""
	if _skip() or doc.docstatus != 0:
		return
	if doc.meta.has_field("twob_supersedes") and doc.get("twob_supersedes"):
		_validate_supersedes(doc)
	if doc.doctype not in governed_doctypes():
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
	if req.status == "Rejected":
		frappe.throw(
			_("{0} {1} was rejected ({2}) and is permanently blocked. Create a corrected document instead.").format(
				_(doc.doctype), doc.name, req.name),
			ApprovalRequiredError, title=_("Rejected"),
		)
	if req.status in OPEN and fingerprint(doc) != req.doc_hash:
		_invalidate(req, _("Material change after the request; approval restarts from level 1"))
		rule = find_rule(doc, "Submit")
		if rule:
			req = _new_request(doc, rule, "Submit", frappe.session.user, comment=_("Automatic restart after change"))
	if doc.meta.has_field("twob_approval_status"):
		doc.twob_approval_status = req.status
		doc.twob_approval_request = req.name


def _validate_supersedes(doc):
	old = doc.twob_supersedes
	if old == doc.name or not frappe.db.exists(doc.doctype, old):
		frappe.throw(_("Replaced document {0} not found.").format(old))
	req = latest_request(doc.doctype, old, "Submit")
	if not req or req.status != "Rejected":
		frappe.throw(_("{0} can only replace a rejected document.").format(doc.doctype))
	if frappe.db.get_value(doc.doctype, old, "company") != doc.get("company"):
		frappe.throw(_("The corrected document must belong to the same company."))


def _require_approved(doc, purpose):
	"""Common check for posting and cancelling. Returns the request, or None if not governed."""
	req = latest_request(doc.doctype, doc.name, purpose)
	if req and req.status == "Rejected":
		frappe.throw(
			_("{0} {1}: {2} was rejected ({3}) and is permanently blocked.").format(
				_(doc.doctype), doc.name, _(purpose), req.name),
			ApprovalRequiredError, title=_("Rejected"),
		)
	rule = find_rule(doc, purpose)
	if not rule:
		if purpose == "Cancel" and doc.doctype in CANCEL_GOVERNED:
			frappe.throw(
				_("Cancelling {0} {1} requires an approved cancellation request, and no cancellation rule is configured for it.").format(
					_(doc.doctype), doc.name),
				ApprovalRequiredError, title=_("Approval required"),
			)
		if purpose == "Submit" and doc.doctype in SUBMIT_GOVERNED and not has_posting_rule(doc.get("company"), doc.doctype):
			frappe.throw(
				_("{0} {1} cannot be posted: company {2} has no active approval rule for {0}. An administrator prepares the rules "
				  "(TwoB Approval Rule) and a second person activates them.").format(_(doc.doctype), doc.name, frappe.bold(doc.get("company") or "-")),
				ApprovalRequiredError, title=_("Company is not open for posting"),
			)
		return None
	status = req.status if req else _("Not requested")
	if not req or req.status != "Approved":
		frappe.throw(
			_("{0} {1} requires approval under rule {2} before {3} (approval status: {4}).").format(
				_(doc.doctype), doc.name, frappe.bold(rule.name), _("cancellation") if purpose == "Cancel" else _("posting"),
				frappe.bold(_(status))),
			ApprovalRequiredError, title=_("Approval required"),
		)
	if req.posted_on:
		frappe.throw(_("Approval {0} has already been used.").format(req.name), ApprovalRequiredError)
	if frappe.session.user in ("Administrator", "Guest"):
		# PO 2026-12-12: an approved action is executed by a named user with the 2B rights for it
		# (auto-execution runs as the requester); Administrator's unrestricted permissions do not count
		frappe.throw(_("{0} cannot execute approved actions; a named user with the rights for {1} {2} must do it.").format(
			frappe.session.user, _(doc.doctype), doc.name), ApprovalRequiredError, title=_("Approval required"))
	if req.rule != rule.name:
		frappe.throw(
			_("Approval {0} was granted under rule {1}, but rule {2} now applies. Request approval again.").format(
				req.name, req.rule, rule.name),
			ApprovalRequiredError, title=_("Approval required"),
		)
	if fingerprint(doc, purpose) != req.doc_hash:
		frappe.throw(
			_("{0} {1} changed after approval {2}. Request approval again.").format(_(doc.doctype), doc.name, req.name),
			ApprovalRequiredError, title=_("Approval required"),
		)
	return req


def check_submit(doc, method=None):
	"""before_submit and on_submit: a governed document is posted only with a valid approval."""
	if _skip():
		return
	origin = system_origin(doc)
	if origin and _origin_ok(doc, origin):
		if method == "on_submit":
			log_event("System Posting", (doc.doctype, doc.name), comment=origin[0])
			if origin[0] == "make_accrual_jv_entry":
				from twob_core.testing import maybe_fail

				maybe_fail("payroll.accrual_on_submit", origin[1].f_locals["self"].name)
		return
	if not is_governed(doc, "Submit"):
		return
	req = _require_approved(doc, "Submit")
	if req and method == "on_submit":
		req.posted_on = now_datetime()
		_save_request(req)
		_log("Posted", req)
		if doc.meta.has_field("twob_approval_status"):
			doc.db_set({"twob_approval_status": "Approved", "twob_approval_request": req.name}, update_modified=False)


def check_cancel(doc, method=None):
	"""before_cancel and on_cancel: posted financial/stock documents are cancelled (reversed) only
	with an approved cancellation request."""
	if _skip():
		return
	origin = system_origin(doc, cancel=True)
	if origin and _cancel_origin_ok(doc, origin):
		if method == "on_cancel":
			log_event("System Cancellation", (doc.doctype, doc.name), comment=origin[0])
			if origin[0] == "cancel_linked_journal_entries":
				from twob_core.testing import maybe_fail

				maybe_fail("payroll_cancel.journal_on_cancel", origin[1].f_locals["self"].name)
		return
	if payroll_posted_slip(doc):
		frappe.throw(_("Salary slip {0} was posted with payroll {1}; it is cancelled only together with the payroll "
		               "(approved cancellation of the Payroll Entry).").format(doc.name, doc.payroll_entry),
		             ApprovalRequiredError, title=_("Approval required"))
	if payroll_journal(doc):
		frappe.throw(_("Journal Entry {0} is the accounting entry of payroll {1}; it is reversed only together with the "
		               "payroll (approved cancellation of the Payroll Entry).").format(doc.name, payroll_journal(doc)),
		             ApprovalRequiredError, title=_("Approval required"))
	if doc.doctype == "Payroll Entry" and not _payroll_cancel_ok(doc):
		frappe.throw(_("Payroll Entry {0} is cancelled only through the 2B payroll cancellation.").format(doc.name),
		             ApprovalRequiredError, title=_("Approval required"))
	if doc.doctype == "Payroll Entry" and method == "on_cancel":
		# verified in before_cancel and by the payroll routine (Frappe HR has reset the slip flags by
		# now, so the fingerprint is not recomputed); marked used here, and the routine verifies the
		# reversal and writes the "Cancelled" entry
		req = latest_request(doc.doctype, doc.name, "Cancel")
		req.posted_on = now_datetime()
		_save_request(req)
		return
	if not is_governed(doc, "Cancel"):
		return
	req = _require_approved(doc, "Cancel")
	if req and method == "on_cancel":
		req.posted_on = now_datetime()
		_save_request(req)
		gl = frappe.get_all("GL Entry", filters={"voucher_type": doc.doctype, "voucher_no": doc.name},
		                    fields=["name", "posting_date", "is_cancelled"], order_by="creation")
		_log("Cancelled", req, comment=_("Reason: {0}. Ledger rows for the voucher after reversal: {1}").format(
			req.reason, len(gl)))


def _payroll_cancel_ok(doc) -> bool:
	from twob_core.approvals.payroll import cancellation_in_progress

	return cancellation_in_progress(doc.name)


def on_update_after_submit(doc, method=None):
	"""A submitted document changed: invalidate an open disposal or cancellation approval."""
	if _skip() or frappe.flags.twob_executing_dispose == doc.name:
		return
	for purpose in ("Dispose", "Cancel"):
		req = latest_request(doc.doctype, doc.name, purpose)
		if req and req.status in OPEN and not req.posted_on and fingerprint(doc, purpose) != req.doc_hash:
			_invalidate(req, _("Document changed after the {0} request").format(_(purpose)))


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


def assert_requester_can_execute(user, doc, purpose):
	"""The requester's own rights, checked at request time and re-checked at execution time."""
	if not cint(frappe.db.get_value("User", user, "enabled")):
		frappe.throw(_("Requester {0} is disabled; the approved action cannot be executed.").format(user), frappe.PermissionError)
	ptype = PURPOSE_PTYPE[purpose]
	ok = frappe.has_permission(doc.doctype, ptype, doc, user=user)
	if purpose == "Dispose":
		ok = ok and frappe.has_permission("Journal Entry", "submit", user=user)
	if purpose == "Post Payroll":
		ok = ok and frappe.has_permission("Salary Slip", "submit", user=user)
	if not ok:
		frappe.throw(
			_("{0} does not have the {1} right on {2} {3}; the action must be requested by someone who does.").format(
				user, _(ptype), _(doc.doctype), doc.name),
			frappe.PermissionError, title=_("Not authorized"),
		)


# --------------------------------------------------------------------------- execution

def _execute(req, doc):
	"""Perform the approved action in the approver's transaction (if it fails, the final approval
	is rolled back with it).

	D13: the action runs as the original requester with the requester's own permissions, which are
	re-validated now. No permission check is skipped and the approver's rights are never used."""
	approver = frappe.session.user
	assert_requester_can_execute(req.requested_by, doc, req.purpose)
	frappe.set_user(req.requested_by)
	prev_approver, frappe.flags.twob_approver = frappe.flags.twob_approver, approver
	try:
		doc = frappe.get_doc(doc.doctype, doc.name)
		if req.purpose == "Submit":
			try:
				doc.submit()
			except Exception:
				# hrms rolls back and records the real cause on the Payroll Entry (slip creation)
				if doc.doctype == "Payroll Entry":
					cause = frappe.db.get_value("Payroll Entry", doc.name, "error_message")
					if cause:
						frappe.throw(_("Payroll {0} could not be submitted: {1}").format(doc.name, cause),
						             title=_("Payroll error"))
				raise
		elif req.purpose == "Cancel":
			doc.cancel()
		elif req.purpose == "Dispose":
			from twob_core.overrides.assets import scrap_asset

			scrap_asset(doc.name)
		elif req.purpose == "Post Payroll":
			from twob_core.approvals.payroll import run_posting

			run_posting(doc.name, req.name, decided_by=approver)  # all slips + accrual entry, or nothing (B1/B2)
	finally:
		frappe.set_user(approver)
		frappe.flags.twob_approver = prev_approver


# --------------------------------------------------------------------------- API

@frappe.whitelist(methods=["POST"])
def request_approval(doctype: str, name: str, purpose: str = "Submit", comment: str | None = None):
	user = frappe.session.user
	if user == "Administrator":
		frappe.throw(_("Administrator cannot request approvals; use a named user."), frappe.PermissionError)
	if purpose not in PURPOSES:
		frappe.throw(_("Unknown approval purpose {0}").format(purpose))
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("read")
	if purpose == "Submit" and doc.docstatus != 0:
		frappe.throw(_("Only draft documents can be sent for approval."))
	if purpose == "Cancel":
		if doc.docstatus != 1:
			frappe.throw(_("Only posted documents can be cancelled."))
		if payroll_journal(doc):
			frappe.throw(_("Journal Entry {0} belongs to payroll {1}. Request cancellation of the Payroll Entry; its "
			               "slips and accrual entries are reversed together.").format(doc.name, payroll_journal(doc)))
		if payroll_posted_slip(doc):
			frappe.throw(_("Salary slip {0} was posted with payroll {1}. Request cancellation of the Payroll Entry; its "
			               "slips and accrual entries are reversed together.").format(doc.name, doc.payroll_entry))
		if not (comment or "").strip():
			frappe.throw(_("A cancellation reason is mandatory."))
	if purpose == "Post Payroll" and (doctype != "Payroll Entry" or doc.docstatus != 1 or not cint(doc.salary_slips_created)
	                                  or cint(doc.salary_slips_submitted)):
		frappe.throw(_("Payroll posting approval needs a submitted Payroll Entry with created, not yet posted salary slips."))
	if purpose == "Dispose" and (doctype != "Asset" or doc.docstatus != 1
	                             or doc.status in ("Scrapped", "Sold", "Cancelled", "Capitalized")):
		frappe.throw(_("Only an active submitted Asset can be sent for disposal approval."))
	assert_requester_can_execute(user, doc, purpose)
	prev = latest_request(doctype, name, purpose)
	if prev and prev.status == "Rejected":
		frappe.throw(
			_("{0} {1} was rejected ({2}) and is permanently blocked.").format(_(doctype), name, prev.name)
			+ (" " + _("Create a corrected document (Approval → Create corrected copy).") if purpose == "Submit" else ""),
			ApprovalRequiredError, title=_("Rejected"),
		)
	rule = find_rule(doc, purpose)
	if not rule:
		frappe.throw(_("No approval rule applies to {0} {1} ({2}).").format(_(doctype), name, purpose))
	h = fingerprint(doc, purpose)
	if prev and prev.status in OPEN and not prev.posted_on:
		if prev.doc_hash == h:
			frappe.throw(_("Approval {0} is already {1}.").format(prev.name, _(prev.status)))
		_invalidate(prev, _("Superseded by a new request after change"), user)
	req = _new_request(doc, rule, purpose, user, comment)
	if purpose == "Submit":
		_mirror_status(doctype, name, "Pending", req.name)
	return {"request": req.name, "rule": rule.name, "levels": req.total_levels, "closed_period": req.closed_period}


@frappe.whitelist(methods=["POST"])
def approve(request: str, comment: str | None = None):
	user = frappe.session.user
	req = frappe.get_doc(REQ, request)
	if req.status != "Pending":
		frappe.throw(_("Approval {0} is {1}, not Pending.").format(req.name, _(req.status)))
	doc = frappe.get_doc(req.reference_doctype, req.reference_name)
	assert_can_act(req, user, doc)
	expected_docstatus = 0 if req.purpose == "Submit" else 1
	if doc.docstatus != expected_docstatus or fingerprint(doc, req.purpose) != req.doc_hash:
		_invalidate(req, _("Document changed or posted outside the approval"), user)
		frappe.db.commit()  # keep the invalidation even though this call fails
		frappe.throw(_("{0} {1} changed since the request; it was invalidated.").format(_(doc.doctype), doc.name), ApprovalRequiredError)
	final = cint(req.current_level) >= cint(req.total_levels)
	_log("Final Approval" if final else "Approved", req, level=req.current_level, comment=comment)
	if final:
		req.status = "Approved"
		req.completed_on = now_datetime()
	else:
		req.current_level = cint(req.current_level) + 1
	_save_request(req)
	if req.purpose == "Submit":
		_mirror_status(doc.doctype, doc.name, req.status, req.name)
	posted = False
	rule = get_active_rule(req.rule)
	if final and rule and cint(rule.submit_on_final_approval):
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
	_log("Rejected", req, level=req.current_level, comment=reason)
	if req.purpose == "Submit":
		_mirror_status(req.reference_doctype, req.reference_name, "Rejected", req.name)
	return {"request": req.name, "status": req.status}


@frappe.whitelist(methods=["POST"])
def create_corrected_copy(doctype: str, name: str):
	"""D13: a rejected document stays blocked; the correction is a new draft that references it."""
	req = latest_request(doctype, name, "Submit")
	if not req or req.status != "Rejected":
		frappe.throw(_("Only a rejected document can be replaced by a corrected copy."))
	src = frappe.get_doc(doctype, name)
	src.check_permission("read")
	frappe.has_permission(doctype, "create", throw=True)
	new = frappe.copy_doc(src)
	if new.meta.has_field("twob_supersedes"):
		new.twob_supersedes = name
	new.insert()
	log_event("Corrected Copy", (doctype, name), comment=_("Replaced by {0}").format(new.name), request=req.name)
	log_event("Corrected Copy", (doctype, new.name), comment=_("Replaces rejected {0}").format(name))
	return {"name": new.name}


@frappe.whitelist()
def get_status(doctype: str, name: str):
	"""Current approval state and full history for one document (form panel / API)."""
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("read")
	user = frappe.session.user
	reqs = frappe.get_all(
		REQ,
		filters={"reference_doctype": doctype, "reference_name": name},
		fields=["name", "purpose", "status", "rule", "current_level", "total_levels", "requested_by", "requested_on",
		        "posted_on", "reason", "closed_period"],
		order_by="creation desc",
	)
	history = frappe.get_all(
		LOG,
		filters={"reference_doctype": doctype, "reference_name": name},
		fields=["name", "request", "action", "level", "user", "timestamp", "comment"],
		order_by="timestamp asc, name asc",
	)
	latest = reqs[0] if reqs else None
	can = bool(latest and latest.status == "Pending" and can_act(frappe.get_doc(REQ, latest.name), user))
	purposes = ["Submit"] if doc.docstatus == 0 else (["Cancel", "Dispose"] if doctype == "Asset" else ["Cancel"])
	if doctype == "Payroll Entry" and doc.docstatus == 1:
		purposes.append("Post Payroll")
	rules = {p: (r.name if (r := find_rule(doc, p)) else None) for p in purposes}
	return {"rules": rules, "latest": latest, "requests": reqs, "history": history, "can_decide": can,
	        "cancel_governed": doc.docstatus == 1 and is_governed(doc, "Cancel")}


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
				"reason": req.reason,
			}
		)
	return out
