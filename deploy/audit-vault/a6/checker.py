"""A6 external checker (vault side). A successful INSERT in the DB proves nothing about the audit: the
checker only counts a heartbeat when the vault confirms that the matching audit line ARRIVED there.

Every interval:
  1. new seq + random nonce; the vault is told first (/heartbeat/issued)
  2. INSERT INTO twob_audit.heartbeat (seq, digest, sent_at) VALUES (seq, SHA2('<nonce>',256), NOW(6))
     (the table keeps only the digest, so the nonce exists only in the statement text = the audit line)
  3. ask the vault until the line is there: ok (<= A6_HB_OK_S), late, or missing after A6_HB_DEADLINE_S
Also: the DB audit configuration seen from outside (drift), and the head of the application audit chain
(G24: earlier heads must still be in the chain with the same hash; the entry count must never drop).

CLI for tests: checker.py issue-only | chainhead <source> <table>
"""

import json
import os
import secrets
import sqlite3
import sys
import time

import pymysql

from common import Client, env_int, log, now

VAULT = (os.environ.get("A6_VAULT_HOST", "vault"), env_int("A6_VAULT_PORT", 8443))
DBHOST = os.environ.get("A6_DB_HOST", "db")
DBUSER = os.environ.get("A6_CHECKER_DB_USER", "twob_checker")
SECRETS = os.environ.get("A6_CHECKER_SECRETS", "/checker-secrets")
STATE = os.environ.get("A6_CHECKER_STATE", "/checker-data/state.sqlite")
HB_S = env_int("A6_HB_INTERVAL_S", 60)
HB_OK_S = env_int("A6_HB_OK_S", 30)
HB_DEADLINE_S = env_int("A6_HB_DEADLINE_S", 120)
CONFIG_S = env_int("A6_CONFIG_S", 60)
CHAIN_S = env_int("A6_CHAIN_S", 300)
# source=schema.table, comma-separated
CHAIN_SOURCES = dict(x.split("=", 1) for x in filter(None, os.environ.get("A6_CHAIN_SOURCES", "").split(",")))

EXPECTED = {
	"server_audit_logging": "ON",
	"server_audit_events": "CONNECT,QUERY_DCL,QUERY_DDL,QUERY_DML_NO_SELECT",
	"server_audit_excl_users": "",
	"server_audit_incl_users": "",
	"server_audit_query_log_limit": "65535",
	"server_audit_file_path": os.environ.get("A6_EXPECTED_AUDIT_FILE", "/var/log/mysql/server_audit.log"),
	"server_audit_output_type": "file",
	"event_scheduler": "OFF",
	"general_log": "OFF",  # a general log would expose the heartbeat nonce to a DB superuser
}


def vault():
	return Client(*VAULT, name="checker")


def state():
	c = sqlite3.connect(STATE, timeout=30, isolation_level=None)
	c.executescript("""
	create table if not exists counter (k text primary key, v integer);
	insert or ignore into counter values ('seq', 0);
	create table if not exists pending (seq integer primary key, issued_at real, missing_reported integer default 0);
	""")
	return c


def next_seq(c):
	c.execute("begin immediate")
	c.execute("update counter set v=v+1 where k='seq'")
	seq = c.execute("select v from counter where k='seq'").fetchone()[0]
	c.execute("commit")
	return seq


def dbconn():
	with open(f"{SECRETS}/db_password") as f:
		pwd = f.read().strip()
	return pymysql.connect(host=DBHOST, user=DBUSER, password=pwd, autocommit=True, connect_timeout=10)


def heartbeat(c, insert=True):
	seq, nonce = next_seq(c), secrets.token_hex(16)
	vault().call("POST", "/heartbeat/issued", {"seq": seq, "nonce": nonce})
	c.execute("insert into pending (seq, issued_at) values (?,?)", (seq, now()))
	if not insert:
		return seq
	try:
		conn = dbconn()
		with conn.cursor() as cur:
			cur.execute(f"INSERT INTO twob_audit.heartbeat (seq, digest, sent_at) VALUES ({int(seq)}, SHA2('{nonce}', 256), NOW(6))")
		conn.close()
	except Exception as e:  # noqa: BLE001
		c.execute("delete from pending where seq=?", (seq,))
		vault().call("POST", "/heartbeat/result", {"seq": seq, "status": "db_error", "db_rc": str(e)[:200]})
	return seq


