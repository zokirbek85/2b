"""Console-only helpers for the N1 tests (account lifecycle). They stand for states that the application does not
create on its own: a key made before the rule, an old request, a disabled account in a site of the old code.
Refused in web requests, for other users than Administrator and on sites without allow_tests."""

import frappe
from frappe.utils import add_to_date, now_datetime


def _console():
	if getattr(frappe.local, "request", None) or frappe.session.user != "Administrator" or not frappe.conf.allow_tests:
		raise frappe.PermissionError("local test helper, console only")


def set_enabled(email: str, value: int):
	"""Raw database write, past every hook: only the setup of a test (also on the old code)."""
	_console()
	if not email.endswith(".test"):
		raise frappe.PermissionError("test accounts only")
	frappe.db.set_value("User", email, "enabled", int(value), update_modified=False)
	frappe.db.commit()
	frappe.clear_cache(user=email)


def give_key(email: str, key: str, secret: str):
	"""An API key that existed before (since G45 nobody can make one for a 2B account, see N2)."""
	_console()
	if not email.endswith(".test"):
		raise frappe.PermissionError("test accounts only")
	from frappe.utils.password import set_encrypted_password

	frappe.db.set_value("User", email, "api_key", key, update_modified=False)
	set_encrypted_password("User", email, secret, "api_secret")
	frappe.db.commit()


def age_request(name: str, hours: int):
	"""Make an access change look as if it had been requested `hours` ago."""
	_console()
	frappe.db.set_value("TwoB Access Change", name, "requested_on", add_to_date(now_datetime(), hours=-int(hours)), update_modified=False)
	frappe.db.commit()
