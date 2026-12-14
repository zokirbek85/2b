"""A6: heartbeat end to end, and blinding of the DB audit that only the external check can see.

The DB accepts every heartbeat INSERT in these tests (proved by the row in twob_audit.heartbeat); the
alert comes from the vault NOT receiving the audit line. This is the case the PO named: changing
server_audit_events hides the heartbeat from the audit while the DB statement itself succeeds."""

import json
import time

from a6lib import (CHECKER, D21_EVENTS, max_alert_id, max_hb_result_id, needs_a6, restore_d21, root_sql, sh, vctl, vsql,
                   wait_alert, wait_hb_ok)

pytestmark = needs_a6


def test_heartbeat_is_confirmed_by_the_vault_not_by_the_db():
	r = wait_hb_ok(max_hb_result_id(), timeout=90)
	seq, latency = r[0][1], r[0][2]
	assert latency is not None and latency < 15
	got = vsql("select seq, nonce, stream from hb_received where seq=?", seq)
	issued = vsql("select nonce from hb_issued where seq=?", seq)
	assert got and got[0][1] == issued[0][0] and got[0][2] == "dev"
	# the DB keeps only the digest; the nonce exists only in the audit line
	row = root_sql(f"SELECT digest = SHA2('{issued[0][0]}', 256) FROM twob_audit.heartbeat WHERE seq={seq}").stdout.strip()
	assert row == "1"


def _blind_and_expect(blind_sql, drift_word):
	aid, hid = max_alert_id(), max_hb_result_id()
	root_sql(blind_sql)
	try:
		missing = wait_alert(aid, "heartbeat_missing", timeout=150)
		seq = int(missing[0][2])
		# the DB accepted that heartbeat: the statement succeeded, only the audit line never arrived
		assert root_sql(f"SELECT COUNT(*) FROM twob_audit.heartbeat WHERE seq={seq}").stdout.strip() == "1"
		drift = wait_alert(aid, "config_drift", timeout=60)
		assert drift_word in json.dumps(json.loads(drift[0][5]))
	finally:
		restore_d21()
	wait_hb_ok(max_hb_result_id(), timeout=120)
	wait_alert(aid, "config_drift", timeout=90, active=0)
	return seq


def test_events_change_is_detected_by_the_missing_heartbeat():
	_blind_and_expect("SET GLOBAL server_audit_events='CONNECT'", "server_audit_events")


def test_audit_switched_off_is_detected():
	_blind_and_expect("SET GLOBAL server_audit_logging=OFF", "server_audit_logging")


def test_audit_redirected_to_another_file_is_detected():
	_blind_and_expect("SET GLOBAL server_audit_file_path='/var/log/mysql/elsewhere.log'", "server_audit_file_path")


def test_checker_db_user_excluded_is_detected():
	_blind_and_expect("SET GLOBAL server_audit_excl_users='twob_checker'", "server_audit_excl_users")


def test_late_heartbeat_when_shipping_is_delayed():
	aid = max_alert_id()
	sh("docker", "pause", "twob-audit-shipper-dev-1")
	try:
		import time
		time.sleep(45)  # > heartbeat interval (20 s) + OK limit (15 s), < missing deadline (60 s)
	finally:
		sh("docker", "unpause", "twob-audit-shipper-dev-1")
	late = wait_alert(aid, "heartbeat_late", timeout=120)
	assert json.loads(late[0][5])["latency"] > 15


def test_issued_but_never_written_heartbeat_is_a_sequence_gap():
	aid = max_alert_id()
	seq = json.loads(sh("docker", "exec", CHECKER, "python", "checker.py", "issue-only").stdout)["issued_without_insert"]
	gap = wait_alert(aid, "heartbeat_seq_gap", timeout=180)
	assert any(int(g[2]) == seq for g in gap)
	missing = wait_alert(aid, "heartbeat_missing", timeout=60)
	assert any(int(m[2]) == seq for m in missing)
	assert D21_EVENTS  # configuration untouched in this test

	# after an acknowledgement this number stays closed (the monitor runs every 5 s) ...
	latest = lambda q: vsql("select active, detail from alerts where kind='heartbeat_seq_gap' and key=? order by id desc limit 1", str(q))[0]
	vctl("ack", "heartbeat_seq_gap", str(seq), "a6-test", "issued without an insert on purpose")
	time.sleep(20)
	active, detail = latest(seq)
	assert active == 0 and json.loads(detail)["acknowledged"] is True
	# ... but a new missing number is still reported
	aid = max_alert_id()
	seq2 = json.loads(sh("docker", "exec", CHECKER, "python", "checker.py", "issue-only").stdout)["issued_without_insert"]
	assert any(int(g[2]) == seq2 for g in wait_alert(aid, "heartbeat_seq_gap", timeout=180))