def check_pending(c):
	for seq, issued_at, reported in c.execute("select seq, issued_at, missing_reported from pending").fetchall():
		r = vault().call("GET", f"/heartbeat/{seq}")
		age = now() - issued_at
		if r["received"]:
			lat = r["latency"]
			status = "received_after_missing" if reported else ("ok" if lat is not None and lat <= HB_OK_S else "late")
			vault().call("POST", "/heartbeat/result", {"seq": seq, "status": status, "latency": lat, "db_rc": "0"})
			c.execute("delete from pending where seq=?", (seq,))
		elif age > HB_DEADLINE_S and not reported:
			vault().call("POST", "/heartbeat/result", {"seq": seq, "status": "missing", "latency": None, "db_rc": "0",
			                                             "detail": {"age_s": round(age), "meaning": "the DB accepted the "
			                                             "INSERT but its audit line did not reach the vault"}})
			c.execute("delete from pending where seq=?", (seq,))
			c.execute("insert into pending (seq, issued_at, missing_reported) values (?,?,1)", (seq, issued_at))
		elif reported and age > 86400:
			c.execute("delete from pending where seq=?", (seq,))


def config_check():
	conn = dbconn()
	with conn.cursor() as cur:
		names = list(EXPECTED)
		cur.execute("show global variables where Variable_name in ({})".format(",".join(["%s"] * len(names))), names)
		seen = {k: v for k, v in cur.fetchall()}
		cur.execute("select PLUGIN_STATUS, LOAD_OPTION from information_schema.PLUGINS where PLUGIN_NAME='SERVER_AUDIT'")
		plugin = cur.fetchone()
	conn.close()
	problems = []
	for k, want in EXPECTED.items():
		got = seen.get(k)
		if k == "server_audit_events":
			norm = ",".join(sorted(x.strip() for x in (got or "").split(",") if x.strip()))
			if norm != want:
				problems.append(f"{k} is {got!r}, expected {want!r}")
		elif got is None or got.upper() != want.upper():
			problems.append(f"{k} is {got!r}, expected {want!r}")
	if not plugin or plugin[0] != "ACTIVE" or plugin[1] != "FORCE_PLUS_PERMANENT":
		problems.append(f"server_audit plugin state {plugin}, expected ACTIVE / FORCE_PLUS_PERMANENT")
	body = {"ok": not problems, "problems": problems, "observed": seen, "plugin": plugin}
	vault().call("POST", "/config", body)
	return body


def chainhead(source, table):
	known = vault().call("GET", f"/chainheads?source={source}")["heads"]
	conn = dbconn()
	checks = []
	with conn.cursor() as cur:
		if known:
			names = list(known)
			cur.execute(f"select name, entry_hash from {table} where name in ({','.join(['%s'] * len(names))})", names)
			found = dict(cur.fetchall())
			checks = [{"name": n, "expected": h, "found": found.get(n)} for n, h in known.items()]
		cur.execute(f"select name, entry_hash from {table} where entry_hash is not null order by creation desc, name desc limit 1")
		last = cur.fetchone()
		cur.execute(f"select count(name) from {table}")
		entries = cur.fetchone()[0]
	conn.close()
	hd = {"name": last[0] if last else None, "entry_hash": last[1] if last else None, "entries": entries}
	vault().call("POST", "/chainhead", {"source": source, "head": hd, "checks": checks})
	return {"head": hd, "checks": checks}


def main():
	if len(sys.argv) > 1:
		cmd = sys.argv[1]
		if cmd == "issue-only":
			print(json.dumps({"issued_without_insert": heartbeat(state(), insert=False)}))
		elif cmd == "chainhead":
			print(json.dumps(chainhead(sys.argv[2], sys.argv[3]), default=str))
		return
	c = state()
	last = {"hb": 0, "cfg": 0, "chain": 0}
	vault_down_since = None
	log("checker", "started", hb_interval=HB_S, ok=HB_OK_S, deadline=HB_DEADLINE_S, sources=CHAIN_SOURCES)
	while True:
		t = now()
		try:
			if t - last["hb"] >= HB_S:
				last["hb"] = t
				heartbeat(c)
			check_pending(c)
			if t - last["cfg"] >= CONFIG_S:
				last["cfg"] = t
				config_check()
			if t - last["chain"] >= CHAIN_S:
				last["chain"] = t
				for src, table in CHAIN_SOURCES.items():
					chainhead(src, table)
			if vault_down_since:
				vault().call("POST", "/heartbeat/result", {"seq": 0, "status": "vault_unreachable", "detail": {
					"from": vault_down_since, "to": now(), "seconds": round(now() - vault_down_since)}})
				vault_down_since = None
		except Exception as e:  # noqa: BLE001
			if vault_down_since is None and ("Connection refused" in str(e) or "timed out" in str(e)
			                                 or "Name or service" in str(e) or "No route" in str(e)):
				vault_down_since = now()
			log("checker", "error", error=str(e)[:300])
		time.sleep(1)


if __name__ == "__main__":
	main()
