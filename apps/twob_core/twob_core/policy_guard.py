"""G44: rights and everything that can widen them change only through reviewed code.

2B keeps the rights of its roles in permission_policy/policy.json. That is worth nothing if one person
can give a right to All, Desk User or Guest at runtime, switch company isolation off with a property
setter, or read the data through a script, a webhook or a share. Therefore these objects are refused at
runtime for every role and for everybody, Administrator included. They change by install and migrate,
that is, by code that was reviewed.

- REFUSED: never created, changed, renamed or deleted at runtime.
- Property Setter: only ERPNext's own settings pages, and only for properties that change the look.
- Custom Field: ordinary fields stay possible; attributes that lift a limit or run code do not.
- Report: Report Builder and Custom Report without roles (they follow the rights of the reader).
- DocShare: only the share of a person with the own user record; taking a share away is allowed.

Nothing that exists is removed here. Differences from the policy are reported by policy_drift.py.
The check runs in before_validate, which Frappe calls even when validation is skipped. It looks at
frappe.flags, which a client cannot set.
"""

import re
import sys

import frappe
from frappe import _
from frappe.utils import cint, cstr

from twob_core.audit import context, log_when_settled

ACTION_REFUSED = "Policy Change Refused"
ACTION_CHANGED = "Policy Changed"
ALL = "all companies"
RIGHTS = ("read", "write", "create", "delete", "submit", "cancel", "amend", "report", "export", "import", "share", "print", "email",
          "select", "mask")

REFUSED = (
	# rights and roles
	"Custom DocPerm", "DocPerm", "Role", "Role Profile", "User Type", "Permission Type", "Custom Role", "Page",
	# structure: a document type or a field carries its rights with it
	"DocType", "DocField", "DocType Action", "Package Import",
	# code that runs with somebody else's rights, or sends data out
	"Client Script", "Server Script", "Webhook", "Notification", "Auto Email Report", "Automation Flow", "Flow Trigger",
	"Custom HTML Block",
	# pages and links that work without rights on the document
	"Web Form", "Web Page", "Web Template", "Website Script", "Website Theme", "Document Share Key",
	# a client of this kind acts for a user without a password (external login stays off, decision of the Product Owner)
	"OAuth Client",
)

# switch off isolation, field levels, the protection of posted documents or the change history
DANGEROUS = ("ignore_user_permissions", "permlevel", "ignore_xss_filter", "allow_on_submit", "track_changes", "fetch_from", "is_virtual",
             "is_submittable", "fieldtype")
CUSTOM_FIELD_LIMITS = ("ignore_user_permissions", "permlevel", "ignore_xss_filter", "is_virtual", "fetch_from")
EXPRESSIONS = ("depends_on", "mandatory_depends_on", "read_only_depends_on", "collapsible_depends_on")
# an expression is JavaScript in the browser of the reader: only a comparison of one field is accepted
PLAIN_EXPRESSION = re.compile(r"^(eval:)?!?((doc|parent)\.)?\w+(\s*===?\s*('[^'()]*'|\"[^\"()]*\"|\d+)|\s*!==?\s*('[^'()]*'|\"[^\"()]*\"|\d+))?$")

# System Settings behind accounts, sessions and isolation
LOCKED_SETTINGS = ("setup_complete", "reset_password_template", "welcome_email_template", "login_with_email_link",
                   "allow_login_using_mobile_number", "allow_login_using_user_name", "apply_strict_user_permissions",
                   "disable_document_sharing")
# shown on every page, the login page included
LOCKED_WEBSITE = ("head_html", "banner_html", "navbar_template", "footer_template", "website_theme")


def installing() -> bool:
	"""Reviewed code at work: install, migrate, patch, the first run of the Setup Wizard, the 2B policy."""
	fl = frappe.flags
	return bool(fl.in_install or fl.in_patch or fl.in_migrate or fl.in_setup_wizard or fl.twob_policy_apply)


