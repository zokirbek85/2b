"""G46: functions of Frappe, ERPNext and Frappe HR that read accounts without a permission check.

``hooks.override_whitelisted_methods`` routes the endpoints here. Each one calls the original and then
leaves out, or refuses, the people the caller may not see. The rule itself is in company_scope
(visible_users); there is no second one here. The guards at the end do the same for ids that a person
puts into a document.

Not covered, because they are fields of the document itself: `owner`, `modified_by` and `_liked_by` of
shared master data (docs/security/g46-fix.md).
"""

import json
import re

import frappe
from frappe import _
from frappe.core.doctype.user.user import STANDARD_USERS

from twob_core.company_scope import visible_users

# an author the reader may not see; the entry stays, so that nobody misses that something happened
ID = re.compile(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+")
AUTHOR_KEYS = ("fullname", "sender_full_name", "comment_by")
WRITTEN_KEYS = ("content", "data", "subject")


def _hidden(names) -> set:
	"""Those of `names` the caller may not see, compared as the database does: without case and spaces.
	Unknown names count as hidden, so that an answer does not tell whether an account exists."""
	visible = visible_users(frappe.session.user)
	if visible is None:
		return set()
	visible = {v.lower() for v in visible}
	return {n for n in names if n and str(n).strip().lower() not in visible}


def _refuse_hidden(names, label):
	"""The same answer as for an account that does not exist."""
	if hidden := _hidden(names):
		frappe.throw(_("Could not find {0}").format(", ".join(f"{_(label)}: {n}" for n in sorted(hidden, key=str))), frappe.LinkValidationError)


def _drop(user_info):
	for name in _hidden(list(user_info or {})):
		user_info.pop(name)


def _list(value) -> list:
	value = frappe.parse_json(value)
	return [v for v in (value if isinstance(value, list) else [value]) if isinstance(v, str)]


# --------------------------------------------------------------------------- mentions, viewers, mail

def _open_groups(groups) -> list:
	"""User groups whose enabled members are all visible."""
	rows = frappe.get_all("User Group Member", {"parent": ["in", [g["id"] for g in groups]], "parenttype": "User Group"}, ["parent", "user"], limit=0) if groups else []
	enabled = set(frappe.get_all("User", {"name": ["in", [r.user for r in rows]], "enabled": 1}, pluck="name", limit=0)) if rows else set()
	hidden = _hidden(enabled)
	closed = {r.parent for r in rows if r.user in hidden}
	return [g for g in groups if g["id"] not in closed]


@frappe.whitelist()
def get_names_for_mentions(search_term: str, page_length: int = 10):
	"""Frappe cuts its list to the page before anybody could filter it, so the search is done here, on
	the same two cached lists."""
	from frappe.desk import search

	if not search_term or not search_term.strip():
		return []
	term = search_term.lower()
	people = frappe.cache.get_value("users_for_mentions", search.get_users_for_mentions)
	hidden = _hidden([p["id"] for p in people])
	groups = frappe.cache.get_value("user_groups", search.get_user_groups)
	found = [p for p in people if p["id"] not in hidden] + _open_groups(groups)
	found = sorted((p for p in found if term in (p["value"] or "").lower()), key=lambda p: p["value"])
	found = found[: min(max(frappe.utils.cint(page_length), 1), search.MAX_MENTIONS_PAGE_LENGTH)]
	return [{**p, "link": frappe.utils.get_url_to_form("User Group" if p.get("is_group") else "User", p["id"])} for p in found]


@frappe.whitelist()
def get_user_info_for_viewers(users: str | list[str]):
	"""Also asked by realtime/handlers.js, which tells each viewer who else has the document open."""
	from frappe.desk.form.load import get_user_info_for_viewers as original

	users = _list(users)
	info = original(users)
	_drop(info)
	return info


@frappe.whitelist()
def get_recipient_avatars(emails: str) -> dict:
	from frappe.email import get_recipient_avatars as original

	out = original(emails)
	_drop(out["user_info"])
	return out


@frappe.whitelist()
def get_notification_logs(limit: int = 20, read: int | None = None):
	from frappe.desk.doctype.notification_log.notification_log import get_notification_logs as original

	return _neutral(original(limit, read))


# --------------------------------------------------------------------------- authors in a document

def _neutral(data, more=()):
	"""`data` (an answer about one document) with the people the reader may not see replaced by a
	neutral name. Text written by a person keeps its words; only ids are replaced in it."""
	if visible_users(frappe.session.user) is None:
		return data
	ids = list(set(ID.findall(json.dumps(data, default=str))) | set(more))
	rows = frappe.get_all("User", or_filters=[["name", "in", ids], ["email", "in", ids]], fields=["name", "email", "full_name", "first_name", "last_name"], limit=0) if ids else []
	hidden = _hidden([r.name for r in rows])
	rows = [r for r in rows if r.name in hidden]
	if isinstance(data, dict):
		_drop(data.get("user_info"))
	if not rows:
		return data
	for r in rows:
		r.short_name = " ".join(filter(None, (r.first_name, r.last_name)))  # log entries leave out the middle name
	# the technical account stays recognizable, only its address goes
	label = {w.lower(): r.name if r.name in STANDARD_USERS else _("Another user")
	         for r in rows for w in (r.full_name, r.short_name, r.email, r.name) if w}

	def replace(words):
		words = "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))
		return lambda text: re.sub(rf"(?<![\w.+-])(?:{words})(?![\w-]|\.\w)", lambda m: label[m.group().lower()], text, flags=re.IGNORECASE)

	by_id = replace({w for r in rows for w in (r.name, r.email) if w})
	by_any = replace(label)

	def clean(value, written=False):
		if isinstance(value, str):
			return (by_id if written else by_any)(value)
		if isinstance(value, (list, tuple)):
			return [clean(v, written) for v in value]
		if not isinstance(value, dict):
			return value
		person_wrote = (value.get("comment_type") == "Comment" or "communication_type" in value or "data" in value and "owner" in value
		                or value.get("type") in ("comment", "email", "version"))
		return frappe._dict({k: clean(v, k not in AUTHOR_KEYS and (written or (person_wrote and k in WRITTEN_KEYS))) for k, v in value.items()})

	return clean(data)


def _people_of(doctype, name) -> set:
	"""Log entries name the assigned person only by full name."""
	rows = frappe.get_all("ToDo", {"reference_type": doctype, "reference_name": str(name)}, ["allocated_to", "assigned_by"], limit=0)
	return {u for r in rows for u in (r.allocated_to, r.assigned_by) if u}


def _neutral_docinfo():
	if info := frappe.response.get("docinfo"):
		frappe.response["docinfo"] = _neutral(info, _people_of(info.doctype, info.name))


@frappe.whitelist()
def getdoc(doctype: str, name: str | int):
	from frappe.desk.form.load import getdoc as original

	out = original(doctype, name)
	_neutral_docinfo()
	return out


@frappe.whitelist()
def get_docinfo(doc: dict | str | None = None, doctype: str | None = None, name: str | int | None = None):
	from frappe.desk.form.load import get_docinfo as original

	# `doc` is for callers inside the server; a client names the document, which is then checked
	original(doctype=doctype, name=name)
	_neutral_docinfo()


@frappe.whitelist()
def get_communications(doctype: str, name: str | int, start: str | int = 0, limit: str | int = 20):
	from frappe.desk.form.load import get_communications as original

	return _neutral(original(doctype, name, start, limit))


@frappe.whitelist(methods=["POST", "PUT"])
def savedocs(doc: str, action: str):
	from frappe.desk.form.save import savedocs as original

	original(doc, action)
	_neutral_docinfo()


@frappe.whitelist(methods=["POST", "PUT"])
def cancel(doctype: str | None = None, name: str | int | None = None, workflow_state_fieldname: str | None = None,
           workflow_state: str | None = None):
	from frappe.desk.form.save import cancel as original

	original(doctype, name, workflow_state_fieldname, workflow_state)
	_neutral_docinfo()


@frappe.whitelist(methods=["POST", "PUT"])
def discard(doctype: str, name: str | int):
	from frappe.desk.form.save import discard as original

	original(doctype, name)
	_neutral_docinfo()


@frappe.whitelist()
def get_activity_timeline(doctype: str, name: str | int, visible_types: list[str | dict[str, list[str]]] | str | None = None) -> dict:
	from frappe.desk.form.activity import get_activity_timeline as original

	return _neutral(original(doctype, name, visible_types), _people_of(doctype, name))


@frappe.whitelist()
def get_more_email_activities(doctype: str, name: str | int, start: int) -> dict:
	from frappe.desk.form.activity import get_more_email_activities as original

	return _neutral(original(doctype, name, start))


@frappe.whitelist()
def get_more_milestone_activities(doctype: str, name: str | int, start: int) -> dict:
	from frappe.desk.form.activity import get_more_milestone_activities as original

	return _neutral(original(doctype, name, start))


# --------------------------------------------------------------------------- lists

@frappe.whitelist()
@frappe.read_only()
def get_report_view():
	from frappe.desk.reportview import get as original

	out = original()
	if isinstance(out, dict):
		_drop(out.get("user_info"))
	return out


@frappe.whitelist()
def get_group_by_count(doctype: str, current_filters: str, field: str) -> list[dict]:
	from frappe.desk.listview import get_group_by_count as original

	rows = original(doctype, current_filters, field)
	df = frappe.get_meta(doctype).get_field(field)
	if field in ("owner", "modified_by", "assigned_to") or (df and df.fieldtype == "Link" and df.options == "User"):
		hidden = _hidden([r["name"] for r in rows])
		rows = [r for r in rows if r["name"] not in hidden]
	return rows


@frappe.whitelist()
def get_shares(doctype: str, name: str) -> list:
	from frappe.share import get_users as original

	return _neutral(original(doctype, name))


# --------------------------------------------------------------------------- functions that take an id

@frappe.whitelist()
def assign(args: dict | None = None):
	from frappe.desk.form.assign_to import add as original

	_refuse_hidden(_list((args or frappe.local.form_dict).get("assign_to")), "Allocated To")
	return original(args)


@frappe.whitelist()
def assign_multiple(args: dict | None = None):
	from frappe.desk.form.assign_to import add_multiple as original

	_refuse_hidden(_list((args or frappe.local.form_dict).get("assign_to")), "Allocated To")
	return original(args)


@frappe.whitelist()
def share(doctype: str, name: str | int, user: str | None = None, read: str | bool | int = 1, write: str | bool | int = 0,
          submit: str | bool | int = 0, share: str | bool | int = 0, everyone: str | bool | int = 0, notify: str | bool | int = 0):
	from frappe.share import add as original

	_refuse_hidden([user] if user else [], "User")
	return original(doctype, name, user=user, read=read, write=write, submit=submit, share=share, everyone=everyone, notify=notify)


@frappe.whitelist()
def get_company_contact(user: str):
	from erpnext.stock.doctype.shipment.shipment import get_company_contact as original

	_refuse_hidden([user], "User")
	return original(user)


@frappe.whitelist()
def flow_find_users(query: str | None = None) -> list[dict]:
	from frappe.flow.api.api import find_users as original

	rows = original(query)
	hidden = _hidden([r["name"] for r in rows])
	return [r for r in rows if r["name"] not in hidden]


@frappe.whitelist(methods=["POST"])
def flow_share_session(session: str, user: str) -> list[dict]:
	from frappe.flow.api.api import share_session as original

	_refuse_hidden([user], "User")
	return original(session, user)


# --------------------------------------------------------------------------- approvers and teams

def _visible_rows(rows):
	"""Rows whose first value is an account."""
	rows = [tuple(r) for r in rows]
	hidden = _hidden([r[0] for r in rows])
	return [r for r in rows if r[0] not in hidden]


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_approvers(doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict):
	from hrms.hr.doctype.department_approver.department_approver import get_approvers as original

	return _visible_rows(original(doctype, txt, searchfield, start, page_len, filters))


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_interviewer_list(doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict) -> list:
	from hrms.hr.doctype.interview.interview import get_interviewer_list as original

	return _visible_rows(original(doctype, txt, searchfield, start, page_len, filters))


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_team_members(doctype, txt, searchfield, start, page_len, filters):
	from erpnext.assets.doctype.asset_maintenance.asset_maintenance import get_team_members as original

	return _visible_rows(original(doctype, txt, searchfield, start, page_len, filters))


def _visible_approvers(rows):
	hidden = _hidden([r["name"] for r in rows])
	return [r for r in rows if r["name"] not in hidden]


def _approval_details(details, field):
	if _hidden([details[field]]):
		details[field] = details[f"{field}_name"] = None
	details["department_approvers"] = _visible_approvers(details["department_approvers"])
	return details


@frappe.whitelist()
def get_shift_request_approvers(employee: str) -> str | list[str]:
	from hrms.api import get_shift_request_approvers as original

	return _visible_approvers(original(employee))


@frappe.whitelist()
def get_leave_approval_details(employee: str) -> dict:
	from hrms.api import get_leave_approval_details as original

	return _approval_details(original(employee), "leave_approver")


@frappe.whitelist()
def get_expense_approval_details(employee: str) -> dict:
	from hrms.api import get_expense_approval_details as original

	return _approval_details(original(employee), "expense_approver")


@frappe.whitelist()
def get_leave_approver(employee: str, leave_application: str | None = None) -> str | None:
	from hrms.hr.doctype.leave_application.leave_application import get_leave_approver as original

	approver = original(employee, leave_application)
	return None if _hidden([approver]) else approver


@frappe.whitelist()
def get_leave_approver_and_mandatory(employee: str) -> dict:
	from hrms.hr.doctype.leave_application.leave_application import get_leave_approver_and_mandatory as original

	out = original(employee)
	if _hidden([out["leave_approver"]]):
		out["leave_approver"] = None
	return out


# --------------------------------------------------------------------------- ids put into a document

def _links(doc) -> dict:
	"""(doctype, field, account) -> message part, for every link to an account in the document and its rows"""
	out = {}
	for d in (doc, *doc.get_all_children()):
		for df in d.meta.get_link_fields():
			if df.options == "User" and (value := d.get(df.fieldname)):
				row = f"{_('Row')} #{d.idx}: " if d is not doc else ""
				out[(d.doctype, df.fieldname, value)] = f"{row}{_(df.label, context=df.parent)}: {value}"
	return out


def guard_links(doc, method=None):
	"""doc_events "*" before_validate. Frappe copies name and e-mail of a linked account into the
	document, so a typed id was enough to read them. Links that are stored already stay valid: people
	leave, their documents remain. Documents written by the server itself are not concerned."""
	flags = frappe.flags
	if doc.flags.ignore_permissions or flags.in_install or flags.in_migrate or flags.in_patch:
		return
	if not (links := _links(doc)):
		return
	if hidden := _hidden({value for _dt, _field, value in links}):
		before = {} if doc.is_new() else _links(doc.get_doc_before_save() or frappe.get_doc(doc.doctype, doc.name))
		if new := [text for key, text in links.items() if key[2] in hidden and key not in before]:
			frappe.throw(_("Could not find {0}").format(", ".join(new)), frappe.LinkValidationError)


def _mentioned(content) -> set:
	"""Accounts mentioned in a text, through groups as well (there only the enabled ones are told)."""
	if "mention" not in (content or ""):
		return set()
	from bs4 import BeautifulSoup

	tags = [t for t in BeautifulSoup(content, "html.parser").find_all(class_="mention") if t.get("data-id")]
	groups = {t["data-id"] for t in tags if t.get("data-is-group") == "true"}
	members = frappe.get_all("User Group Member", {"parent": ["in", groups], "parenttype": "User Group"}, pluck="user", limit=0) if groups else []
	members = frappe.get_all("User", {"name": ["in", members], "enabled": 1}, pluck="name", limit=0) if members else []
	return {t["data-id"] for t in tags if t.get("data-is-group") != "true"} | set(members)


def guard_mentions(doc, method=None):
	"""doc_events Comment before_validate. A mention sends title and text of the document to the person."""
	before = None if doc.is_new() else frappe.db.get_value("Comment", doc.name, "content")
	_refuse_hidden(_mentioned(doc.content) - _mentioned(before), "User")
