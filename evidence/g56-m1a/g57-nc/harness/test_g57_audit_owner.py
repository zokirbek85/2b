"""G57: the G55 refusal triggers of the audit trail must belong to the site's own database account.

Before G57, audit.protection_gaps() and audit.protect() compared only event, timing and body: a trigger
owned by another account, or by one that does not exist, counted as protection and was never rebound.
These tests play the database owner (superuser) on the throw-away site g56-core-run1 only, and always
put the triggers back under the site's account.
"""
import json
import subprocess

import pytest
from m1a_lib import IMPL, SITE, db_name, python, root_trigger, sql

ACCOUNT = "`_g57nc1`@`172.23.0.7`"  # the site account on g57-nc-db (on g56-core-run1 it is `<db>`@`%`)

LOG = "tabTwoB Approval Log"
REFUSAL = "SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Entries of the 2B audit trail are never changed or deleted'"
HEAD = "from twob_core import audit, readiness\n"
UPDATE = "update `" + LOG + "` set comment = comment where name = '{name}'"
DELETE = "delete from `" + LOG + "` where name = '{name}'"


def triggers():
	return {r["trigger_name"]: {"definer": r["definer"], "created": str(r["created"])} for r in sql(
		"select trigger_name, definer, created from information_schema.triggers where trigger_schema=database() "
		"and event_object_table=%s", LOG)}


def owners():
	return {k: v["definer"] for k, v in triggers().items()}


def g55_gaps():
	return python(HEAD + "print(json.dumps(audit.protection_gaps()))")


def g55_protect():
	return python(HEAD + "audit.protect(); frappe.db.commit(); print(json.dumps(audit.protection_gaps()))")


def me():
	return python("print(json.dumps(frappe.db.sql('select current_user()')[0][0]))")


def attempt(statement):
	"""Change the newest audit entry as the site's own account; returns the error text or 'changed'."""
	return python(f"""
name = frappe.db.sql("select name from `{LOG}` order by creation desc limit 1")[0][0]
try:
    frappe.db.sql({statement!r}.format(name=name)); frappe.db.rollback(); print(json.dumps("changed"))
except Exception as e:
    frappe.db.rollback(); print(json.dumps(str(e)))""")


def log_count():
	return sql(f"select count(*) n from `{LOG}`")[0]["n"]


@pytest.fixture(autouse=True)
def baseline():
	"""Harness only: before every test the superuser binds both triggers, with the 2B body, to the site account,
	so that a test the old code leaves broken does not spoil the next one. Uses neither the old nor the new code."""
	root_trigger("twob_log_no_update", ACCOUNT, "update", LOG, REFUSAL)
	root_trigger("twob_log_no_delete", ACCOUNT, "delete", LOG, REFUSAL)
	yield


@pytest.fixture(autouse=True)
def put_back(baseline):
	yield
	assert g55_protect() == []


def test_g57_01_in_order(record):
	o, account = owners(), me()
	upd, dele = attempt(UPDATE), attempt(DELETE)
	assert g55_gaps() == [] and set(o) == {"twob_log_no_update", "twob_log_no_delete"}
	assert all(d == account for d in o.values())
	assert "never changed or deleted" in upd and "never changed or deleted" in dele
	record(before="site after migrate", operation="read G55 triggers; UPDATE and DELETE of the newest audit entry",
	       expected="no gap; both triggers owned by the site account; both refused by 2B",
	       actual=f"owners {o}; site account {account}; UPDATE -> {upd[:70]}; DELETE -> {dele[:70]}", db_evidence=o)


def test_g57_02_foreign_owner_is_a_gap_and_is_rebound(record):
	root_trigger("twob_log_no_update", "`root`@`localhost`", "update", LOG, REFUSAL)
	before = owners()
	found = g55_gaps()
	refused = attempt(UPDATE)
	after = g55_protect()
	o, account = owners(), me()
	again = attempt(UPDATE)
	assert before["twob_log_no_update"] == "root@localhost"
	assert found == [f"the audit trail trigger twob_log_no_update belongs to root@localhost, not to {account}: run migrate"]
	assert "never changed or deleted" in refused  # an existing foreign owner still refuses
	assert after == [] and o["twob_log_no_update"] == account and "never changed or deleted" in again
	record(before="both triggers owned by the site account",
	       operation="superuser recreates twob_log_no_update with owner root@localhost (same body); gap check; UPDATE; protect()",
	       expected="gap names the foreign owner; UPDATE still refused; protect() rebinds to the site account",
	       actual=f"owners before {before}; gaps {found}; UPDATE -> {refused[:80]}; after protect gaps {after}, owners {o}",
	       db_evidence={"before": before, "after": o})