def refuse(what: str, reason: str | None = None, company: str = ALL):
	log_when_settled(ACTION_REFUSED, ("User", frappe.session.user), comment=f"{what}; company: {company} ({context()})"[:1000])
	frappe.throw(reason or _("This is part of the permission policy of 2B. It changes only through reviewed code that is applied on "
	                         "migrate, not on the site. The attempt was recorded."), frappe.PermissionError, title=_("Permission policy"))


def _operation(doc, method) -> str:
	if method in ("on_trash", "before_rename"):
		return {"on_trash": "delete", "before_rename": "rename"}[method]
	return "create" if doc.is_new() else "change"


def _name(doc) -> str:
	return cstr(doc.name or doc.get("__newname") or doc.get("title") or "")


def describe(doc, method=None) -> str:
	"""Who may see this later must understand it: operation, object, role, document type, rights."""
	text = f"{_operation(doc, method)} {doc.doctype} {_name(doc)}".strip()
	if doc.doctype in ("Custom DocPerm", "DocPerm"):
		stored = None if doc.is_new() else frappe.db.get_value(doc.doctype, doc.name, ["role", "parent", "permlevel", *RIGHTS], as_dict=True)
		old = {r for r in RIGHTS if stored and stored[r]}
		new = set() if method == "on_trash" else {r for r in RIGHTS if cint(doc.get(r))}
		role = doc.role if not stored or stored.role == doc.role else f"{stored.role} -> {doc.role}"
		return (f"{text}: role {role}, document type {doc.parent}, level {cint(doc.permlevel)}, "
		        f"given: {' '.join(sorted(new - old)) or '-'}, removed: {' '.join(sorted(old - new)) or '-'}")
	parts = []
	for label, field in (("document type", "dt"), ("document type", "doc_type"), ("document type", "ref_doctype"), ("document type", "document_type"),
	                     ("document type", "webhook_doctype"), ("document type", "reference_doctype"), ("report", "report"), ("page", "page"),
	                     ("field", "fieldname"), ("field", "field_name"), ("property", "property"), ("value", "value"), ("role", "role")):
		if isinstance(doc.get(field), str | int) and doc.get(field):
			parts.append(f"{label} {doc.get(field)}")
	for field in ("roles", "permissions"):
		if roles := sorted({r.get("role") or "" for r in doc.get(field) or []}):
			parts.append(f"roles {', '.join(roles)}")
	return f"{text}: {', '.join(parts)}" if parts else text


# --------------------------------------------------------------------------- document hooks

def guard(doc, method=None, *args, **kwargs):
	"""before_validate, on_trash and before_rename of every doctype in REFUSED."""
	if not installing():
		refuse(describe(doc, method))


def guard_role_rows(doc, method=None):
	"""Has Role written on its own for a report, page, ... (the rows of a user: access.guard_role_row)."""
	if not installing() and doc.parenttype != "User":
		refuse(f"{describe(doc, method)}, of {doc.parenttype} {doc.parent}")


def _called_by_settings_page() -> bool:
	"""The settings pages of Frappe and ERPNext ("show tax id", default print format) write property setters
	with these functions. No client can call them: they are not whitelisted, Customize Form is refused."""
	frame = sys._getframe(2)
	while frame:
		if (frame.f_globals.get("__name__"), frame.f_code.co_name) in (
			("frappe", "make_property_setter"), ("frappe.custom.doctype.property_setter.property_setter", "make_property_setter"),
			("frappe.custom.doctype.property_setter.property_setter", "_delete_property_setters")):
			return True
		frame = frame.f_back
	return False


def guard_property_setter(doc, method=None, *args, **kwargs):
	if installing():
		return
	stored = {} if doc.is_new() else frappe.db.get_value("Property Setter", doc.name, ["property", "doc_type", "field_name"], as_dict=True) or {}
	properties = {cstr(doc.property), cstr(stored.get("property"))}
	risky = bool(properties & set(DANGEROUS)) or ("options" in properties and doc.field_name != "naming_series")
	ours = any(cstr(x).startswith(("twob_", "TwoB ")) for x in (doc.doc_type, doc.field_name, stored.get("doc_type"), stored.get("field_name")))
	if risky or ours or not _called_by_settings_page():
		refuse(describe(doc, method))


