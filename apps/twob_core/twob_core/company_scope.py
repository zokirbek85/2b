"""Who sees the audit trail, the change history and access administration (G40, G42, G43).

A user with Company User Permissions is *limited* to those companies; a user without any sees all
companies (this is how Frappe treats User Permissions, and 2B relies on it).

Frappe applies User Permissions through link fields. Audit rows point to their document with a
doctype + name pair, so Frappe alone does not limit them. The hooks below add the missing rule: a
user sees an audit row only if they may read the document it is about. This holds with and without a
company limit (G43); only Administrator sees every row. One exception, TECHNICAL_HISTORY: System
Administrators see the changes of four technical types. Nothing is written: old (hash-chained) log
rows stay as they are. Approvers find their work in get_my_pending_approvals, which has its own check.

- permission_query_conditions -> every list, count, export, report view and get_value
- has_permission              -> opening one row by name
Both use the same condition, so they cannot disagree. Unknown or deleted documents are hidden (fail
closed).
"""

import json

import frappe
from frappe.permissions import get_allowed_docs_for_doctype, get_role_permissions, get_user_permissions
from frappe.permissions import has_permission as has_frappe_permission
from frappe.query_builder.functions import Coalesce
from frappe.query_builder.utils import EscapedValueWrapper
from frappe.utils import cint
from pypika.terms import Criterion

LOG = "TwoB Approval Log"
REQUEST = "TwoB Approval Request"
ACCESS = "TwoB Access Change"
# audit doctype -> (field with the doctype, field with the name) of the document the row is about
REFERENCE = {
	LOG: ("reference_doctype", "reference_name"),
	REQUEST: ("reference_doctype", "reference_name"),  # G53: carries the amount of the document
	"Version": ("ref_doctype", "docname"),
}
# G43, decision of the Product Owner: change history (not the documents, not the approval log) that a
# System Administrator without a company limit sees in addition. These types hold no business data.
TECHNICAL_HISTORY = frozenset({"System Settings", "Workflow", "Email Account", "Custom Field"})
TECHNICAL_ROLE = "2B System Administrator"


class _NameIn(Criterion):
	"""`field IN (subquery)` with the values written into the subquery. Permission hooks of other apps
	return plain SQL text; in a parameterized query a "%" in it (company "100% Paxta") would be taken
	for a placeholder, so it is doubled exactly when the outer query has parameters."""

	def __init__(self, field, query):
		super().__init__()
		self.field, self.query = field, query

	def get_sql(self, **kwargs):
		names = self.query.get_sql(param_wrapper=EscapedValueWrapper())
		if kwargs.get("param_wrapper") and not isinstance(kwargs["param_wrapper"], EscapedValueWrapper):
			names = names.replace("%", "%%")
		return f"{self.field.get_sql(**kwargs)} IN ({names})"


def user_companies(user: str) -> set | None:
	"""Companies the user is limited to (with sub-companies); None = no limit."""
	if user == "Administrator":
		return None
	rows = get_user_permissions(user).get("Company")
	if not rows:
		return None
	# a permission that applies to one doctype only does not open the company here
	return {r.get("doc") for r in rows if not r.get("applicable_for")}


def _company_rows():
	"""user -> (companies, has a permission valid for all doctypes)"""
	out = {}
	for r in frappe.get_all("User Permission", {"allow": "Company"}, ["user", "for_value", "applicable_for"], limit=0):
		companies, full = out.get(r.user, (set(), False))
		out[r.user] = (companies | {r.for_value}, full or not r.applicable_for)
	return out


def users_within(companies: set) -> set:
	"""Users whose every company is among `companies`. Users without a company (or with one that
	applies to some doctypes only) have wider access and are therefore never included."""
	return {u for u, (c, full) in _company_rows().items() if full and c <= companies}


def changes_within(companies: set, users: set) -> list:
	"""Access changes that concern only `companies`: the user's companies today and those in the
	change itself (a new user has no company before the change is applied)."""
	has_company = set(_company_rows())
	out = []
	for r in frappe.get_all(ACCESS, fields=["name", "user", "add_permissions", "remove_permissions"], limit=0):
		named = {p.get("for_value") for f in (r.add_permissions, r.remove_permissions) for p in json.loads(f or "[]")
		         if p.get("allow") == "Company"}
		if named <= companies and (r.user in users or (named and r.user not in has_company)):
			out.append(r.name)
	return out


