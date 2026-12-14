"""A3: the VAT rate as a draft rule version; ERPNext's 20 % templates of existing companies are disabled."""

import frappe

from twob_uz.frameworks.seed import seed
from twob_uz.vat.setup import COUNTRY, disable_outdated_templates


def execute():
	seed()
	for company in frappe.get_all("Company", {"country": COUNTRY}, pluck="name"):
		disable_outdated_templates(company)
