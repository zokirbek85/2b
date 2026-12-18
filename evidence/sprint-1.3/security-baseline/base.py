import os, sys, json, frappe
os.chdir("/home/frappe/frappe-bench/sites"); frappe.init(os.environ["SITE"]); frappe.connect()
from twob_core import readiness, audit, live, policy_drift, access
p=lambda k,v: print(f"{k}: {v}")
p("twob_admin_web_access in site config", frappe.conf.get("twob_admin_web_access"))
p("Administrator may use the web (access.admin_web_access)", access.admin_web_access())
p("setup wizard complete", frappe.is_setup_complete())
p("Administrator enabled / roles", (frappe.db.get_value("User","Administrator","enabled"), sorted(frappe.get_roles("Administrator"))[:6], len(frappe.get_roles("Administrator"))))
users=frappe.get_all("User",{"name":["not in",["Administrator","Guest"]]},["name","enabled","user_type"])
p("other accounts", [(u.name,u.enabled,u.user_type) for u in users])
p("accounts outside the 2B policy", access.accounts_outside_policy())
p("audit triggers: protection gaps", audit.protection_gaps() or "none")
e,pr=audit._verify(); p("audit chain", f"{e} entries, {len(pr)} problems")
p("live messages: problems", live.problems())
r=readiness.problems(); p("readiness problems", len(r)); [print("   -",x) for x in r]
f=policy_drift.findings(); p("policy drift findings", len(f)); [print("   -",policy_drift._line(x)) for x in f[:15]]
p("policy drift notes", policy_drift.notes())
p("approval rules", frappe.db.count("TwoB Approval Rule") if frappe.db.exists("DocType","TwoB Approval Rule") else "no doctype")
p("companies", frappe.get_all("Company",pluck="name"))
p("Custom DocPerm rows", frappe.db.count("Custom DocPerm"))
p("Server Script / Client Script / Webhook", (frappe.db.count("Server Script"),frappe.db.count("Client Script"),frappe.db.count("Webhook")))
p("System Settings: allow login using mobile / user name, disable signup", (frappe.db.get_single_value("System Settings","allow_login_using_mobile_number"),frappe.db.get_single_value("System Settings","allow_login_using_user_name"),frappe.db.get_single_value("Website Settings","disable_signup")))
