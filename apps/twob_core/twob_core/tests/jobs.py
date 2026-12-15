"""Background-job entry points used by test_bypass (enqueued server-side only; not whitelisted)."""

import frappe


def submit_doc(doctype, name):
	frappe.get_doc(doctype, name).submit()
	frappe.db.commit()


def approve_request(request):
	"""Runs as the enqueuing user (Administrator for scheduler/system jobs)."""
	from twob_core.approvals.engine import approve

	approve(request, "from a background job")
	frappe.db.commit()


def visible_rows(doctype, filters):
	"""What a list query returns inside a worker, as the enqueuing user (G40)."""
	return frappe.get_list(doctype, filters=filters, pluck="name", limit=0)


def export_rows(doctype, filters):
	"""The file of Desk's "export in background", without the mail (G40)."""
	from frappe.desk.reportview import _export_query

	params = frappe._dict(doctype=doctype, fields=["name"], filters=filters, as_list=True, limit_page_length=None,
	                      file_format_type="CSV", title=doctype)
	content = _export_query(params, frappe._dict(delimiter=",", quoting=2, decimal_sep="."), populate_response=False)[2]
	return content.decode() if isinstance(content, bytes) else content


def request_change(user, add_roles):
	from twob_core.access import request_access_change

	request_access_change(user=user, reason="from a background job", add_roles=add_roles)
	frappe.db.commit()


def set_password_of(user, password):
	from frappe.core.doctype.user.user import change_password

	change_password(user, password)
	frappe.db.commit()


def approve_change(name):
	from twob_core.access import approve_access_change

	approve_access_change(name)
	frappe.db.commit()


def add_right(role):
	"""G44: a rule for every login, from a worker."""
	frappe.get_doc({"doctype": "Custom DocPerm", "parent": "Salary Slip", "parenttype": "DocType", "parentfield": "permissions", "role": role,
	                "read": 1}).insert(ignore_permissions=True)
