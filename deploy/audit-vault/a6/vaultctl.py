"""A6 vault operations (run inside the vault container). Prints JSON.

  verify [--db PATH]                 full verification against the external signer
  summary                            streams, lines, segments, checkpoints, heartbeats
  alerts [--since ID] [--kind K]     alert log
  hb [--last N]                      heartbeat results
  backup PATH                        consistent online copy of the vault database
  retention --as-of ISO              what a purge would remove, per category
  purge --as-of ISO --execute        remove expired line CONTENT (hashes stay; holds respected)
  hold CATEGORY FROM_TS TO_TS REASON | release HOLD_ID REASON
Timestamps for holds are audit-line timestamps ("YYYYMMDD HH:MM:SS"); CATEGORY may be "all".
"""

import argparse
import base64
import datetime
import json
import os
import sqlite3

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

import chain
import store
from common import RETENTION_DAYS, Client, env_int, now, retention_until

DB_PATH = os.environ.get("A6_VAULT_DB", "/vault-data/vault.sqlite")
PIN = os.environ.get("A6_SIGNER_PIN", "/vault-data/signer.pub")
BUCKET = env_int("A6_BUCKET_BYTES", 32768)


def signer():
	return Client(os.environ.get("A6_SIGNER_HOST", "signer"), env_int("A6_SIGNER_PORT", 8444), name="vault")


def pubkey():
	current = signer().call("GET", "/pubkey")["ed25519"]
	if not os.path.exists(PIN):
		with open(PIN, "w") as f:
			f.write(current)
	pinned = open(PIN).read().strip()
	return pinned, current


def cmd_verify(a):
	db = store.connect(a.db) if a.db == DB_PATH else _ro(a.db)
	pinned, current = pubkey()
	key = Ed25519PublicKey.from_public_bytes(base64.b64decode(pinned))

	def ok(data, sig):
		try:
			key.verify(base64.b64decode(sig), data)
			return True
		except Exception:  # noqa: BLE001
			return False

	cps = signer().call("GET", "/checkpoints?after=0")["checkpoints"]
	res = chain.verify(db, cps, ok, BUCKET)
	if pinned != current:
		res["ok"] = False
		res["problems"].insert(0, {"problem": "the signer presents a different key than the pinned one"})
	return res


def _ro(path):
	db = sqlite3.connect(path)
	db.row_factory = sqlite3.Row
	return db


def cmd_summary(a):
	db = store.connect(DB_PATH)
	out = {"streams": {}}
	for (s,) in db.execute("select distinct stream from files"):
		h = chain.head(db, s)
		p = chain.pointer(db, s)
		out["streams"][s] = {
			"files": db.execute("select count(*) from files where stream=?", (s,)).fetchone()[0],
			"lines": db.execute("select count(*) from lines where stream=?", (s,)).fetchone()[0],
			"bytes": db.execute("select coalesce(sum(length),0) from lines where stream=?", (s,)).fetchone()[0],
			"segments": h["seg_no"] if h else 0,
			"unsealed_lines": db.execute("select count(*) from lines l where stream=? and not exists (select 1 from "
			                             "segments g where g.stream=l.stream and g.file_id=l.file_id and "
			                             "l.offset>=g.first_offset and l.offset<g.end_offset)", (s,)).fetchone()[0],
			"seal_pointer": {"file_id": p[0]["file_id"], "offset": p[1]} if p else None,
			"categories": dict(db.execute("select category, count(*) from lines where stream=? group by category", (s,)).fetchall()),
		}
	out["checkpoints"] = db.execute("select count(*), max(seq) from checkpoints").fetchone()[:]
	out["heartbeats"] = dict(db.execute("select status, count(*) from hb_results group by status").fetchall())
	out["heartbeats_received"] = db.execute("select count(distinct seq) from hb_received").fetchone()[0]
	out["open_alerts"] = open_alerts(db)
	return out


def open_alerts(db):
	rows = db.execute("select kind, key, active, severity, max(id) as id from alerts group by kind, key").fetchall()
	cond = {"silence", "shipper_silent", "ship_lag", "spool_high", "offset_gap", "config_drift", "checker_silent",
	        "checkpoint_failed", "vault_behind_checkpoint", "heartbeat_seq_gap"}
	return [dict(r) for r in rows if r["kind"] in cond and r["active"]]


def cmd_alerts(a):
	db = store.connect(DB_PATH)
	q, args = "select * from alerts where id>?", [a.since]
	if a.kind:
		q += " and kind=?"
		args.append(a.kind)
	return [dict(r) | {"detail": json.loads(r["detail"])} for r in db.execute(q + " order by id", args)]


def cmd_hb(a):
	db = store.connect(DB_PATH)
	return [dict(r) for r in db.execute("select * from hb_results order by id desc limit ?", (a.last,))]


