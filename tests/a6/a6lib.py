"""Helpers for the A6 integration tests (local twob-audit project + dev DB). They run only with TWOB_A6=1
because several tests deliberately blind the dev DB audit for a minute (and restore it)."""

import json
import os
import subprocess
import time
import uuid

import pytest

VAULT = "twob-audit-vault-1"
SHIP_DEV = "twob-audit-shipper-dev-1"
SHIP_LAB = "twob-audit-shipper-lab-1"
CHECKER = "twob-audit-checker-1"
SIGNER = "twob-audit-signer-1"
DB = os.environ.get("TWOB_DB_CONTAINER", "twob-dev-db-1")
D21_EVENTS = "CONNECT,QUERY_DDL,QUERY_DML_NO_SELECT,QUERY_DCL"
AUDIT_FILE = "/var/log/mysql/server_audit.log"

needs_a6 = pytest.mark.skipif(os.environ.get("TWOB_A6") != "1", reason="set TWOB_A6=1 (A6 tests change the dev DB audit briefly)")


def sh(*cmd, check=True, timeout=600, input=None):
	r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=input)
	if check and r.returncode != 0:
		raise AssertionError(f"{cmd}: rc={r.returncode}\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}")
	return r


def vctl(*args, timeout=600):
	return json.loads(sh("docker", "exec", VAULT, "python", "vaultctl.py", *args, timeout=timeout).stdout)


def vsql(sql, *params):
	"""Read-only query on the live vault database (inside the vault container)."""
	code = ("import sqlite3,json,sys;c=sqlite3.connect('file:/vault-data/vault.sqlite?mode=ro',uri=True);"
	        "print(json.dumps(c.execute(sys.argv[1],json.loads(sys.argv[2])).fetchall(),default=str))")
	return json.loads(sh("docker", "exec", VAULT, "python", "-c", code, sql, json.dumps(params)).stdout)


def root_sql(sql, check=True):
	return sh("docker", "exec", DB, "sh", "-c", 'mariadb -uroot -p"$MYSQL_ROOT_PASSWORD" -N -e "$0"', sql, check=check)


def max_alert_id():
	return vsql("select coalesce(max(id),0) from alerts")[0][0]


def alerts_since(aid, kind=None):
	rows = vsql("select id, kind, key, severity, active, detail from alerts where id>? order by id", aid)
	return [r for r in rows if kind is None or r[1] == kind]


def wait_for(fn, timeout, every=2, what="condition"):
	end = time.time() + timeout
	last = None
	while time.time() < end:
		last = fn()
		if last:
			return last
		time.sleep(every)
	raise AssertionError(f"timed out after {timeout}s waiting for {what}; last={last!r}")


def wait_alert(aid, kind, timeout=150, active=1):
	return wait_for(lambda: [a for a in alerts_since(aid, kind) if a[4] == active], timeout, what=f"alert {kind}")


def wait_hb_ok(after_id=0, timeout=120):
	return wait_for(lambda: vsql("select id, seq, latency from hb_results where status='ok' and id>? order by id desc", after_id),
	                timeout, what="an OK heartbeat")


def max_hb_result_id():
	return vsql("select coalesce(max(id),0) from hb_results")[0][0]


def marker(prefix="a6"):
	return f"{prefix}_{uuid.uuid4().hex[:12]}"


def content_count(text, stream="dev"):
	return vsql("select count(*) from line_content where stream=? and cast(content as text) like ?", stream, f"%{text}%")[0][0]


def lab(cmd):
	return sh("docker", "exec", SHIP_LAB, "sh", "-c", cmd)


def lab_line(text, conn=1):
	return f"20261212 12:00:00,lab,labuser,localhost,{conn},1,QUERY,labdb,'{text}',0"


def restore_d21():
	root_sql(f"SET GLOBAL server_audit_events='{D21_EVENTS}'; SET GLOBAL server_audit_logging=ON; "
	         f"SET GLOBAL server_audit_excl_users=''; SET GLOBAL server_audit_file_path='{AUDIT_FILE}'")
