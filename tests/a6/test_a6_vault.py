"""A6: the vault itself. No update/delete through the API, stream binding by certificate, separated
networks and keys, append-only storage, tampering detected against the externally signed checkpoints
(on copies, never on the live vault), retention categories with legal hold, the G24 chain-head check,
and recovery: restore an older vault backup, replay from the source, and the old signatures verify again."""

import json
import time

from a6lib import (CHECKER, SHIP_DEV, SHIP_LAB, SIGNER, VAULT, marker, max_alert_id, needs_a6, root_sql, sh, vctl, vsql,
                   wait_alert, wait_for)

pytestmark = needs_a6

HTTP = ("import http.client,sys,ssl;from common import client_context as cc;"
        "c=http.client.HTTPSConnection('vault',8443,context=cc(sys.argv[1]));"
        "c.request(sys.argv[2],sys.argv[3],body=b'{}');print(c.getresponse().status)")


def test_api_has_no_update_or_delete_and_certificates_are_bound_to_their_stream():
	for method in ("PUT", "DELETE", "PATCH"):
		assert sh("docker", "exec", SHIP_LAB, "python", "-c", HTTP, "shipper-lab", method, "/ingest").stdout.strip() == "405"
	assert sh("docker", "exec", SHIP_LAB, "python", "-c", HTTP, "shipper-lab", "GET", "/heartbeat/1").stdout.strip() == "403"
	out = json.loads(sh("docker", "exec", SHIP_LAB, "python", "labtool.py", "send-as", "dev").stdout)
	assert "403" in out["refused"]
	# a shipper cannot pretend to be the checker
	assert sh("docker", "exec", SHIP_LAB, "python", "-c", HTTP, "shipper-lab", "POST", "/heartbeat/issued").stdout.strip() == "403"


def test_networks_and_keys_are_separated():
	probe = "import socket,sys\ntry:\n socket.create_connection((sys.argv[1],int(sys.argv[2])),3);print('reachable')\nexcept Exception as e:\n print('unreachable')"
	assert sh("docker", "exec", SHIP_DEV, "python", "-c", probe, "signer", "8444").stdout.strip() == "unreachable"
	assert sh("docker", "exec", CHECKER, "python", "-c", probe, "signer", "8444").stdout.strip() == "unreachable"
	assert sh("docker", "exec", VAULT, "python", "-c", probe, "db", "3306").stdout.strip() == "unreachable"
	assert sh("docker", "exec", SHIP_DEV, "python", "-c", probe, "db", "3306").stdout.strip() == "unreachable"
	# the signing key exists only in the signer, read-only for its owner
	assert sh("docker", "exec", SIGNER, "stat", "-c", "%a", "/signer-data/signing-key.pem").stdout.strip() == "400"
	assert sh("docker", "exec", VAULT, "sh", "-c", "ls /vault-data /pki").stdout.find("signing-key") < 0
	# the dev shipper sees only the audit volume, read-only
	assert sh("docker", "exec", SHIP_DEV, "sh", "-c", "touch /audit/x 2>&1 || true").stdout.find("Read-only") >= 0
	assert sh("docker", "exec", SHIP_DEV, "sh", "-c", "ls /audit").stdout.split() == ["legacy", "server_audit.log"] or \
		"ibdata1" not in sh("docker", "exec", SHIP_DEV, "sh", "-c", "ls /audit").stdout


STORE = ("import store,sys\ndb=store.connect('/vault-data/vault.sqlite')\ntry:\n db.execute(sys.argv[1]);print('ALLOWED')\n"
         "except Exception as e:\n print('REFUSED', e)")


def test_vault_storage_is_append_only():
	for sql in ("update lines set category='technical' where rowid=1",
	            "delete from lines where rowid=1",
	            "delete from alerts where id=1",
	            "update segments set chain_hash='x' where seg_no=1",
	            "delete from line_content where rowid=1",  # without a retention purge record
	            "update line_content set content=x'00' where rowid=1"):
		out = sh("docker", "exec", VAULT, "python", "-c", STORE, sql).stdout
		assert out.startswith("REFUSED") and "append-only" in out or "retention purge" in out, (sql, out)


def test_live_vault_verifies_against_the_external_signer():
	res = vctl("verify")
	assert res["ok"], res["problems"][:5]
	assert res["stats"]["checkpoints"] > 0 and res["stats"]["segments"] > 0


