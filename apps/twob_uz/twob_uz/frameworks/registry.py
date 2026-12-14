"""Validation of the framework registry. Every check runs on save and again on activation.

An activated record is history: afterwards only its end date, the enabled flag and notes may change
(through dual control). Anything else is a new record, so a past period keeps its rules.
"""

import json
import re

import frappe
from frappe import _
from frappe.utils import cint, getdate

from twob_core import dual_control
from twob_uz.frameworks import ASSIGNMENT, FRAMEWORK, RULE_VERSION

VERIFIED = "Official text verified"
SUBJECT = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")

# may change after activation; everything else in the configuration is locked
MUTABLE = {
	FRAMEWORK: {"title", "enabled"},
	RULE_VERSION: {"title", "enabled", "valid_to"},
	ASSIGNMENT: {"enabled", "valid_to"},
}


def _date(v):
	return str(getdate(v)) if v else None


def subject_list(value) -> list[str]:
	return sorted({line.strip() for line in (value or "").splitlines() if line.strip()})


# --------------------------------------------------------------------------- dual-control snapshots (hook twob_dual_control)


def framework_config(doc) -> dict:
	return {"framework_code": doc.framework_code, "title": doc.title, "enabled": cint(doc.enabled),
	        "continues_from": doc.continues_from or None, "requires_finance_book": cint(doc.requires_finance_book)}


def rule_version_config(doc) -> dict:
	return {"title": doc.title, "framework": doc.framework, "standard_code": doc.standard_code,
	        "subjects": subject_list(doc.subjects), "enabled": cint(doc.enabled),
	        "valid_from": _date(doc.valid_from), "valid_to": _date(doc.valid_to), "legal_act": doc.legal_act,
	        "registration_no": doc.registration_no or None, "registration_date": _date(doc.registration_date),
	        "source_url": doc.source_url, "source_status": doc.source_status, "rules": json.loads(doc.rules or "{}")}


def assignment_config(doc) -> dict:
	return {"company": doc.company, "framework": doc.framework, "basis": doc.basis, "finance_book": doc.finance_book or None,
	        "enabled": cint(doc.enabled), "valid_from": _date(doc.valid_from), "valid_to": _date(doc.valid_to)}


CONFIG = {FRAMEWORK: framework_config, RULE_VERSION: rule_version_config, ASSIGNMENT: assignment_config}


# --------------------------------------------------------------------------- shared checks


def active_rows(doctype, filters=None, lock=False) -> list[dict]:
	"""Activated and enabled configurations. `lock` reads the latest committed rows and keeps them locked."""
	filters = dict(filters or {})
	where = " and ".join(f"`{k}`=%({k})s" for k in filters) or "1=1"
	rows = frappe.db.sql(
		f"select name, active_config from `tab{doctype}` where {where} and ifnull(active_config, '') != '' order by name"
		+ (" for update" if lock else ""), filters, as_dict=True)
	out = [{"name": r.name, **json.loads(r.active_config)} for r in rows]
	return [r for r in out if cint(r["enabled"])]


def overlaps(a, b) -> bool:
	"""Both ends inclusive; an empty end date means no end."""
	return (not a["valid_to"] or a["valid_to"] >= b["valid_from"]) and (not b["valid_to"] or b["valid_to"] >= a["valid_from"])


def _check_period(doc):
	if doc.valid_to and getdate(doc.valid_to) < getdate(doc.valid_from):
		frappe.throw(_("Valid To cannot be before Valid From."))


def check_locked_fields(doc, cfg, mutable=None):
	"""`mutable`: fields that may change after activation; the registry's own documents use MUTABLE."""
	mutable = mutable or MUTABLE[doc.doctype]
	before = doc.get_doc_before_save()
	if not before or not before.active_config:
		return
	old = json.loads(before.active_config)
	changed = sorted(k for k in cfg if k not in mutable and cfg[k] != old.get(k))
	if changed:
		labels = ", ".join(_(doc.meta.get_label(k)) for k in changed)
		frappe.throw(_("{0} has been in force; these fields can no longer change: {1}. Set an end date or disable it and create a new record.").format(
			doc.name, labels), frappe.PermissionError, title=_("Version is locked"))


def _siblings(doc, parent_doctype, parent_field):
	"""Other active records of the same parent. On activation the parent row is locked first, so two
	activations for the same company / framework cannot both pass the overlap check."""
	activating = bool(doc.flags.twob_activate)
	parent = doc.get(parent_field)
	if activating:
		frappe.db.sql(f"select name from `tab{parent_doctype}` where name=%s for update", parent)
	return [r for r in active_rows(doc.doctype, {parent_field: parent}, lock=activating) if r["name"] != doc.name]


def _require_active_framework(doc):
	"""Drafts may be prepared against a pending framework; nothing is activated on one."""
	if doc.flags.twob_activate and not active_rows(FRAMEWORK, {"name": doc.framework}):
		frappe.throw(_("Accounting framework {0} is not active.").format(doc.framework))


def _period_text(r):
	return f"{r['valid_from']} – {r['valid_to'] or '…'}"


# --------------------------------------------------------------------------- framework


