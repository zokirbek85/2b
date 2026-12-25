"""Assertion-free observations of cases A-D for one implementation (G57_IMPL=old|new) on g57-nc1."""
import json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import test_g57_audit_owner as T
from m1a_lib import IMPL, root_trigger, python

def damage_count():
    return T.sql("select count(*) n from `tabTwoB Approval Log` where action='Audit Trail Damaged'")[0]["n"]

def base():
    root_trigger("twob_log_no_update", T.ACCOUNT, "update", T.LOG, T.REFUSAL)
    root_trigger("twob_log_no_delete", T.ACCOUNT, "delete", T.LOG, T.REFUSAL)

def case(label, setup, stmt):
    base(); setup()
    o = {"case": label, "impl": IMPL, "owners_before": T.owners()}
    o["gaps"] = T.g55_gaps()
    o["readiness_audit"] = python(T.HEAD + "print(json.dumps([p for p in readiness.problems() if 'audit trail' in p]))")
    d0 = damage_count()
    python(T.HEAD + "audit.record_damage(); frappe.db.commit(); print(json.dumps(1))")
    o["damage_entries_written"] = damage_count() - d0
    n0 = T.log_count(); o["attempt"] = T.attempt(stmt)[:120]; o["rows_kept"] = T.log_count() == n0
    o["protect_then_gaps"] = T.g55_protect()
    o["owners_after_protect"] = T.owners()
    o["attempt_after_protect"] = T.attempt(stmt)[:120]
    return o

cases = [
    ("A correct owner", lambda: None, T.UPDATE),
    ("B foreign owner root@localhost (UPDATE trigger)", lambda: root_trigger("twob_log_no_update", "`root`@`localhost`", "update", T.LOG, T.REFUSAL), T.UPDATE),
    ("C missing owner g57_ghost@% (DELETE trigger)", lambda: root_trigger("twob_log_no_delete", "'g57_ghost'@'%'", "delete", T.LOG, T.REFUSAL), T.DELETE),
    ("D body changed, site owner (UPDATE trigger)", lambda: root_trigger("twob_log_no_update", T.ACCOUNT, "update", T.LOG, "set new.comment = new.comment"), T.UPDATE),
]
out = [case(*c) for c in cases]
base()
print(json.dumps(out, indent=1, ensure_ascii=False))