def guard_custom_field(doc, method=None, *args, **kwargs):
	if installing():
		return
	stored = frappe._dict() if doc.is_new() else frappe.db.get_value("Custom Field", doc.name, "*", as_dict=True) or frappe._dict()
	if any(cstr(x).startswith(("twob_", "TwoB ")) for x in (doc.dt, doc.fieldname, stored.dt, stored.fieldname)):
		refuse(describe(doc, method))
	was_limited = any(cstr(stored.get(f)) not in ("", "0") for f in CUSTOM_FIELD_LIMITS)
	if method in ("on_trash", "before_rename"):
		if was_limited:
			refuse(describe(doc, method))
		return
	changed = [f for f in CUSTOM_FIELD_LIMITS if (cstr(doc.get(f)) or "0") != (cstr(stored.get(f)) or "0")]
	changed += [f for f in EXPRESSIONS if cstr(doc.get(f)) != cstr(stored.get(f)) and doc.get(f) and not PLAIN_EXPRESSION.match(cstr(doc.get(f)).strip())]
	if doc.fieldtype in ("HTML", "Button") and (doc.fieldtype != stored.fieldtype or cstr(doc.options) != cstr(stored.options)):
		changed.append(f"fieldtype {doc.fieldtype}")
	if changed:
		refuse(f"{describe(doc, method)}, changes {', '.join(changed)}")


def guard_report(doc, method=None, *args, **kwargs):
	if installing():
		return
	stored = frappe._dict() if doc.is_new() else frappe.db.get_value("Report", doc.name, ["report_type", "is_standard"], as_dict=True) or frappe._dict()
	had_roles = not doc.is_new() and frappe.db.exists("Has Role", {"parenttype": "Report", "parent": doc.name})
	plain = ("Report Builder", "Custom Report")
	if (doc.report_type not in plain or stored.get("report_type", doc.report_type) not in plain or "Yes" in (doc.is_standard, stored.is_standard)
	    or doc.get("roles") or had_roles):
		refuse(describe(doc, method))


def company_of(doctype: str, name: str) -> str:
	if not doctype or not name or not frappe.db.exists("DocType", doctype):
		return ALL
	if doctype == "Company":
		return cstr(name)
	meta = frappe.get_meta(doctype)
	if meta.issingle or meta.get("is_virtual") or not meta.has_field("company"):
		return ALL
	return frappe.db.get_value(doctype, name, "company") or ALL


def _share_text(doc, method) -> str:
	given = [r for r in ("read", "write", "submit", "share") if cint(doc.get(r))]
	return (f"{_operation(doc, method)} DocShare: {doc.share_doctype} {doc.share_name} with {'everyone' if cint(doc.everyone) else doc.user}, "
	        f"rights: {' '.join(given) or '-'}")


def guard_share(doc, method=None, *args, **kwargs):
	"""A share opens a document past the role and past the company of the reader."""
	if installing():
		return
	own_record = doc.share_doctype == "User" and doc.share_name == doc.user and not cint(doc.everyone)
	if own_record:
		return  # Frappe shares the own user record with every new user
	company = company_of(doc.share_doctype, doc.share_name)
	if method == "on_trash":
		log_when_settled(ACTION_CHANGED, ("User", doc.user or frappe.session.user), on_rollback=False,
		                 comment=f"{_share_text(doc, method)}; company: {company} ({context()})")
		return
	refuse(_share_text(doc, method), _("Documents are not shared with single persons: a share passes by the rights of the role and the limit "
	                                   "of the company. Give the person a role with an access change. The attempt was recorded."), company)


def _changed(doc, fields) -> list:
	out = []
	for f in fields:
		if doc.meta.has_field(f):
			old, new = cstr(frappe.db.get_single_value(doc.doctype, f, cache=False)), cstr(doc.get(f))
			if (old or "0") != (new or "0"):
				out.append(f"{f}: {old[:60] or '-'} -> {new[:60] or '-'}")
	return out


