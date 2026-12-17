"""Who sees the audit trail, the change history, access administration (G40, G42, G43) and people (G46).

A user with Company User Permissions is *limited* to those companies; a user without any sees all
companies (this is how Frappe treats User Permissions, and 2B relies on it).

Frappe applies User Permissions through link fields. Audit rows point to their document with a
doctype + name pair, so Frappe alone does not limit them. The hooks below add the missing rule: a
user sees an audit row only if they may read the document it is about. This holds with and without a
company limit (G43); only Administrator sees every row. One exception, TECHNICAL_HISTORY: System
Administrators see the changes of four technical types. Nothing is written: old (hash-chained) log
rows stay as they are. Approvers find their work in get_my_pending_approvals, which has its own check.

People (G46): a person sees themselves and the enabled accounts that share a company with them, see
visible_users. User has no company field, so Frappe showed every account to everybody. The same set
limits the contacts Frappe keeps for accounts, the functions in overrides/people.py that read
accounts without a check, and the ids a person may put into a document.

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
RENAMED = ("Renamed", "Merged")  # audit.py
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
PEOPLE = ("User", "Contact")  # G46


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


def visible_users(reader: str) -> set | None:
	"""Accounts `reader` may see; None = all. Only Administrator and System Administrators without a
	company limit see all: they create accounts and grant companies. Everybody else sees themselves and
	the enabled accounts with a common company. Sub-companies count on both sides, so the relation is
	the same in both directions. A permission for one doctype only does not make a colleague."""
	if reader == "Administrator":
		return None
	if TECHNICAL_ROLE in frappe.get_roles(reader) and user_companies(reader) is None:
		return None
	tree = {c.name: (c.lft, c.rgt) for c in frappe.get_all("Company", fields=["name", "lft", "rgt"], limit=0)}
	companies = {}
	for r in frappe.get_all("User Permission", {"allow": "Company", "applicable_for": ["is", "not set"]},
	                        ["user", "for_value", "hide_descendants"], limit=0):
		mine = companies.setdefault(r.user, set())
		mine.add(r.for_value)
		if r.for_value in tree and not r.hide_descendants:
			left, right = tree[r.for_value]
			mine.update(c for c, (lft, rgt) in tree.items() if left <= lft and rgt <= right)
	own = companies.get(reader, set())
	colleagues = [u for u, c in companies.items() if own & c]
	enabled = frappe.get_all("User", {"name": ["in", colleagues], "enabled": 1}, pluck="name", limit=0) if colleagues else []
	return {reader, *enabled}


def _hidden_contacts(visible: set):
	"""Contacts that belong to an account the reader may not see, by the account or by an address. Frappe
	makes one for every account, with name, e-mail and phone. A contact of a customer, supplier or other
	partner is business data and stays, also when Frappe connects it to an account with that address."""
	contact, account, mail, link = (frappe.qb.DocType(d) for d in ("Contact", "User", "Contact Email", "Dynamic Link"))
	partners = frappe.qb.from_(link).select(link.parent).where(
		(link.parenttype == "Contact") & link.parent.isnotnull() & link.link_doctype.notin(["User", "Employee", "Company"]))
	hidden = account.name.notin(sorted(visible))
	by_account = frappe.qb.from_(contact).join(account).on(account.name == contact.user).select(contact.name).where(
		hidden & contact.name.notin(partners))
	by_address = frappe.qb.from_(mail).join(account).on(account.name == mail.email_id).select(mail.parent).where(
		hidden & (mail.parenttype == "Contact") & mail.parent.isnotnull() & mail.parent.notin(partners))
	return by_account, by_address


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
		return sorted(users_within(companies) & (visible_users(user) or set())) or None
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


def _renamed_entries(doctype: str) -> dict:
	"""Log entries that carry an earlier name of a document -> its present name (G55). Entries keep the
	name of their time, a renaming is an entry of its own (audit.record_rename). An earlier name may be
	in use again for another document: only entries older than the renaming belong to the renamed one."""
	table = frappe.qb.DocType(LOG)
	later = {}
	for old, new, at in (frappe.qb.from_(table).select(table.comment, table.reference_name, table.creation)
	                     .where((table.reference_doctype == doctype) & table.action.isin(RENAMED)).orderby(table.creation).run()):
		later.setdefault(old.casefold(), []).append((at, new))
	if not later:
		return {}
	out = {}
	for entry, name, at in (frappe.qb.from_(table).select(table.name, table.reference_name, table.creation)
	                        .where((table.reference_doctype == doctype) & table.reference_name.isin(list(later))).run()):
		present = name
		while step := next((s for s in later.get(present.casefold(), []) if s[0] > at), None):
			at, present = step
		if present != name:
			out[entry] = present
	return out


def _among(doctype, names, wanted) -> set:
	"""Those of `wanted` that are in `names` (a result of _readable_names)."""
	if names is True:
		return wanted
	if isinstance(names, list):
		return wanted & set(names)
	return {r[0] for r in names.where(frappe.qb.DocType(doctype).name.isin(sorted(wanted))).run()}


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
		if names is None:
			continue
		allowed = None if names is True else _name_in(name_field, names)
		if allowed is not None and audit_doctype == LOG and (moved := _renamed_entries(dt)):
			open_now = _among(dt, names, set(moved.values()))
			allowed &= table.name.notin(sorted(moved))
			if mine := sorted(e for e, present in moved.items() if present in open_now):
				allowed |= table.name.isin(mine)
		cond |= (dt_field == dt) & allowed if allowed is not None else dt_field == dt
	return cond


def _condition(doctype, user, reference_doctypes=None):
	"""Extra condition for this reader; None = every row."""
	if user == "Administrator":
		return None
	if doctype in PEOPLE:
		if (visible := visible_users(user)) is None:
			return None
		name = frappe.qb.DocType(doctype).name
		if doctype == "User":
			return name.isin(sorted(visible))
		return Criterion.all([~_NameIn(name, hidden) for hidden in _hidden_contacts(visible)])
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
