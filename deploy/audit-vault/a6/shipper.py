"""A6 shipper (runs next to the DB, reads the audit directory read-only).

- Follows server_audit.log and its rotated files (.1 ... .N) by identity (inode + first line), so a rotation
  never re-sends or skips data. Files under legacy/ are shipped once and closed.
- At-least-once: lines are first written to a local disk spool (same transaction as the read position),
  then sent; spool rows are removed only after the vault acknowledged them. If the vault is down, the spool
  grows and is replayed in order when it is back. The vault removes duplicates by (file, offset).
- Reports truncation, replacement and loss of a file that still had unread data as events.
- `python shipper.py replay` re-reads every file still on disk from the start (recovery after a vault restore).
"""

import glob
import hashlib
import os
import sqlite3
import sys
import threading
import time

from common import Client, b64e, env_int, log, now

STREAM = os.environ.get("A6_STREAM", "dev")
SRC = os.environ.get("A6_SOURCE_DIR", "/audit")
LIVE = os.environ.get("A6_LIVE_NAME", "server_audit.log")
STATE = os.environ.get("A6_STATE", "/shipper-data/state.sqlite")
VAULT = (os.environ.get("A6_VAULT_HOST", "vault"), env_int("A6_VAULT_PORT", 8443))
BATCH = env_int("A6_BATCH_BYTES", 262144)
SEND_MAX = env_int("A6_SEND_MAX_BYTES", 1048576)
SCAN_S = float(os.environ.get("A6_SCAN_S", "1"))
STATUS_S = env_int("A6_STATUS_S", 15)


def db():
	c = sqlite3.connect(STATE, timeout=30, isolation_level=None)
	c.row_factory = sqlite3.Row
	c.execute("pragma journal_mode=wal")
	c.execute("pragma synchronous=full")
	c.executescript("""
	create table if not exists files (file_id text primary key, inode integer, order_no integer, base integer,
	  read_offset integer, closed integer default 0, path text, fingerprint text, last_size integer default 0);
	create table if not exists spool (id integer primary key autoincrement, kind text, file_id text, offset integer,
	  data blob, final_size integer, info text, created real);
	""")
	return c


def candidates():
	"""Paths in shipping order: legacy files, rotated files oldest first, then the live file."""
	out = [(p, True) for p in sorted(glob.glob(f"{SRC}/legacy/*"))]
	rotated = []
	for p in glob.glob(f"{SRC}/{LIVE}.*"):
		suffix = p.rsplit(".", 1)[1]
		if suffix.isdigit():
			rotated.append((int(suffix), p))
	out += [(p, False) for _, p in sorted(rotated, reverse=True)]
	if os.path.exists(f"{SRC}/{LIVE}"):
		out.append((f"{SRC}/{LIVE}", False))
	return out


def first_line(path):
	try:
		with open(path, "rb") as f:
			chunk = f.read(65536)
	except FileNotFoundError:
		return None
	i = chunk.find(b"\n")
	return chunk[: i + 1] if i >= 0 else None


def spool(c, kind, file_id, offset=None, data=b"", final_size=None, info=""):
	c.execute("insert into spool (kind, file_id, offset, data, final_size, info, created) values (?,?,?,?,?,?,?)",
	          (kind, file_id, offset, data, final_size, info, now()))


def scan(c):
	seen = {}
	for path, legacy in candidates():
		try:
			st = os.stat(path)
		except FileNotFoundError:
			continue
		fl = first_line(path)
		fp = hashlib.sha256(fl).hexdigest() if fl is not None else None  # None: empty or no complete line yet
		seen[st.st_ino] = (path, legacy, st.st_size, fp)
	# 1. known open files: moved, truncated, replaced or lost?
	for r in c.execute("select * from files where closed=0 order by order_no").fetchall():
		cur = seen.get(r["inode"])
		if cur is None:
			c.execute("begin immediate")
			if r["read_offset"] < r["last_size"]:
				spool(c, "file_lost", r["file_id"], info=f"unshipped bytes {r['last_size'] - r['read_offset']} "
				      f"(read {r['read_offset']} of {r['last_size']}) {r['path']}")
			spool(c, "close", r["file_id"], final_size=r["read_offset"] - r["base"])
			c.execute("update files set closed=1 where file_id=?", (r["file_id"],))
			c.execute("commit")
			continue
		path, legacy, size, fp = cur
		if size < r["read_offset"] or (fp is not None and r["fingerprint"] is not None and fp != r["fingerprint"]):
			kind = "truncation" if (fp is None or fp == r["fingerprint"]) and size < r["read_offset"] else "file_replaced"
			c.execute("begin immediate")
			spool(c, kind, r["file_id"], info=f"{path}: size {size}, read offset {r['read_offset']}")
			spool(c, "close", r["file_id"], final_size=r["read_offset"] - r["base"])
			c.execute("update files set closed=1 where file_id=?", (r["file_id"],))
			if kind == "truncation":  # keep shipping what is appended after the cut as a derived file
				nid = hashlib.sha256(f"{r['file_id']}|truncated-at|{size}".encode()).hexdigest()[:32]
				_new_file(c, nid, r["inode"], size, path, fp, size)
			c.execute("commit")
			continue
		c.execute("update files set path=?, last_size=?, fingerprint=coalesce(fingerprint, ?) where file_id=?",
		          (path, size, fp, r["file_id"]))
	# 2. new files
	for ino, (path, legacy, size, fp) in seen.items():
		if fp is None:
			continue
		if not c.execute("select 1 from files where inode=? and closed=0", (ino,)).fetchone():
			fid = hashlib.sha256(f"{STREAM}|{ino}|{fp}".encode()).hexdigest()[:32]
			if not c.execute("select 1 from files where file_id=?", (fid,)).fetchone():
				_new_file(c, fid, ino, 0, path, fp, size)
	# 3. read
	for r in c.execute("select * from files where closed=0 order by order_no").fetchall():
		_read(c, r, seen)


