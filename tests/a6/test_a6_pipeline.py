"""A6: shipping pipeline. Vault outage (queue + replay without loss), rotation, duplicates, conflicting
content, sequence (offset) gaps, truncation and forged heartbeat lines. File-level attacks run on the
`lab` stream so the dev audit file itself is never damaged."""

import json
import time

from a6lib import (SHIP_DEV, SHIP_LAB, content_count, lab, lab_line, marker, max_alert_id, max_hb_result_id, needs_a6,
                   root_sql, sh, vsql, wait_alert, wait_for, wait_hb_ok)

pytestmark = needs_a6


def spool_rows(container):
	code = "import sqlite3;print(sqlite3.connect('/shipper-data/state.sqlite').execute('select count(*) from spool').fetchone()[0])"
	return int(sh("docker", "exec", container, "python", "-c", code).stdout)


def labtool(*args):
	return json.loads(sh("docker", "exec", SHIP_LAB, "python", "labtool.py", *args).stdout)


def test_vault_outage_is_queued_and_replayed_without_loss():
	marks = [marker("a6out") for _ in range(15)]
	hid = max_hb_result_id()
	sh("docker", "stop", "twob-audit-vault-1")
	try:
		for m in marks:  # DB activity while the vault is down (root DDL is always audited)
			root_sql(f"CREATE TABLE twob_audit.{m} (i int); DROP TABLE twob_audit.{m}")
		wait_for(lambda: spool_rows(SHIP_DEV) > 0, 60, what="lines queued in the shipper spool")
		time.sleep(35)  # heartbeats keep running against the DB while the vault is down
		queued = spool_rows(SHIP_DEV)
	finally:
		sh("docker", "start", "twob-audit-vault-1")
	assert queued > 0
	wait_for(lambda: all(content_count(m) >= 2 for m in marks), 120, what="every queued line in the vault")
	wait_for(lambda: spool_rows(SHIP_DEV) == 0, 60, what="an empty spool")
	assert vsql("select count(*) from hb_results where status='vault_unreachable' and id>?", hid)[0][0] >= 1
	open_gaps = [a for a in vsql("select kind, key, active from alerts where id in (select max(id) from alerts "
	                             "where kind='offset_gap' group by key)") if a[2] == 1 and a[1].startswith("dev:")]
	assert open_gaps == []
	wait_hb_ok(max_hb_result_id(), timeout=120)


def _lab_write(n, tag):
	lines = "".join(lab_line(f"INSERT INTO t VALUES ({i}) /* {tag} */", conn=i) + "\n" for i in range(n))
	sh("docker", "exec", "-i", SHIP_LAB, "sh", "-c", "cat >> /audit/server_audit.log", input=lines)


def test_rotation_closes_the_old_file_and_seals_it():
	tag = marker("rot")
	_lab_write(30, tag)
	wait_for(lambda: content_count(tag, "lab") == 30, 60, what="30 lab lines")
	fid = vsql("select file_id from line_content where stream='lab' and cast(content as text) like ? limit 1", f"%{tag}%")[0][0]
	lab("mv /audit/server_audit.log /audit/server_audit.log.1")
	tag2 = marker("rot2")
	_lab_write(5, tag2)
	wait_for(lambda: vsql("select final_size from closures where stream='lab' and file_id=?", fid), 60, what="closure")
	wait_for(lambda: vsql("select count(*) from segments where stream='lab' and file_id=?", fid)[0][0] >= 1, 60,
	         what="the rotated file sealed")
	wait_for(lambda: content_count(tag2, "lab") == 5, 60, what="lines of the new file")


def test_replay_resends_everything_but_duplicates_are_only_counted():
	before = vsql("select count(*) from lines where stream='lab'")[0][0]
	aid = max_alert_id()
	sh("docker", "exec", SHIP_LAB, "python", "shipper.py", "replay")
	dup = wait_alert(aid, "duplicate_lines", timeout=60)
	assert json.loads(dup[0][5])["duplicates"] > 0
	time.sleep(3)
	assert vsql("select count(*) from lines where stream='lab'")[0][0] == before


def test_different_content_for_a_stored_offset_is_refused():
	fid, off, content = vsql("select file_id, offset, cast(content as text) from line_content where stream='lab' "
	                         "order by rowid desc limit 1")[0]
	aid = max_alert_id()
	r = labtool("send", fid, str(off), lab_line("DELETE FROM evidence /* forged */"))
	assert r["conflicts"] == 1 and r["new_lines"] == 0
	assert alerts_kinds(aid) >= {"hash_conflict", "hash_conflict_line"}
	assert vsql("select cast(content as text) from line_content where stream='lab' and file_id=? and offset=?", fid, off)[0][0] == content


def alerts_kinds(aid):
	return {r[0] for r in vsql("select kind from alerts where id>?", aid)}


def test_missing_offsets_are_a_gap_until_filled():
	fid = marker("gapfile")
	a, b, c = (lab_line(f"INSERT INTO g VALUES ({i})") + "\n" for i in (1, 2, 3))
	aid = max_alert_id()
	labtool("send", fid, "0", a.rstrip("\n"))
	labtool("send", fid, str(len(a) + len(b)), c.rstrip("\n"))  # b is missing
	gap = wait_alert(aid, "offset_gap", timeout=90)
	assert json.loads(gap[0][5])["missing_from_offset"] == len(a)
	labtool("send", fid, str(len(a)), b.rstrip("\n"))
	wait_alert(aid, "offset_gap", timeout=60, active=0)
	labtool("close", fid, str(len(a) + len(b) + len(c)))


def test_truncation_is_reported_and_later_lines_still_shipped():
	tag = marker("trunc")
	_lab_write(10, tag)
	wait_for(lambda: content_count(tag, "lab") == 10, 60, what="lines before truncation")
	aid = max_alert_id()
	lab(": > /audit/server_audit.log")
	time.sleep(3)
	tag2 = marker("after")
	_lab_write(3, tag2)
	wait_alert(aid, "truncation", timeout=60)
	wait_for(lambda: content_count(tag2, "lab") == 3, 60, what="lines written after the truncation")


def test_forged_heartbeat_lines_are_flagged():
	seq, raw = vsql("select r.seq, cast(c.content as text) from hb_received r join line_content c using (stream, file_id, offset) "
	                "where r.stream='dev' order by r.id desc limit 1")[0]
	aid = max_alert_id()
	fid = marker("forge")
	labtool("send", fid, "0", raw.rstrip("\n"))  # a copy of a real heartbeat line: same seq twice
	assert wait_alert(aid, "heartbeat_duplicate", timeout=30)[0][2] == str(seq)
	fake = raw.split("VALUES")[0] + "VALUES (999999, SHA2(\\'" + "ab" * 16 + "\\', 256), NOW(6))',0"
	labtool("send", fid, str(len(raw.encode())), fake)
	assert wait_alert(aid, "heartbeat_unknown", timeout=30)
	labtool("close", fid, str(len(raw.encode()) + len(fake.encode()) + 1))
