"""Apply the 2B permission policy (permission_policy/policy.json) to a site.

Idempotent; runs on install and after every migrate. 2B roles receive exactly the rights in the
policy file and nothing else: all existing Custom DocPerm rows for 2B roles are replaced.
ERPNext's standard role permissions are left as shipped (not modified), but 2B users cannot hold
those roles (twob_core.guards.enforce_role_separation).
"""

import json
import os
from contextlib import contextmanager

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.permissions import setup_custom_perms

POLICY_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "permission_policy", "policy.json")
LETTERS = {"c": "create", "r": "read", "w": "write", "s": "submit", "x": "cancel", "d": "delete", "e": "export"}


def load_policy() -> dict:
	with open(POLICY_PATH) as f:
		return json.load(f)


def ensure_roles(policy=None):
	policy = policy or load_policy()
	for role, desc in policy["roles"].items():
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1, "description": desc}).insert(ignore_permissions=True)


def role_rights(policy) -> dict[str, dict[str, str]]:
	"""doctype -> role -> letters, including support_read."""
	out = {dt: dict(v) for dt, v in policy["matrix"].items()}
	for dt in policy["support_read"]:
		row = out.setdefault(dt, {})
		for role in policy["roles"]:
			row.setdefault(role, "r")
	return out


@contextmanager
def reviewed_code():
	"""Lets code of this app change what policy_guard.py refuses."""
	before = frappe.flags.twob_policy_apply
	frappe.flags.twob_policy_apply = True
	try:
		yield
	finally:
		frappe.flags.twob_policy_apply = before


def apply_permission_policy():
	with reviewed_code():
		return _apply_permission_policy()


def _apply_permission_policy():
	policy = load_policy()
	ensure_roles(policy)
	roles = list(policy["roles"])
	rights = role_rights(policy)
	before = stored_rights(roles)
	skipped = []
	for dt, per_role in rights.items():
		if not frappe.db.exists("DocType", dt):
			skipped.append(dt)
			continue
		meta = frappe.get_meta(dt)
		setup_custom_perms(dt)
		frappe.db.delete("Custom DocPerm", {"parent": dt, "role": ["in", roles]})
		for role, letters in per_role.items():
			row = {"doctype": "Custom DocPerm", "parent": dt, "parenttype": "DocType", "parentfield": "permissions",
			       "role": role, "permlevel": 0}
			row.update(dict.fromkeys(expected_rights(letters, meta.is_submittable), 1))
			frappe.get_doc(row).db_insert()
		frappe.clear_cache(doctype=dt)
	# remove 2B-role rights from any doctype not in the policy (least privilege)
	frappe.db.delete("Custom DocPerm", {"parent": ["not in", list(rights)], "role": ["in", roles]})
	frappe.db.delete("DocPerm", {"parent": ["not in", list(rights)], "role": ["in", roles]})
	frappe.clear_cache()
	log_changes(policy["version"], before, stored_rights(roles))
	return skipped


def expected_rights(letters: str, submittable) -> set:
	rights = {LETTERS[ch] for ch in letters}
	if not submittable:
		rights -= {"submit", "cancel"}
	return rights | ({"report", "print"} if "read" in rights else set())


def stored_rights(roles) -> dict:
	"""(document type, role) -> rights of the 2B roles on this site"""
	from twob_core.policy_guard import RIGHTS

	out = {}
	for r in frappe.get_all("Custom DocPerm", {"role": ["in", roles]}, ["parent", "role", *RIGHTS], limit=0):
		out.setdefault((r.parent, r.role), set()).update(p for p in RIGHTS if r[p])
	return out


def log_changes(version, before, after):
	"""Every right given or taken away by a new version of the policy is named in the audit trail."""
	from twob_core.approvals.engine import log_event

	where = ("User", "Administrator")
	if not before:
		log_event("Policy Applied", where, comment=f"permission policy {version}: {len(after)} rights of 2B roles set on a new site; company: all companies")
		return
	for (dt, role) in sorted(k for k in set(before) | set(after) if before.get(k, set()) != after.get(k, set())):
		old, new = before.get((dt, role), set()), after.get((dt, role), set())
		log_event("Policy Applied", where, comment=f"permission policy {version}: role {role}, document type {dt}, given: "
		          f"{' '.join(sorted(new - old)) or '-'}, removed: {' '.join(sorted(old - new)) or '-'}; company: all companies")


def ensure_approval_fields(doctype: str):
	"""Read-only status fields on a governed document (display only, the engine keeps them in sync)."""
	meta = frappe.get_meta(doctype)
	if meta.has_field("twob_supersedes"):
		return
	last = meta.fields[-1].fieldname if meta.fields else None
	with reviewed_code():  # also called when a rule for a new document type is saved
		_create_approval_fields(doctype, last)


