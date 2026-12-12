"""A5 measurement harness, v2 (rotation-safe byte counting by inode; CSV-aware audit parser).
v1 (measure.py) is kept unchanged because the first benchmark run was already using it.

A5 measurement harness (temporary twob-a5-bench only; refuses any other container).

    python3 deploy/a5-bench/measure.py <phase> <audit on|off> -- <command ...>
    python3 deploy/a5-bench/measure.py idle on --seconds 600
    python3 deploy/a5-bench/measure.py report

Each phase: set server_audit_logging, snapshot (audit files, global status, container block I/O),
run the command (or wait), sample DB-container CPU every ~2 s, snapshot again, parse the new audit
lines (per user, per operation, truncation), append one JSON line to $A5_OUT.
"""
import collections
import json
import os
import re
import subprocess
import sys
import threading
import time

DB = "twob-a5-bench-db-1"
assert DB.startswith("twob-a5-bench-"), "measurement runs only against the temporary A5 environment"
PWD = os.environ["A5_DB_ROOT_PASSWORD"]
OUT = os.environ.get("A5_OUT", "evidence/sprint-1.3/a5-benchmark.jsonl")
STATUS = ("Com_insert", "Com_update", "Com_delete", "Com_replace", "Com_insert_select", "Com_delete_multi",
          "Com_update_multi", "Com_truncate", "Com_create_table", "Com_alter_table", "Com_drop_table", "Com_commit",
          "Com_rollback", "Com_select", "Connections", "Questions", "Innodb_rows_inserted", "Innodb_rows_updated",
          "Innodb_rows_deleted", "Innodb_data_written", "Innodb_os_log_written")


def sh(*a, inp=None):
	return subprocess.run(a, capture_output=True, text=True, input=inp, check=True).stdout


def sql(q):
	return sh("docker", "exec", "-e", f"MYSQL_PWD={PWD}", DB, "mariadb", "-uroot", "-N", "-B", "-e", q)


def audit_files():
	"""{inode: (size, file name)} of the current and rotated audit files (server_audit.log, .1 ... .N)."""
	out = sh("docker", "exec", DB, "sh", "-c", "stat -c '%i %s %n' /var/lib/mysql/server_audit.log* 2>/dev/null || true")
	return {int(i): (int(sz), n) for i, sz, n in (l.split(" ", 2) for l in out.splitlines() if l.strip())}


def status():
	rows = sql("show global status where variable_name in (%s)" % ",".join(f"'{s}'" for s in STATUS))
	return {k: int(v) for k, v in (r.split("\t") for r in rows.splitlines())}


