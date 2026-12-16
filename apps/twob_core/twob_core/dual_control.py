"""Dual control (four-eyes) for 2B configuration: approval rules and security settings.

Edits are saved as a *draft*; the engine and guards keep using the last *active configuration*.
A second authorized person, who did not make any of the pending edits, activates the draft.
Administrator cannot activate. Every change and activation is written to the audit trail.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime

ACTIVATOR_ROLES = {"2B System Administrator", "2B Company Administrator", "2B Chief Financial Officer"}

RULE_FIELDS = ("rule_name", "enabled", "company", "document_type", "purpose", "priority", "currency_mode", "currency",
               "min_amount", "max_amount", "amount_field", "cost_center", "condition", "submit_on_final_approval",
               "closed_period_role")


def rule_config(doc) -> dict:
	cfg = {f: doc.get(f) for f in RULE_FIELDS}
	cfg["enabled"] = cint(cfg["enabled"])
	cfg["submit_on_final_approval"] = cint(cfg["submit_on_final_approval"])
	cfg["priority"] = cint(cfg["priority"])
	cfg["min_amount"], cfg["max_amount"] = flt(cfg["min_amount"]), flt(cfg["max_amount"])
	cfg["levels"] = [{"level": cint(r.level), "approver_role": r.approver_role, "approver_user": r.approver_user or None,
	                  "label": r.label or None} for r in sorted(doc.levels, key=lambda r: cint(r.level))]
	return cfg


def settings_config(doc) -> dict:
	return {
		"stock_operations": sorted([[r.role, r.stock_entry_type] for r in doc.stock_operations]),
		"chart_authority_roles": sorted(r.strip() for r in (doc.chart_authority_roles or "").splitlines() if r.strip()),
	}


CONFIG = {"TwoB Approval Rule": rule_config, "TwoB Security Settings": settings_config}


def config_function(doctype):
	"""Snapshot function of a dual-controlled document type, or None. Other 2B apps register theirs in
	hooks.py: twob_dual_control = {"<DocType>": "app.module.function"}."""
	if doctype in CONFIG:
		return CONFIG[doctype]
	path = (frappe.get_hooks("twob_dual_control") or {}).get(doctype)
	return frappe.get_attr(path[-1]) if path else None


def _dump(cfg):
	return json.dumps(cfg, sort_keys=True, indent=1, default=str)


def on_validate(doc):
	"""Called from the controllers' validate: protect the engine-owned fields and mark drafts."""
	before = doc.get_doc_before_save()
	if not doc.flags.twob_activate:
		for f in ("active_config", "activated_by", "activated_on", "activation_status", "pending_changed_by"):
			doc.set(f, before.get(f) if before else None)
	draft = _dump(config_function(doc.doctype)(doc))
	if doc.active_config and draft == _dump(json.loads(doc.active_config)):
		doc.activation_status = "Active"
		doc.pending_changed_by = None
		return
	doc.activation_status = "Pending activation"
	if not doc.flags.twob_activate:
		users = set((doc.pending_changed_by or "").split())
		users.add(frappe.session.user)
		doc.pending_changed_by = "\n".join(sorted(users))


def on_update(doc):
	if doc.activation_status == "Pending activation" and not doc.flags.twob_activate and not doc.flags.twob_logged:
		from twob_core.approvals.engine import log_event

		log_event("Config Changed", (doc.doctype, doc.name), comment=_("Draft saved; pending activation by a second person"))


def _activate(doc, user, comment):
	cfg = config_function(doc.doctype)(doc)
	doc.active_config = _dump(cfg)
	doc.activation_status = "Active"
	doc.activated_by = user
	doc.activated_on = now_datetime()
	doc.pending_changed_by = None
	doc.flags.twob_activate = True
	doc.flags.ignore_permissions = True
	doc.save()
	from twob_core.approvals.engine import clear_rule_cache, log_event

	clear_rule_cache()
	log_event("Config Activated", (doc.doctype, doc.name), user=user, comment=comment)


@frappe.whitelist(methods=["POST"])
def activate(doctype: str, name: str, comment: str | None = None):
	if not config_function(doctype):
		frappe.throw(_("Not a dual-controlled document type."))
	user = frappe.session.user
	if user in ("Administrator", "Guest"):
		frappe.throw(_("Administrator cannot activate configuration. A named second person is required."), frappe.PermissionError)
	if not ACTIVATOR_ROLES & set(frappe.get_roles(user)):
		frappe.throw(_("Activating configuration requires one of: {0}").format(", ".join(sorted(ACTIVATOR_ROLES))), frappe.PermissionError)
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("read")
	if doc.activation_status == "Active":
		frappe.throw(_("Nothing to activate."))
	editors = set((doc.pending_changed_by or "").split())
	if user in editors:
		frappe.throw(_("You changed this configuration; a different person must activate it (dual control)."), frappe.PermissionError,
		             title=_("Separation of duties"))
	_activate(doc, user, comment or _("Activated changes by {0}").format(", ".join(sorted(editors)) or "-"))
	return {"name": doc.name, "activation_status": doc.activation_status}


def bootstrap_activate(doctype, name, reason="initial configuration", ignore_links=False):
	"""Server-side only (bench execute / install): activate without a second person, logged as Bootstrap."""
	doc = frappe.get_doc(doctype, name)
	doc.flags.ignore_links = ignore_links
	_activate(doc, frappe.session.user, _("Bootstrap: {0}").format(reason))
	from twob_core.approvals.engine import log_event

	log_event("Bootstrap", (doctype, name), comment=reason)
