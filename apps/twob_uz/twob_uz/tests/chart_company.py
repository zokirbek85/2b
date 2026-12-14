"""Console helper of tests/policy/test_chart.py: a test company with ERPNext's standard chart and no chart
record. Local test sites only; it refuses any other company and any company with ledger entries."""

import frappe

from twob_uz.charts import COMPANY_CHART
from twob_uz.frameworks import ASSIGNMENT

COMPANY, ABBR = "A2 NAS Test Co", "A2N"


def reset():
	if not frappe.conf.allow_tests:
		frappe.throw("test sites only")
	if frappe.db.exists("GL Entry", {"company": COMPANY}):
		frappe.throw(f"{COMPANY} has ledger entries")
	chart = frappe.db.exists(COMPANY_CHART, {"company": COMPANY})
	if frappe.db.exists("Company", COMPANY):
		if not chart and not frappe.db.exists(ASSIGNMENT, {"company": COMPANY}) and not frappe.db.exists(
			"Account", {"company": COMPANY, "account_number": ["is", "set"]}):
			return
		frappe.db.delete(COMPANY_CHART, {"company": COMPANY})
		frappe.db.delete(ASSIGNMENT, {"company": COMPANY})
		frappe.delete_doc("Company", COMPANY, force=1, ignore_permissions=True)
	frappe.flags.in_setup_wizard = True
	try:
		frappe.get_doc({"doctype": "Company", "company_name": COMPANY, "abbr": ABBR, "default_currency": "UZS", "country": "Uzbekistan",
		                "chart_of_accounts": "Standard"}).insert(ignore_permissions=True)
	finally:
		frappe.flags.in_setup_wizard = False
	frappe.db.commit()