TAMPER = r"""
import sqlite3, sys, json
sys.path.insert(0, '/a6')
import chain
from common import sha256_hex
path, level = sys.argv[1], sys.argv[2]
db = sqlite3.connect(path); db.row_factory = sqlite3.Row
for (name,) in db.execute("select name from sqlite_master where type='trigger'").fetchall():
    db.execute(f"drop trigger {name}")
cp = json.loads(db.execute("select body from checkpoints order by seq desc limit 1").fetchone()[0])
signed = cp["heads"]["dev"]["seg_no"]
seg = db.execute("select * from segments where stream='dev' and seg_no=?", (signed,)).fetchone()
ln = db.execute("select l.*, c.content from lines l join line_content c using (stream, file_id, offset) where l.stream='dev' "
                "and l.file_id=? and l.offset>=? and l.offset<? order by l.offset limit 1",
                (seg["file_id"], seg["first_offset"], seg["end_offset"])).fetchone()
new = ln["content"].replace(b",0\n", b",1\n") if ln["content"].endswith(b",0\n") else ln["content"][:-1] + b"X\n"
new = new[:len(ln["content"])].ljust(len(ln["content"]), b" ")
key = (ln["stream"], ln["file_id"], ln["offset"])
db.execute("update line_content set content=? where stream=? and file_id=? and offset=?", (new, *key))
if level in ("rehash", "rebuild"):
    db.execute("update lines set line_hash=? where stream=? and file_id=? and offset=?", (chain.line_hash(*key, new), *key))
if level == "rebuild":  # an attacker with full vault access recomputes every hash after the change
    prev = seg["prev_chain"]
    for s in db.execute("select * from segments where stream='dev' and seg_no>=? order by seg_no", (seg["seg_no"],)).fetchall():
        hs = [r[0] for r in db.execute("select line_hash from lines where stream='dev' and file_id=? and offset>=? and offset<? "
                                        "order by offset", (s["file_id"], s["first_offset"], s["end_offset"]))]
        sh_ = chain.seg_hash("dev", s["file_id"], s["bucket"], s["first_offset"], s["end_offset"], hs)
        ch = sha256_hex(prev, sh_)
        db.execute("update segments set seg_hash=?, prev_chain=?, chain_hash=? where stream='dev' and seg_no=?", (sh_, prev, ch, s["seg_no"]))
        prev = ch
db.commit()
print(json.dumps({"tampered_line": key[2], "segment": signed}))
"""


def _tampered_copy(level):
	path = f"/tmp/tamper-{level}.sqlite"
	vctl("backup", path)
	sh("docker", "exec", VAULT, "python", "-c", TAMPER, path, level)
	try:
		return vctl("verify", "--db", path)
	finally:
		sh("docker", "exec", VAULT, "rm", "-f", path)


def test_tampering_is_detected_at_every_level():
	r = _tampered_copy("content")
	assert not r["ok"] and any(p["problem"] == "line content does not match its hash" for p in r["problems"])
	r = _tampered_copy("rehash")
	assert not r["ok"] and any(p["problem"] == "segment does not match its lines" for p in r["problems"])
	r = _tampered_copy("rebuild")  # internally consistent again: only the external signatures reveal it
	kinds = {p["problem"] for p in r["problems"]}
	assert not r["ok"] and "vault chain differs from a signed checkpoint" in kinds
	assert "segment does not match its lines" not in kinds and "line content does not match its hash" not in kinds


def test_retention_categories_hold_and_purge_on_a_copy():
	path = "/tmp/retention.sqlite"
	vctl("backup", path)
	try:
		r = vctl("retention", "--as-of", "2026-12-31T00:00:00", "--db", path)
		assert r["by_category"] == {}
		r = vctl("retention", "--as-of", "2028-01-15T00:00:00", "--db", path)  # 12-month technical logs expired
		assert r["by_category"].get("technical", {}).get("expired", 0) > 0
		assert "accounting" not in r["by_category"] and "security" not in r["by_category"]
		r = vctl("retention", "--as-of", "2032-01-02T00:00:00", "--db", path)  # 5 years after the reporting year
		assert r["by_category"]["accounting"]["expired"] > 0 and r["by_category"]["security"]["expired"] > 0
		# a legal hold on the whole period keeps everything, also after the retention period
		hold = vctl("hold", "all", "20000101 00:00:00", "20991231 23:59:59", "dispute 2026-01 (test)", "--db", path)["hold"]
		r = vctl("purge", "--as-of", "2032-01-02T00:00:00", "--execute", "--db", path)
		assert r["purged_lines"] == 0
		vctl("release", str(hold), "dispute closed (test)", "--db", path)
		r = vctl("purge", "--as-of", "2028-01-15T00:00:00", "--execute", "--db", path)
		assert r["purged_lines"] > 0
		v = vctl("verify", "--db", path)  # hashes stay: the chain and the signatures still verify
		assert v["ok"], v["problems"][:5]
		assert v["stats"]["purged_lines"] == r["purged_lines"]
	finally:
		sh("docker", "exec", VAULT, "rm", "-f", path)


