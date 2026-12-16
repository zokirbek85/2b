"""Console helpers for tests/policy/test_people_visibility.py (G46): rows no 2B role may write over HTTP.
Not whitelisted; refuses to run in a web request and outside test sites."""

import frappe


def _console_only():
	if getattr(frappe.local, "request", None) or frappe.session.user != "Administrator" or not frappe.conf.allow_tests:
		raise frappe.PermissionError("local test helper, console only")


def _saved(doc):
	name = doc.insert(ignore_permissions=True).name
	frappe.db.commit()
	return name


def customer_contact(customer, email):
	_console_only()
	return _saved(frappe.get_doc({"doctype": "Contact", "first_name": frappe.generate_hash(length=8), "email_ids": [{"email_id": email, "is_primary": 1}],
	                              "links": [{"link_doctype": "Customer", "link_name": customer}]}))


def loose_contact(email):
	"""The address is not the first one, so Frappe does not connect the contact to the account."""
	_console_only()
	return _saved(frappe.get_doc({"doctype": "Contact", "first_name": frappe.generate_hash(length=8),
	                              "email_ids": [{"email_id": f"{frappe.generate_hash(length=8)}@policy.test", "is_primary": 1}, {"email_id": email}]}))


def todo(owner, assigned_by):
	"""A task of `owner` from a person who is not visible to them (any more)."""
	_console_only()
	name = _saved(frappe.get_doc({"doctype": "ToDo", "description": "old", "allocated_to": owner, "assigned_by": assigned_by}))
	frappe.db.set_value("ToDo", name, "owner", owner)
	frappe.db.commit()
	return name
