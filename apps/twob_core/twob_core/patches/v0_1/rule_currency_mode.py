"""Rules created before currency_mode existed: Frappe had pre-filled `currency` with the global
default, silently restricting "any currency" rules to that currency. Rules whose currency equals
the company's currency become "any currency"; other currencies stay specific."""

import frappe


def execute():
	for r in frappe.get_all("TwoB Approval Rule", fields=["name", "company", "currency"]):
		company_ccy = frappe.get_cached_value("Company", r.company, "default_currency")
		if not r.currency or r.currency == company_ccy:
			frappe.db.set_value("TwoB Approval Rule", r.name,
			                    {"currency_mode": "Any currency (company-currency amount)", "currency": None}, update_modified=False)
		else:
			frappe.db.set_value("TwoB Approval Rule", r.name,
			                    {"currency_mode": "Only documents in a specific currency"}, update_modified=False)
	frappe.cache.delete_value("twob_governed_doctypes")