def test_g57_03_missing_owner_is_reported_and_rebound(record):
	root_trigger("twob_log_no_delete", "'g57_ghost'@'%'", "delete", LOG, REFUSAL)
	n_before = log_count()
	found = g55_gaps()
	err = attempt(DELETE)
	n_after = log_count()
	ready = python(HEAD + "print(json.dumps([p for p in readiness.problems() if 'audit trail' in p]))")
	damage = python(HEAD + "audit.record_damage(); frappe.db.commit()\n"
	                f"print(json.dumps(frappe.db.sql(\"select comment from `{LOG}` where action=%s order by creation desc limit 1\", audit.DAMAGED)[0][0]))")
	after = g55_protect()
	o, account = owners(), me()
	again = attempt(DELETE)
	assert "1449" in err and "never changed or deleted" not in err and n_after == n_before
	assert any("twob_log_no_delete belongs to g57_ghost@%" in g for g in found)
	assert any("belongs to g57_ghost@%" in p for p in ready) and "belongs to g57_ghost@%" in damage
	assert after == [] and o["twob_log_no_delete"] == account and "never changed or deleted" in again
	record(before="both triggers owned by the site account",
	       operation="superuser recreates twob_log_no_delete with an owner that does not exist (as after a restore under "
	                 "another account or a dropped account); DELETE; gap check, readiness, record_damage; protect()",
	       expected="DELETE fails with database error 1449 (row kept, but not the 2B refusal); gap, readiness and a damage "
	                "entry name the missing owner; protect() rebinds; DELETE refused by 2B again",
	       actual=f"DELETE -> {err[:110]}; rows {n_before}->{n_after}; gaps {found}; readiness {ready}; damage entry "
	              f"{damage[:160]}; after protect {after}, owners {o}",
	       db_evidence={"after": o})


def test_g57_04_body_change_is_still_a_gap(record):
	root_trigger("twob_log_no_update", ACCOUNT, "update", LOG, "set new.comment = new.comment")
	found = g55_gaps()
	changed = attempt(UPDATE)
	after = g55_protect()
	assert found == ["the database does not refuse UPDATE of the audit trail (trigger twob_log_no_update): run migrate"]
	assert changed == "changed" and after == []
	record(before="both triggers in order",
	       operation="trigger of the same name and owner whose body does nothing; UPDATE (rolled back); gap check; protect()",
	       expected="reported as not refusing (G55 behaviour unchanged); protect() repairs",
	       actual=f"gaps {found}; UPDATE -> {changed} (rolled back); after {after}")


def test_g57_05_protect_writes_nothing_when_in_order(record):
	before = triggers()
	after_gaps = g55_protect()
	after = triggers()
	assert after_gaps == [] and before == after
	record(before=json.dumps(before), operation="protect() with everything in order", expected="no trigger recreated",
	       actual=json.dumps(after), db_evidence=after)


def test_g57_06_migrate_rebinds(record):
	root_trigger("twob_log_no_update", "`root`@`localhost`", "update", LOG, REFUSAL)
	root_trigger("twob_log_no_delete", "'g57_ghost'@'%'", "delete", LOG, REFUSAL)
	before = owners()
	if IMPL == "new":  # real migrate of the temporary site (it runs the shared, new code)
		out = subprocess.run(["docker", "exec", "twob-dev-backend-1", "bench", "--site", SITE, "migrate"],
		                     capture_output=True, text=True, timeout=1500)
	else:  # migrate would load the shared new code: call what after_migrate calls, setup.policy -> audit.protect, with the old code
		out = subprocess.CompletedProcess([], 0 if python(HEAD + "audit.protect(); frappe.db.commit(); print(json.dumps(1))") == 1 else 1, "", "")
	o, account = owners(), me()
	assert out.returncode == 0, out.stderr[-2000:]
	assert g55_gaps() == [] and set(o.values()) == {account}
	record(before=json.dumps(before), operation="bench migrate (after_migrate -> setup.policy -> audit.protect)",
	       expected="both triggers owned by the site account, no gap", actual=json.dumps(o), db_evidence=o)
