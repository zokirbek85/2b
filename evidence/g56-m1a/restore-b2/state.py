import sys, json, frappe
frappe.init('g56-restore2.localhost'); frappe.connect()
from twob_core import audit, readiness
from twob_core.ledger import archive as A
me = frappe.db.sql("select current_user()")[0][0]
own = frappe.db.sql("select definer, count(*) from information_schema.triggers where trigger_schema=database() and (trigger_name like 'twob_g56%%' or trigger_name like 'twob_log%%') group by definer")
v = A.verify()
out = {"site_account": me, "trigger_owners": {d: n for d, n in own},
       "g55_gaps": audit.protection_gaps(), "g56_gaps": A.protection_gaps(),
       "verify_ok": v.get("ok"), "verify_problems": v.get("problems"),
       "readiness_audit_or_archive": [p for p in readiness.problems() if "audit trail" in p or "archive" in p.lower() or "trigger" in p]}
frappe.db.rollback()
print(json.dumps(out, default=str, ensure_ascii=False))