def _new_file(c, fid, ino, base, path, fp, size):
	n = c.execute("select coalesce(max(order_no),0)+1 from files").fetchone()[0]
	c.execute("insert into files (file_id, inode, order_no, base, read_offset, closed, path, fingerprint, last_size) "
	          "values (?,?,?,?,?,0,?,?,?)", (fid, ino, n, base, base, path, fp, size))
	log("shipper", "new file", stream=STREAM, file_id=fid, path=path, order=n)


def _read(c, r, seen):
	cur = seen.get(r["inode"])
	if not cur:
		return
	path, legacy, size, _fp = cur
	off = r["read_offset"]
	with open(path, "rb") as f:
		while off < size:
			f.seek(off)
			chunk = f.read(min(BATCH, size - off))
			cut = chunk.rfind(b"\n")
			while cut < 0 and off + len(chunk) < size:  # a line longer than BATCH
				more = f.read(BATCH)
				if not more:
					break
				chunk += more
				cut = chunk.rfind(b"\n")
			if cut < 0:
				break  # incomplete last line: wait for its newline
			data = chunk[: cut + 1]
			c.execute("begin immediate")
			spool(c, "data", r["file_id"], off - r["base"], data)
			c.execute("update files set read_offset=? where file_id=?", (off + len(data), r["file_id"]))
			c.execute("commit")
			off += len(data)
	is_live = os.path.basename(path) == LIVE and not legacy
	if not is_live and off >= size and size == r["last_size"]:
		c.execute("begin immediate")
		spool(c, "close", r["file_id"], final_size=size - r["base"])
		c.execute("update files set closed=1 where file_id=?", (r["file_id"],))
		c.execute("commit")


def sender():
	c, client, backoff = db(), Client(*VAULT, name=f"shipper-{STREAM}"), 1
	while True:
		rows, total = [], 0
		for r in c.execute("select * from spool order by id limit 500"):
			if rows and total + len(r["data"] or b"") > SEND_MAX:
				break
			rows.append(r)
			total += len(r["data"] or b"")
		if not rows:
			time.sleep(0.5)
			continue
		batches = [{"kind": r["kind"], "file_id": r["file_id"], "offset": r["offset"], "data": b64e(r["data"] or b""),
		            "final_size": r["final_size"], "info": r["info"]} for r in rows]
		try:
			client.call("POST", "/ingest", {"stream": STREAM, "batches": batches})
			c.execute(f"delete from spool where id in ({','.join(str(r['id']) for r in rows)})")
			backoff = 1
		except Exception as e:  # noqa: BLE001
			log("shipper", "send failed, kept in spool", error=str(e)[:200], spooled=len(rows))
			time.sleep(backoff)
			backoff = min(backoff * 2, 30)


def status():
	c, client = db(), Client(*VAULT, name=f"shipper-{STREAM}")
	while True:
		try:
			files = []
			for r in c.execute("select * from files where closed=0"):
				try:
					size = os.stat(r["path"]).st_size
				except FileNotFoundError:
					size = r["last_size"]
				files.append({"file_id": r["file_id"], "path": r["path"], "size": size, "read_offset": r["read_offset"]})
			sp = c.execute("select count(*), coalesce(sum(length(data)),0), min(created) from spool").fetchone()
			client.call("POST", "/status", {"stream": STREAM, "files": files, "spool_batches": sp[0],
			                                "spool_bytes": sp[1], "spool_oldest_age_s": round(now() - sp[2]) if sp[2] else 0})
		except Exception as e:  # noqa: BLE001
			log("shipper", "status failed", error=str(e)[:200])
		time.sleep(STATUS_S)


def replay():
	c = db()
	n = 0
	for r in c.execute("select * from files").fetchall():
		if os.path.exists(r["path"] or "") and os.stat(r["path"]).st_ino == r["inode"]:
			c.execute("update files set read_offset=base, closed=0 where file_id=?", (r["file_id"],))
			n += 1
	log("shipper", "replay: files reset to their start", files=n)
	print({"replayed_files": n})


def main():
	if len(sys.argv) > 1 and sys.argv[1] == "replay":
		return replay()
	c = db()
	threading.Thread(target=sender, daemon=True).start()
	threading.Thread(target=status, daemon=True).start()
	log("shipper", "started", stream=STREAM, source=SRC)
	while True:
		try:
			scan(c)
		except Exception as e:  # noqa: BLE001
			log("shipper", "scan error", error=repr(e))
			try:
				c.execute("rollback")
			except Exception:  # noqa: BLE001
				pass
		time.sleep(SCAN_S)


if __name__ == "__main__":
	main()
