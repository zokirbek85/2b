import frappe
frappe.init("hardening-probe.localhost"); frappe.connect(); frappe.set_user("Guest")
V="sysadmin2@policy.test"
l=frappe.get_doc({"doctype":"LDAP Settings","enabled":1,"default_user_type":"System User","default_role":"Desk User","ldap_groups":[]})
try:
    u=l.create_or_update_user({"email":V,"first_name":"sysadmin2","username":"sa2x"},[]); print("LDAP step accepted, login continues as",u.name)
except Exception as e: print("refused",type(e).__name__,e)
frappe.db.rollback()
