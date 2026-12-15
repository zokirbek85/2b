"""G50: the Setup Wizard sets up the company, never an account.

Frappe's wizard takes a name and a password, writes the password without any check and signs the caller
in as that person. On a site with 2B these entries are dropped: administrators come from the server
console (access.bootstrap_admin) and everyone else through an access change. credentials.on_login
refuses the session as well, should a later version of Frappe find another way to it.
"""

import json

import frappe
from frappe import _
from frappe.desk.page.setup_wizard import setup_wizard

from twob_core import credentials
from twob_core.audit import context, log_when_settled

ACCOUNT = ("email", "password", "full_name")


def _without_account(data) -> dict:
	# Frappe reads the whole request when this argument is empty
	data = data or frappe.local.form_dict
	if isinstance(data, str):
		data = json.loads(data)
	data = dict(data)
	given = [f for f in ACCOUNT if data.pop(f, None)] if any(data.get(f) for f in ("email", "password")) else []
	if given:
		log_when_settled(credentials.ACTION_REFUSED, ("User", frappe.session.user),
		                 comment=f"setup wizard: {', '.join(given)} of an account ignored ({context()})")
		frappe.msgprint(_("The Setup Wizard does not create users and does not set passwords. The first administrators are created from the "
		                  "server console."))
	data.pop("full_name", None)
	return data or {"language": "English"}


@frappe.whitelist()
def setup_complete(args: str | dict | None = None):
	return setup_wizard.setup_complete(_without_account(args))


@frappe.whitelist()
def initialize_system_settings_and_user(system_settings_data: str | dict | None = None, user_data: str | dict | None = None):
	_without_account(user_data)  # recorded if somebody tries
	return setup_wizard.initialize_system_settings_and_user(system_settings_data or {"language": "en"}, {"language": "en"})
