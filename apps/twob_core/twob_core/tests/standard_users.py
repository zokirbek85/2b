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