def _readable_names(doctype: str, user: str, companies: set | None):
	"""Names of the documents of `doctype` the user may read: a subquery or list, True (all), or None."""
	if not doctype or not frappe.db.exists("DocType", doctype):
		return None
	meta = frappe.get_meta(doctype)
	if meta.istable or meta.get("is_virtual") or not get_role_permissions(meta, user=user).get("read"):
		return None
	if meta.issingle:
		return True if has_frappe_permission(doctype, "read", user=user, print_logs=False) else None
	if doctype == "User" and companies is not None:  # a User has no company field
		return sorted(users_within(companies)) or None
	query = frappe.qb.get_query(doctype, fields=["name"], user=user, ignore_permissions=False)
	for closed in _closed_by_a_row(meta, user):
		query = query.where(frappe.qb.DocType(doctype).name.notin(closed))
	return query


def _closed_by_a_row(meta, user: str):
	"""Frappe lists a document but does not open it when a row of its tables points outside the User
	Permissions of the reader (a payment method with the account of another company). The history
	follows what can be opened, so these documents are taken out. Same rule as
	frappe.permissions.has_user_permission."""
	permissions = get_user_permissions(user)
	strict = cint(frappe.get_system_settings("apply_strict_user_permissions"))
	for table_field in meta.get_table_fields() if permissions else ():
		row = frappe.qb.DocType(table_field.options)
		for link in frappe.get_meta(table_field.options).get_link_fields():
			allowed = get_allowed_docs_for_doctype(permissions.get(link.options) or [], meta.name)
			if link.ignore_user_permissions or not allowed:
				continue
			value = Coalesce(row[link.fieldname], "")
			outside = value.notin(allowed) if strict else value.notin([*allowed, ""])
			yield frappe.qb.from_(row).select(row.parent).where(
				(row.parenttype == meta.name) & row.parent.isnotnull() & outside)


def _name_in(field, names):
	return field.isin(names) if isinstance(names, list) else _NameIn(field, names)


def _reference_condition(audit_doctype, user, companies, reference_doctypes):
	table = frappe.qb.DocType(audit_doctype)
	dt_field, name_field = (table[f] for f in REFERENCE[audit_doctype])
	cond = table.name == ""  # nothing
	technical = audit_doctype == "Version" and companies is None and TECHNICAL_ROLE in frappe.get_roles(user)
	for dt in reference_doctypes:
		if technical and dt in TECHNICAL_HISTORY:
			names = True
		elif audit_doctype == LOG and dt == "User" and frappe.has_permission(ACCESS, "read", user=user):
			# log rows about a user are the access changes, which this reader (auditor) sees anyway
			names = True if companies is None else sorted(users_within(companies)) or None
		else:
			names = _readable_names(dt, user, companies)
		if names is True:
			cond |= dt_field == dt
		elif names is not None:
			cond |= (dt_field == dt) & _name_in(name_field, names)
	return cond


def _condition(doctype, user, reference_doctypes=None):
	"""Extra condition for this reader; None = every row."""
	if user == "Administrator":
		return None
	companies = user_companies(user)
	if companies is None and doctype not in REFERENCE:
		return None
	table = frappe.qb.DocType(doctype)
	if doctype in REFERENCE:
		if reference_doctypes is None:
			field = table[REFERENCE[doctype][0]]
			reference_doctypes = [r[0] for r in frappe.qb.from_(table).select(field).distinct().run()]
		return _reference_condition(doctype, user, companies, reference_doctypes)
	users = users_within(companies)
	if doctype == ACCESS:
		return table.name.isin(changes_within(companies, users) or [""])
	if doctype == "User Permission":
		# who has access to my company, and everything about users who are only in my companies
		return ((table.allow == "Company") & table.for_value.isin(sorted(companies) or [""])) | table.user.isin(sorted(users) or [""])
	raise NotImplementedError(doctype)


def query_condition(user, doctype):
	return _condition(doctype, user or frappe.session.user)


def has_permission(doc, ptype=None, user=None, debug=False):
	user = user or frappe.session.user
	if doc.is_new():
		return True  # creation is decided by role rights and the document's own guard
	reference = None
	if doc.doctype in REFERENCE:
		# from the database, not from the document a client may have sent
		reference = [frappe.db.get_value(doc.doctype, doc.name, REFERENCE[doc.doctype][0])]
	table = frappe.qb.DocType(doc.doctype)
	cond = _condition(doc.doctype, user, reference)
	if cond is None:
		return True
	return bool(frappe.qb.from_(table).select(table.name).where(table.name == doc.name).where(cond).run())
