"""Install and migrate hooks of twob_ui. Only display settings of the site: the 2B home page and the
three UI languages, and 2B as the app that opens after sign-in. No right, rule or business record is touched."""

import frappe

HOME_PAGE = "twob-home"
LANGUAGES = ("uz", "ru", "en")


def _apply():
	frappe.db.set_default("desktop:home_page", HOME_PAGE)
	# after sign-in the desk opens the 2B app (not a security setting: twob_core locks none of this)
	frappe.db.set_single_value("System Settings", "default_app", "twob_ui")
	for code in LANGUAGES:
		if frappe.db.exists("Language", code):
			frappe.db.set_value("Language", code, "enabled", 1)


def after_install():
	_apply()


def after_migrate():
	_apply()