def validate_framework(doc):
	seen, cur = {doc.framework_code}, doc.continues_from
	while cur:
		if cur in seen:
			frappe.throw(_("Frameworks cannot continue from each other in a circle: {0}.").format(cur))
		seen.add(cur)
		cur = frappe.db.get_value(FRAMEWORK, cur, "continues_from")
	dual_control.on_validate(doc)
	check_locked_fields(doc, framework_config(doc))
	if not cint(doc.enabled):
		users = [r["name"] for dt in (ASSIGNMENT, RULE_VERSION) for r in active_rows(dt, {"framework": doc.name})]
		users += [r["name"] for r in active_rows(FRAMEWORK, {"continues_from": doc.name})]
		if users:
			frappe.throw(_("Framework {0} is in use and cannot be disabled: {1}").format(doc.name, ", ".join(users[:10])))


# --------------------------------------------------------------------------- rule-set version


def _normalise_rules(doc):
	try:
		rules = json.loads(doc.rules or "{}")
	except ValueError as e:
		frappe.throw(_("Rule parameters are not valid JSON: {0}").format(e))
	if not isinstance(rules, dict):
		frappe.throw(_("Rule parameters must be a JSON object."))
	doc.rules = json.dumps(rules, indent=1, sort_keys=True, ensure_ascii=False)


def validate_rule_version(doc):
	_check_period(doc)
	doc.standard_code = " ".join((doc.standard_code or "").split())
	subjects = subject_list(doc.subjects)
	bad = [s for s in subjects if not SUBJECT.match(s)]
	if bad or not subjects:
		frappe.throw(_("Subjects must be lower-case codes such as financial-statements, one per line. Not valid: {0}").format(", ".join(bad) or "-"))
	doc.subjects = "\n".join(subjects)
	if not (doc.source_url or "").startswith("https://"):
		frappe.throw(_("The official text must be an https:// address."))
	_normalise_rules(doc)
	dual_control.on_validate(doc)
	cfg = rule_version_config(doc)
	check_locked_fields(doc, cfg)
	_require_active_framework(doc)
	if doc.flags.twob_activate and doc.source_status != VERIFIED:
		frappe.throw(_("The legal source must be verified against the official text before activation."))
	if not cfg["enabled"]:
		return
	for r in _siblings(doc, FRAMEWORK, "framework"):
		common = sorted(set(cfg["subjects"]) & set(r["subjects"]))
		if (common or r["standard_code"].casefold() == cfg["standard_code"].casefold()) and overlaps(cfg, r):
			frappe.throw(_("Overlaps {0} ({1}, {2}) for: {3}").format(r["name"], r["standard_code"], _period_text(r),
			                                                        ", ".join(common) or r["standard_code"]), title=_("Overlapping periods"))


# --------------------------------------------------------------------------- company assignment


def validate_assignment(doc):
	_check_period(doc)
	_check_finance_book(doc)
	dual_control.on_validate(doc)
	cfg = assignment_config(doc)
	check_locked_fields(doc, cfg)
	_require_active_framework(doc)
	if not cfg["enabled"]:
		return
	for r in _siblings(doc, "Company", "company"):
		if cfg["finance_book"] and cfg["finance_book"] == r["finance_book"] and cfg["framework"] != r["framework"]:
			# at any time: one book must never mix the entries of two frameworks
			frappe.throw(_("Finance Book {0} already belongs to framework {1} ({2}).").format(cfg["finance_book"], r["framework"], r["name"]))
		if not overlaps(cfg, r):
			continue
		if cfg["basis"] == r["basis"] == "Primary":
			frappe.throw(_("Overlaps {0} ({1}, {2}): a company has exactly one primary framework on any date.").format(
				r["name"], r["framework"], _period_text(r)), title=_("Overlapping periods"))
		if cfg["framework"] == r["framework"]:
			frappe.throw(_("Overlaps {0}: framework {1} is already assigned to this company for {2}.").format(
				r["name"], r["framework"], _period_text(r)), title=_("Overlapping periods"))


def _check_finance_book(doc):
	needs = doc.basis == "Parallel" or cint(frappe.db.get_value(FRAMEWORK, doc.framework, "requires_finance_book"))
	if needs and not doc.finance_book:
		frappe.throw(_("A Finance Book is required for this assignment."))
	if not needs and doc.finance_book:
		frappe.throw(_("The statutory primary framework uses the entries without a Finance Book; leave it empty."))
	if cint(doc.enabled) and doc.basis == "Parallel" and doc.finance_book == frappe.db.get_value("Company", doc.company, "default_finance_book"):
		frappe.throw(_("Finance Book {0} is the company's default book; a parallel framework needs a separate one.").format(doc.finance_book))


def guard_company_default_book(doc, method=None):
	"""Company.validate: ERPNext includes the default book in statutory reports, so it cannot be a parallel one."""
	if not doc.get("default_finance_book") or doc.is_new():
		return
	for r in active_rows(ASSIGNMENT, {"company": doc.name}):
		if r["basis"] == "Parallel" and r["finance_book"] == doc.default_finance_book:
			frappe.throw(_("Finance Book {0} holds the parallel framework {1} ({2}) and cannot be the default book.").format(
				r["finance_book"], r["framework"], r["name"]), frappe.PermissionError)


# --------------------------------------------------------------------------- shared controller events


def on_update(doc):
	dual_control.on_update(doc)


def protect_delete(doc):
	if doc.active_config:
		frappe.throw(_("{0} has been in force; disable it (with dual control) instead of deleting.").format(doc.name), frappe.PermissionError)
