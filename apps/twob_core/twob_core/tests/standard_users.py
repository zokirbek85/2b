"""Console helper for the C3 tests (ERPNext's own roles, to prove the guard and not a right tweak).

Access changes refuse standard roles for everyone since G41, so these local test users are made from
the server console only. Not whitelisted; refuses to run in a web request and outside *.test users.
"""

import frappe


def create(email: str, first_name: str, password: str, roles: list):
	if getattr(frappe.local, "request", None) or frappe.session.user != "Administrator" or not email.endswith(".test"):
		raise frappe.PermissionError("local test helper, console only")
	frappe.flags.twob_access_apply = True
	try:
		frappe.get_doc({"doctype": "User", "email": email, "first_name": first_name, "send_welcome_email": 0,
		                "new_password": password, "user_type": "System User",
		                "roles": [{"role": r} for r in roles]}).insert(ignore_permissions=True)
	finally:
		frappe.flags.twob_access_apply = False
	frappe.db.commit()


def set_password(email: str, password: str):
	"""Stands for the owner who opened the personal link: an account loses the password given by its
	creator when it gets its first role (G45), and dev has no mail server."""
	if getattr(frappe.local, "request", None) or frappe.session.user != "Administrator" or not email.endswith(".test"):
		raise frappe.PermissionError("local test helper, console only")
	from frappe.utils.password import update_password

	from twob_core.credentials import revoke

	revoke(email)
	update_password(email, password)
	frappe.db.commit()


def clear_reset_limit():
	"""Frappe allows a few password resets per hour and address; the suite may run twice in an hour."""
	if getattr(frappe.local, "request", None) or frappe.session.user != "Administrator" or not frappe.conf.allow_tests:
		raise frappe.PermissionError("local test helper, console only")
	frappe.cache.delete_keys("rl:frappe.core.doctype.user.user.reset_password")
