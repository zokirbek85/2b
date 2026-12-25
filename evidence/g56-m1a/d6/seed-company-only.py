# The company part of the earlier seed script (evidence/g56-m1a/d5/seed-used-on-earlier-sites.py), unchanged.
# Its two last steps are left out on purpose: frappe.flags.in_patch=True and the call of the payroll fixture.
import frappe
frappe.init("d6-run1.localhost"); frappe.connect()
frappe.flags.in_setup_wizard=True
if not frappe.db.exists("Company","2B Second Co"):
    frappe.get_doc({"doctype":"Company","company_name":"2B Second Co","abbr":"TB2","default_currency":"UZS","country":"Uzbekistan","chart_of_accounts":"Standard"}).insert(ignore_permissions=True)
frappe.flags.in_setup_wizard=False
frappe.db.commit()
print("companies:", frappe.get_all("Company", pluck="name"))