def block_io():
	s = sh("docker", "stats", "--no-stream", "--format", "{{.BlockIO}}", DB).strip()
	def b(x):
		m = re.match(r"([\d.]+)\s*([kMGT]?B)", x.strip())
		mult = {"B": 1, "kB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12}[m.group(2)]
		return float(m.group(1)) * mult
	r, w = s.split("/")
	return {"read_bytes": b(r), "write_bytes": b(w)}


class CPU(threading.Thread):
	def __init__(self, names):
		super().__init__(daemon=True)
		self.names, self.stop, self.samples = names, threading.Event(), collections.defaultdict(list)

	def run(self):
		while not self.stop.is_set():
			out = sh("docker", "stats", "--no-stream", "--format", "{{.Name}} {{.CPUPerc}}", *self.names)
			for line in out.splitlines():
				n, c = line.split()
				self.samples[n].append(float(c.rstrip("%")))

	def summary(self):
		return {n: {"avg": round(sum(v) / len(v), 1), "max": max(v), "samples": len(v)} for n, v in self.samples.items() if v}


def new_audit_bytes(before, after):
	"""Bytes written between snapshots. Rotation renames a file without changing its inode, so the
	growth of every inode (new inodes count from 0) is exact. Inodes that vanished (oldest rotation
	discarded) are reported separately as lost."""
	written = sum(sz - before.get(i, (0, ""))[0] for i, (sz, _n) in after.items())
	lost = [before[i][1] for i in before if i not in after]
	return written, lost


def new_audit_lines(before, after):
	"""Text written between snapshots, oldest file first (rotated files have higher suffixes)."""
	def order(n):
		return -int(n.rsplit(".", 1)[1]) if n.rsplit(".", 1)[-1].isdigit() else 0
	chunks, rotated = [], any(i not in after or after[i][1] != before[i][1] for i in before)
	for i, (sz, n) in sorted(after.items(), key=lambda kv: order(kv[1][1])):
		start = before.get(i, (0, ""))[0]
		if sz > start:
			chunks.append(sh("docker", "exec", DB, "sh", "-c", f"tail -c +{start + 1} {n} | head -c {sz - start}"))
	return "".join(chunks), rotated


QUERY_LIMIT = int(os.environ.get("A5_QUERY_LIMIT", "1024"))  # server_audit_query_log_limit under measurement


def parse(data):
	"""server_audit CSV: timestamp,serverhost,username,host,connectionid,queryid,operation,database,object,retcode.
	The object (query text) is single-quoted and may itself contain commas and escaped quotes, so the
	first 8 fields are split from the left and the return code from the right."""
	users, ops, kinds, user_bytes = collections.Counter(), collections.Counter(), collections.Counter(), collections.Counter()
	trunc = failed = n = bad = 0
	for line in data.splitlines():
		head = line.split(",", 8)
		if len(head) < 8:
			bad += 1
			continue
		n += 1
		user, op = head[2], head[6]
		users[user] += 1
		ops[op] += 1
		user_bytes[user] += len(line) + 1
		obj, ret = (head[8].rsplit(",", 1) + ["0"])[:2] if len(head) == 9 else ("", "0")
		if ret.strip() not in ("0", ""):
			failed += 1
		if op == "QUERY":
			q = obj.strip()
			q = q[1:-1] if q.startswith("'") and q.endswith("'") else q
			q = q.replace("\\n", " ").replace("\\t", " ").replace("\\r", " ").lstrip("( ").strip()
			kinds[(q.split(None, 1)[0].upper() if q else "?")] += 1
			if len(q) >= QUERY_LIMIT - 2:
				trunc += 1
	return {"lines": n, "unparsed": bad, "failed_statements": failed, "by_user": dict(users.most_common(10)),
	        "bytes_by_user": dict(user_bytes.most_common(10)), "by_operation": dict(ops),
	        "by_statement": dict(kinds.most_common(12)), "truncated_queries": trunc}


def phase(name, audit, cmd=None, seconds=None):
	sql(f"SET GLOBAL server_audit_logging={'ON' if audit == 'on' else 'OFF'}")
	b_files, b_status, b_io = audit_files(), status(), block_io()
	cpu = CPU([DB, "twob-a5-bench-backend-1", "twob-a5-bench-worker-1"])
	cpu.start()
	t = time.monotonic()
	rc = None
	if cmd:
		rc = subprocess.run(cmd).returncode
	else:
		time.sleep(seconds)
	elapsed = time.monotonic() - t
	cpu.stop.set()
	cpu.join()
	a_files, a_status, a_io = audit_files(), status(), block_io()
	data, rotated = new_audit_lines(b_files, a_files)
	written, lost = new_audit_bytes(b_files, a_files)
	row = {"phase": name, "audit": audit, "elapsed_s": round(elapsed, 1), "rc": rc, "harness": "v2",
	       "audit_bytes": written, "rotated": rotated, "rotated_files_lost": lost,
	       "status_delta": {k: a_status[k] - b_status.get(k, 0) for k in a_status},
	       "db_block_io_delta": {k: a_io[k] - b_io[k] for k in a_io}, "cpu": cpu.summary(), "audit": audit,
	       "audit_parse": parse(data) if audit == "on" else None}
	os.makedirs(os.path.dirname(OUT), exist_ok=True)
	with open(OUT, "a") as f:
		f.write(json.dumps(row) + "\n")
	print(json.dumps({k: row[k] for k in ("phase", "audit", "elapsed_s", "rc", "audit_bytes")}))
	return row


if __name__ == "__main__":
	a = sys.argv[1:]
	if a[0] == "idle":
		phase("idle", a[1], seconds=int(a[a.index("--seconds") + 1]))
	else:
		phase(a[0], a[1], cmd=a[a.index("--") + 1:])