def test_rewritten_application_chain_is_detected():
	# a new source per run: the vault never forgets the heads of earlier runs, so reusing one name would
	# (correctly) raise app_chain_rewrite as soon as the probe table starts again
	src, table = marker("probe"), "twob_audit.chain_probe"
	root_sql("DELETE FROM twob_audit.chain_probe; INSERT INTO twob_audit.chain_probe VALUES "
	         "('P-1', SHA2('a',256), REPEAT('0',64), NOW(6) - INTERVAL 2 SECOND), "
	         "('P-2', SHA2('b',256), SHA2('a',256), NOW(6) - INTERVAL 1 SECOND)")
	run = lambda: json.loads(sh("docker", "exec", CHECKER, "python", "checker.py", "chainhead", src, table).stdout)
	aid = max_alert_id()
	run()
	root_sql("INSERT INTO twob_audit.chain_probe VALUES ('P-3', SHA2('c',256), SHA2('b',256), NOW(6))")
	r = run()
	assert all(c["found"] == c["expected"] for c in r["checks"])
	assert not [a for a in vsql("select kind from alerts where id>?", aid) if a[0].startswith("app_chain")]
	# a DB superuser rewrites an earlier entry and its hash consistently
	root_sql("UPDATE twob_audit.chain_probe SET entry_hash=SHA2('b-rewritten',256) WHERE name='P-2'")
	run()
	assert wait_alert(aid, "app_chain_rewrite", timeout=10)
	root_sql("DELETE FROM twob_audit.chain_probe WHERE name='P-3'")
	run()
	assert wait_alert(aid, "app_chain_shrink", timeout=10)
	root_sql("DELETE FROM twob_audit.chain_probe")


def test_restore_from_an_older_backup_then_replay_verifies_the_old_signatures():
	vctl("backup", "/vault-data/restore-test.sqlite")
	before = vsql("select max(seg_no) from segments where stream='dev'")[0][0]
	# make the dev stream grow past at least two more sealed segments, and let them be signed
	root_sql("CREATE TABLE IF NOT EXISTS twob_audit.a6_fill (v text)")
	for i in range(30):  # ~3 KB statements (the client strips comments, so the padding is a literal)
		root_sql(f"INSERT INTO twob_audit.a6_fill VALUES ('{i}{'x' * 3000}')")
	root_sql("DROP TABLE twob_audit.a6_fill")
	wait_for(lambda: vsql("select max(seg_no) from segments where stream='dev'")[0][0] >= before + 2, 120, what="new segments")
	signed = lambda: max([json.loads(b[0])["heads"].get("dev", {}).get("seg_no", 0) for b in vsql("select body from checkpoints")] or [0])
	wait_for(lambda: signed() >= before + 2, 120, what="a checkpoint signing the new segments")
	aid = max_alert_id()
	sh("docker", "stop", VAULT)
	sh("docker", "run", "--rm", "--user", "10001", "-v", "twob-audit_vault-data:/d", "twob/a6:local", "sh", "-c",
	   "rm -f /d/vault.sqlite-wal /d/vault.sqlite-shm && mv /d/restore-test.sqlite /d/vault.sqlite")
	sh("docker", "start", VAULT)
	behind = wait_alert(aid, "vault_behind_checkpoint", timeout=90)
	assert behind
	# the signer refuses to sign the rolled-back head, so the restore cannot silently rewrite history
	refused = wait_alert(aid, "checkpoint_failed", timeout=90)
	assert "regression" in refused[0][5]
	sh("docker", "exec", SHIP_DEV, "python", "shipper.py", "replay")
	wait_alert(aid, "vault_behind_checkpoint", timeout=300, active=0)
	res = vctl("verify")
	assert res["ok"], res["problems"][:5]
