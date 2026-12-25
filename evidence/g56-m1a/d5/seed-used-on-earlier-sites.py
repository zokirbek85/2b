# Seed script of the earlier clean sites, recovered verbatim from the session transcript. Written first on 2026-12-15
# (04:19 UTC) and written again with identical content as scratchpad/g55/seed.py on 2026-12-18 04:11 UTC, the $G/seed.py that
# evidence/sprint-1.3/security-baseline/new.sh and the clean-site runs of 12-18 (n1-run2, g55-run9, ui-run1) ran in the console
# with the site name replaced. The scratch original was cleared by a reboot. Note line 'frappe.flags.in_patch=True'.
import frappe
frappe.init("g45-test.localhost"); frappe.connect()
frappe.flags.in_setup_wizard=True
if not frappe.db.exists("Company","2B Second Co"):
    frappe.get_doc({"doctype":"Company","company_name":"2B Second Co","abbr":"TB2","default_currency":"UZS","country":"Uzbekistan","chart_of_accounts":"Standard"}).insert(ignore_permissions=True)
frappe.flags.in_setup_wizard=False
frappe.flags.in_patch=True   # master data of the throw-away site, as an installation would load it
from twob_core.tests.payroll_setup import ensure_payroll_masters
print(ensure_payroll_masters())
frappe.db.commit()