def guard_system_settings(doc, method=None):
	if not installing() and (changed := _changed(doc, LOCKED_SETTINGS)):
		refuse(f"change System Settings: {'; '.join(changed)}")


def guard_website_settings(doc, method=None):
	if not installing() and (changed := _changed(doc, LOCKED_WEBSITE)):
		refuse(f"change Website Settings: {'; '.join(changed)}")


def guard_setup_state(doc, method=None, *args, **kwargs):
	"""Installed Applications and its rows: a finished setup is not opened again (G50). Frappe's own
	refresh (update_versions) keeps the flags, so it passes."""
	if installing() or not frappe.is_setup_complete():
		return
	if doc.doctype == "Installed Application":
		opened = method == "on_trash" or not cint(doc.is_setup_complete) and doc.app_name in ("frappe", "erpnext")
	else:
		done = {r.app_name for r in doc.installed_applications if cint(r.is_setup_complete)}
		opened = method == "on_trash" or not {"frappe", "erpnext"} <= done
	if opened:
		refuse(f"reopen the finished setup ({doc.doctype})", _("The setup of this site is finished and is not opened again."))


def guard_default(doc, method=None, *args, **kwargs):
	"""`installed_apps` names the apps whose hooks run: without twob_core there no rule of 2B exists (G50)."""
	if installing():
		return
	stored = None if doc.is_new() else frappe.db.get_value("DefaultValue", doc.name, "defkey")
	if "installed_apps" in (doc.defkey, stored):
		refuse(f"{_operation(doc, method)} the list installed_apps: {cstr(doc.defvalue)[:200]}")


def guard_scheduled_job(doc, method=None, *args, **kwargs):
	"""The daily checks of 2B (audit trail, drift) are not stopped or removed."""
	if installing():
		return
	stored = None if doc.is_new() else frappe.db.get_value("Scheduled Job Type", doc.name, "method")
	if any(cstr(m).startswith("twob_") for m in (doc.method, stored)):
		refuse(f"{_operation(doc, method)} Scheduled Job Type {doc.method}")


# --------------------------------------------------------------------------- functions that do not go through one document

class CustomizeFormControl:
	"""Mixed into Frappe's Customize Form, whose buttons write property setters with raw SQL."""

	def _refuse(self, what):
		refuse(f"Customize Form: {what} of document type {self.doc_type}")

	@frappe.whitelist()
	def save_customization(self):
		self._refuse("save customization")

	@frappe.whitelist()
	def reset_to_defaults(self):
		self._refuse("reset to defaults")

	@frappe.whitelist()
	def reset_layout(self):
		self._refuse("reset layout")

	@frappe.whitelist()
	def trim_table(self):
		self._refuse("trim table")


# Role Permission Manager. Without these the document hooks refuse as well, but Frappe first copies the
# standard rights, so the audit trail would name the first copied role instead of the one asked for.

def _permission_manager(what, doctype, role=None, permlevel=0, rights="-"):
	frappe.only_for("System Manager")
	refuse(f"Role Permission Manager: {what}: role {role or 'every role'}, document type {doctype}, level {cint(permlevel)}, {rights}")


@frappe.whitelist()
def permission_manager_add(parent: str, role: str, permlevel: int):
	_permission_manager("add", parent, role, permlevel, "given: read")


@frappe.whitelist()
def permission_manager_update(doctype: str, role: str, permlevel: int, ptype: str, value: str | int | None = None, if_owner: str | int = 0):
	_permission_manager("change", doctype, role, permlevel, f"{'given' if cint(value) else 'removed'}: {ptype}")


@frappe.whitelist()
def permission_manager_remove(doctype: str, role: str, permlevel: int, if_owner: str | int = 0):
	_permission_manager("remove", doctype, role, permlevel, "removed: all rights of the role")


@frappe.whitelist()
def permission_manager_reset(doctype: str):
	_permission_manager("reset to standard", doctype)
