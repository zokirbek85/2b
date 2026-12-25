import sys, json, os, frappe
site = os.environ["SITE"]
frappe.init(site); frappe.connect()
from twob_ledger import archive as P          # proof code, importable from apps/twob_core even when not installed
from twob_core import audit
from twob_core.ledger import archive as A
q = lambda s, *v: frappe.db.sql(s, v)
PW = {n: (v[0], v[1]) for n, v in P.wanted_triggers().items()}
trg = q("select trigger_name, event_object_table, definer from information_schema.triggers where trigger_schema=database() order by trigger_name")
out = {
 "site": site, "account": q("select current_user()")[0][0],
 "installed_apps": frappe.get_installed_apps(),
 "triggers_proof_on_ledgers": sorted(t[0] for t in trg if t[0] in PW and PW[t[0]][0].startswith("tab")),
 "triggers_proof_own_tables": sorted(t[0] for t in trg if t[0] in PW and not PW[t[0]][0].startswith("tab")),
 "triggers_g56_core": sorted(t[0] for t in trg if t[0].startswith("twob_g56")),
 "triggers_g55": sorted(t[0] for t in trg if t[0].startswith("twob_log")),
 "trigger_owners": sorted({t[2] for t in trg}),
 "proof_tables": {t: q(f"select count(*), md5(group_concat(concat_ws('|', {'archive_id, seal_id' if t == 'twob_ledger_seal_row' else 'id'}) order by 1)) from `{t}`")[0] for t in sorted(P.TABLES) if q("select count(*) from information_schema.tables where table_schema=database() and table_name=%s", t)[0][0]},
 "proof_archive_hash": q("select sha2(group_concat(row_hash order by id), 256) from twob_ledger_archive")[0][0],
 "proof_verify": P.verify(),
 "proof_gaps": P.protection_gaps(),
 "g55_gaps": audit.protection_gaps(),
 "g56_core_enabled": A.enabled(),
 "gl": q("select count(*), sum(debit), sum(credit) from `tabGL Entry`")[0],
 "sle": q("select count(*) from `tabStock Ledger Entry`")[0][0],
 "audit": q("select count(*), max(creation) from `tabTwoB Approval Log`")[0],
 "scheduler_enabled": frappe.db.get_single_value("System Settings", "enable_scheduler"),
 "maintenance_mode": frappe.conf.maintenance_mode,
}
frappe.db.rollback()
print(json.dumps(out, default=str, ensure_ascii=False))