def _create_approval_fields(doctype, last):
	create_custom_fields(
		{
			doctype: [
				{"fieldname": "twob_approval_section", "fieldtype": "Section Break", "label": "2B Approval",
				 "insert_after": last, "collapsible": 1},
				{"fieldname": "twob_approval_status", "fieldtype": "Select", "label": "Approval Status",
				 "options": "\nPending\nApproved\nRejected\nInvalidated", "read_only": 1, "allow_on_submit": 1,
				 "no_copy": 1, "in_standard_filter": 1, "insert_after": "twob_approval_section"},
				{"fieldname": "twob_approval_request", "fieldtype": "Link", "options": "TwoB Approval Request",
				 "label": "Approval Request", "read_only": 1, "allow_on_submit": 1, "no_copy": 1,
				 "insert_after": "twob_approval_status"},
				{"fieldname": "twob_supersedes", "fieldtype": "Link", "options": doctype,
				 "label": "Replaces rejected document", "read_only": 1, "no_copy": 1,
				 "insert_after": "twob_approval_request"},
			]
		},
		ignore_validate=True,
	)


def ensure_account_controls():
	create_custom_fields(
		{
			"Account": [
				{"fieldname": "twob_critical", "fieldtype": "Check", "label": "Critical account (2B)",
				 "description": "Changes need Chief Accountant / Administrator authorization.",
				 "insert_after": "freeze_account"},
			]
		},
		ignore_validate=True,
	)
	# every change to the chart of accounts is versioned (audit log)
	from frappe.custom.doctype.property_setter.property_setter import make_property_setter

	make_property_setter("Account", None, "track_changes", 1, "Check", for_doctype=True, validate_fields_for_doctype=False)


DEFAULT_STOCK_OPERATIONS = {
	"2B Warehouse Staff": ["Material Transfer", "Material Receipt", "Material Transfer for Manufacture"],
	"2B Warehouse Manager": ["Material Transfer", "Material Receipt", "Material Issue", "Material Transfer for Manufacture",
	                         "Manufacture", "Repack", "Material Consumption for Manufacture"],
}


def ensure_security_settings():
	s = frappe.get_single("TwoB Security Settings")
	# G49: complete from the first minute. The operation types themselves are created later, by the Setup Wizard.
	s.flags.ignore_links = True
	changed = False
	if not s.stock_operations:
		for role, types in DEFAULT_STOCK_OPERATIONS.items():
			for t in types:
				s.append("stock_operations", {"role": role, "stock_entry_type": t})
				changed = True
	if not s.chart_authority_roles:
		s.chart_authority_roles = "2B Chief Accountant\n2B Chief Financial Officer"
		changed = True
	if changed:
		s.flags.ignore_permissions = True
		s.save()
	if not frappe.db.get_single_value("TwoB Security Settings", "active_config"):
		from twob_core.dual_control import bootstrap_activate

		bootstrap_activate("TwoB Security Settings", "TwoB Security Settings", "initial security settings at install", ignore_links=True)
	# ERPNext role-name settings point at 2B roles instead of standard roles
	acc = frappe.get_single("Accounts Settings")
	for field, role in (("credit_controller", "2B Chief Financial Officer"),):
		if acc.meta.has_field(field) and acc.get(field) != role:
			frappe.db.set_single_value("Accounts Settings", field, role)
	# D14: cancellations post reversing entries dated on the cancellation date; history is never removed
	if acc.meta.has_field("enable_immutable_ledger"):
		frappe.db.set_single_value("Accounts Settings", "enable_immutable_ledger", 1)
	# entries in frozen periods: Chief Accountant (ERPNext v16 keeps this per company)
	if frappe.get_meta("Company").has_field("role_allowed_for_frozen_entries"):
		for c in frappe.get_all("Company", filters={"role_allowed_for_frozen_entries": ["is", "not set"]}, pluck="name"):
			frappe.db.set_value("Company", c, "role_allowed_for_frozen_entries", "2B Chief Accountant")


def ensure_governed_fields():
	from twob_core.approvals.engine import CANCEL_GOVERNED

	for dt in set(frappe.get_all("TwoB Approval Rule", pluck="document_type", distinct=True)) | CANCEL_GOVERNED:
		if frappe.db.exists("DocType", dt):
			ensure_approval_fields(dt)


def before_install():
	refuse_foreign_accounts()
	ensure_roles()


def refuse_foreign_accounts():
	"""G47: whoever holds ERPNext's own roles stands outside the 2B policy and posts alone. The installation
	names these accounts and stops; it changes nobody's rights."""
	from twob_core.access import accounts_outside_policy

	found = accounts_outside_policy()
	if found:
		frappe.throw("2B is not installed. These enabled accounts hold roles outside the 2B policy:\n" +
		             "\n".join(f"- {user}: {len(roles)} roles ({', '.join(roles[:5])}{', ...' if len(roles) > 5 else ''})" for user, roles in found.items()) +
		             "\nDisable each account or take these roles away, then install again (docs/deployment/installation-runbook.md).",
		             frappe.PermissionError)


def after_install():
	after_migrate()


def after_migrate():
	ensure_roles()
	ensure_account_controls()
	ensure_security_settings()
	ensure_governed_fields()
	skipped = apply_permission_policy()
	if skipped:
		print("twob_core policy: doctypes not installed, skipped:", ", ".join(skipped))
	frappe.db.commit()
	from twob_core.audit import protect
	from twob_core.policy_drift import check

	protect()  # G55

	check()