def cmd_backup(a):
	db = store.connect(DB_PATH)
	dst = sqlite3.connect(a.path)
	db.backup(dst)
	dst.close()
	return {"backup": a.path, "bytes": os.path.getsize(a.path)}


def _as_of(s):
	return datetime.datetime.fromisoformat(s).replace(tzinfo=datetime.timezone.utc).timestamp()


def _candidates(db, as_of):
	holds = db.execute("select h.* from holds h where not exists (select 1 from hold_releases r where r.hold_id=h.id)").fetchall()
	out = []
	for r in db.execute("select l.stream, l.file_id, l.offset, l.line_ts, l.category, l.received_at from lines l "
	                    "join line_content c using (stream, file_id, offset) where exists (select 1 from segments g "
	                    "where g.stream=l.stream and g.file_id=l.file_id and l.offset>=g.first_offset and "
	                    "l.offset<g.end_offset)"):
		if retention_until(r["category"], r["line_ts"], r["received_at"]) >= as_of:
			continue
		held = any(h["category"] in ("all", r["category"]) and h["from_ts"] <= r["line_ts"] <= h["to_ts"] for h in holds)
		out.append((dict(r), held))
	return out


def cmd_retention(a):
	db = store.connect(a.db or DB_PATH)
	c = _candidates(db, _as_of(a.as_of))
	summary = {}
	for r, held in c:
		k = summary.setdefault(r["category"], {"expired": 0, "held": 0})
		k["held" if held else "expired"] += 1
	return {"as_of": a.as_of, "retention_days": RETENTION_DAYS, "by_category": summary}


def cmd_purge(a):
	db = store.connect(a.db or DB_PATH)
	as_of = _as_of(a.as_of)
	c = [r for r, held in _candidates(db, as_of) if not held]
	if not a.execute:
		return {"dry_run": True, "would_purge": len(c)}
	db.execute("begin immediate")
	run = db.execute("insert into purge_runs (at, as_of, lines, detail) values (?,?,?,?)",
	                 (now(), as_of, len(c), json.dumps({"retention_days": RETENTION_DAYS}))).lastrowid
	for r in c:
		db.execute("insert into purged values (?,?,?,?,?)", (r["stream"], r["file_id"], r["offset"], now(), run))
		db.execute("delete from line_content where stream=? and file_id=? and offset=?", (r["stream"], r["file_id"], r["offset"]))
	db.execute("commit")
	return {"purged_lines": len(c), "run": run}


def cmd_hold(a):
	db = store.connect(a.db or DB_PATH)
	i = db.execute("insert into holds (category, from_ts, to_ts, reason, created_at) values (?,?,?,?,?)",
	               (a.category, a.from_ts, a.to_ts, a.reason, now())).lastrowid
	return {"hold": i}


def cmd_release(a):
	db = store.connect(a.db or DB_PATH)
	db.execute("insert into hold_releases values (?,?,?)", (a.hold_id, now(), a.reason))
	return {"released": a.hold_id}


def cmd_ack(a):
	"""Close an open condition alert after investigation. Append-only: the alert stays, an 'acknowledged'
	row with the operator's reason is added."""
	db = store.connect(DB_PATH)
	last = db.execute("select active from alerts where kind=? and key=? order by id desc limit 1", (a.kind, a.key)).fetchone()
	if not last or not last[0]:
		return {"error": "no open alert with this kind and key"}
	db.execute("insert into alerts (at, kind, key, severity, active, detail) values (?,?,?,?,0,?)",
	           (now(), a.kind, a.key, "info", json.dumps({"acknowledged": True, "by": a.by, "reason": a.reason})))
	return {"acknowledged": [a.kind, a.key]}


def main():
	p = argparse.ArgumentParser()
	sp = p.add_subparsers(dest="cmd", required=True)
	v = sp.add_parser("verify")
	v.add_argument("--db", default=DB_PATH)
	sp.add_parser("summary")
	al = sp.add_parser("alerts")
	al.add_argument("--since", type=int, default=0)
	al.add_argument("--kind")
	h = sp.add_parser("hb")
	h.add_argument("--last", type=int, default=20)
	b = sp.add_parser("backup")
	b.add_argument("path")
	for name in ("retention", "purge"):
		r = sp.add_parser(name)
		r.add_argument("--as-of", required=True)
		r.add_argument("--db")
		if name == "purge":
			r.add_argument("--execute", action="store_true")
	ho = sp.add_parser("hold")
	for x in ("category", "from_ts", "to_ts", "reason"):
		ho.add_argument(x)
	ho.add_argument("--db")
	re_ = sp.add_parser("release")
	re_.add_argument("hold_id", type=int)
	re_.add_argument("reason")
	re_.add_argument("--db")
	ak = sp.add_parser("ack")
	for x in ("kind", "key", "by", "reason"):
		ak.add_argument(x)
	a = p.parse_args()
	print(json.dumps(globals()[f"cmd_{a.cmd}"](a), default=str, indent=1))


if __name__ == "__main__":
	main()
