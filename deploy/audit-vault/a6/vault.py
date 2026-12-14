"""A6 audit vault: append-only ingest over mTLS, sealing, checkpoints via the external signer, monitoring.

Clients are identified by their certificate CN:
  shipper-<stream>  may only POST /ingest and /status for its own stream
  checker           heartbeat, configuration and chain-head reports; reads heartbeat receipts
There is no endpoint that changes or deletes anything (PUT/PATCH/DELETE answer 405).
"""

import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import chain
import store
from common import (Client, b64d, category_of, env_int, heartbeat_of, log, now, parse_line, peer_cn,
                    server_context)

DB_PATH = os.environ.get("A6_VAULT_DB", "/vault-data/vault.sqlite")
BUCKET = env_int("A6_BUCKET_BYTES", 32768)
CHECKER_USER = os.environ.get("A6_CHECKER_DB_USER", "twob_checker")
APP_USERS = set(filter(None, os.environ.get("A6_APP_DB_USERS", "").split(",")))
EXPECTED_STREAMS = set(filter(None, os.environ.get("A6_EXPECTED_STREAMS", "dev").split(",")))
SILENCE_S = env_int("A6_SILENCE_S", 120)
GAP_GRACE_S = env_int("A6_GAP_GRACE_S", 30)
LAG_S = env_int("A6_LAG_S", 300)
LAG_BYTES = env_int("A6_LAG_BYTES", 50_000_000)
HB_DEADLINE_S = env_int("A6_HB_DEADLINE_S", 120)
CHECKPOINT_S = env_int("A6_CHECKPOINT_S", 3600)
SIGNER = (os.environ.get("A6_SIGNER_HOST", "signer"), env_int("A6_SIGNER_PORT", 8444))

DB = store.connect(DB_PATH)
LOCK = threading.RLock()


# --------------------------------------------------------------------------- alerts


def alert(kind, key="", severity="high", detail=None):
	with LOCK:
		DB.execute("insert into alerts (at, kind, key, severity, active, detail) values (?,?,?,?,1,?)",
		           (now(), kind, str(key), severity, json.dumps(detail or {}, default=str)))
	log("vault", "ALERT", kind=kind, key=key, severity=severity, detail=detail)


def state(kind, key, active, severity="high", detail=None, ack_is_final=False):
	"""Condition alerts: one row when the condition starts (active=1) and one when it clears (active=0).

	A condition that still holds is raised again after an acknowledgement. `ack_is_final` is only for past
	facts that can never change (one missing heartbeat number): acknowledged once, that key stays closed."""
	with LOCK:
		last = DB.execute("select active, detail from alerts where kind=? and key=? order by id desc limit 1",
		                  (kind, str(key))).fetchone()
		was = bool(last and last[0])
		if active and ack_is_final and last and not was and json.loads(last[1] or "{}").get("acknowledged"):
			return
		if active and not was:
			alert(kind, key, severity, detail)
		elif not active and was:
			DB.execute("insert into alerts (at, kind, key, severity, active, detail) values (?,?,?,?,0,?)",
			           (now(), kind, str(key), "info", json.dumps(detail or {"cleared": True}, default=str)))
			log("vault", "CLEARED", kind=kind, key=key)


# --------------------------------------------------------------------------- ingest


def ingest(stream, batches):
	new = dup = conflicts = nbytes = 0
	results = []
	with LOCK:
		DB.execute("begin immediate")
		try:
			for b in batches:
				kind, fid = b["kind"], b["file_id"]
				if not DB.execute("select 1 from files where stream=? and file_id=?", (stream, fid)).fetchone():
					n = DB.execute("select coalesce(max(order_no),0)+1 from files where stream=?", (stream,)).fetchone()[0]
					DB.execute("insert into files values (?,?,?,?)", (stream, fid, n, now()))
				if kind == "data":
					data, off = b64d(b["data"]), b["offset"]
					nbytes += len(data)
					for raw in data.splitlines(keepends=True):
						r = _ingest_line(stream, fid, off, raw)
						new += r == "new"
						dup += r == "duplicate"
						conflicts += r == "conflict"
						off += len(raw)
				elif kind == "close":
					if not DB.execute("select 1 from closures where stream=? and file_id=?", (stream, fid)).fetchone():
						DB.execute("insert into closures values (?,?,?,?)", (stream, fid, b["final_size"], now()))
				elif kind in ("truncation", "file_lost", "file_replaced"):
					alert(kind, f"{stream}:{fid}", "critical", b.get("info"))
				results.append({"ok": True})
			DB.execute("insert into ingest_log (stream, at, batches, new_lines, duplicate_lines, conflicts, bytes) "
			           "values (?,?,?,?,?,?,?)", (stream, now(), len(batches), new, dup, conflicts, nbytes))
			DB.execute("commit")
		except Exception:
			DB.execute("rollback")
			raise
	if dup:
		alert("duplicate_lines", stream, "info", {"duplicates": dup, "batches": len(batches)})
	if conflicts:
		alert("hash_conflict", stream, "critical", {"conflicting_lines": conflicts})
	with LOCK:
		chain.seal(DB, stream, BUCKET)
	return {"results": results, "new_lines": new, "duplicate_lines": dup, "conflicts": conflicts}


def _ingest_line(stream, fid, off, raw):
	lh = chain.line_hash(stream, fid, off, raw)
	have = DB.execute("select line_hash from lines where stream=? and file_id=? and offset=?", (stream, fid, off)).fetchone()
	if have:
		if have[0] == lh:
			return "duplicate"
		DB.execute("insert into alerts (at, kind, key, severity, active, detail) values (?,?,?,?,1,?)",
		           (now(), "hash_conflict_line", f"{stream}:{fid}:{off}", "critical",
		            json.dumps({"stored": have[0], "received": lh})))
		return "conflict"
	# a line must not start inside an already stored line
	prev = DB.execute("select offset, length from lines where stream=? and file_id=? and offset<? order by offset desc "
	                  "limit 1", (stream, fid, off)).fetchone()
	if prev and prev[0] + prev[1] > off:
		DB.execute("insert into alerts (at, kind, key, severity, active, detail) values (?,?,?,?,1,?)",
		           (now(), "hash_conflict_line", f"{stream}:{fid}:{off}", "critical",
		            json.dumps({"overlaps_line_at": prev[0]})))
		return "conflict"
	p = parse_line(raw)
	DB.execute("insert into lines values (?,?,?,?,?,?,?,?)",
	           (stream, fid, off, len(raw), lh, category_of(p, APP_USERS), p.get("ts", ""), now()))
	DB.execute("insert into line_content values (?,?,?,?)", (stream, fid, off, raw))
	hb = heartbeat_of(p, CHECKER_USER)
	if hb:
		seq, nonce = hb
		issued = DB.execute("select nonce from hb_issued where seq=?", (seq,)).fetchone()
		earlier = DB.execute("select count(*) from hb_received where seq=?", (seq,)).fetchone()[0]
		DB.execute("insert into hb_received (seq, nonce, stream, file_id, offset, line_ts, received_at) values "
		           "(?,?,?,?,?,?,?)", (seq, nonce, stream, fid, off, p["ts"], now()))
		if earlier:
			DB.execute("insert into alerts (at, kind, key, severity, active, detail) values (?,?,?,?,1,?)",
			           (now(), "heartbeat_duplicate", str(seq), "high", json.dumps({"stream": stream, "offset": off})))
		if not issued or issued[0] != nonce:
			DB.execute("insert into alerts (at, kind, key, severity, active, detail) values (?,?,?,?,1,?)",
			           (now(), "heartbeat_unknown", str(seq), "critical",
			            json.dumps({"reason": "seq/nonce was not issued by the checker", "stream": stream})))
	return "new"


# --------------------------------------------------------------------------- background loops


def signer_client():
	return Client(*SIGNER, name="vault")


def checkpoint_once():
	with LOCK:
		hd = chain.heads(DB)
	try:
		cp = signer_client().call("POST", "/sign", {"heads": hd})
		with LOCK:
			if not DB.execute("select 1 from checkpoints where seq=?", (cp["seq"],)).fetchone():
				DB.execute("insert into checkpoints values (?,?,?,?)",
				           (cp["seq"], json.dumps(cp["body"], sort_keys=True), cp["signature"], now()))
		state("checkpoint_failed", "signer", False)
		return cp
	except Exception as e:  # noqa: BLE001
		state("checkpoint_failed", "signer", True, "high", {"error": str(e)})
		return None


def compare_with_signer():
	"""Fetch checkpoints the vault does not hold (e.g. after a restore) and compare heads with the chain."""
	try:
		with LOCK:
			last = DB.execute("select coalesce(max(seq),0) from checkpoints").fetchone()[0]
		cps = signer_client().call("GET", f"/checkpoints?after={last}")["checkpoints"]
	except Exception:  # noqa: BLE001
		return
	behind = []
	with LOCK:
		for cp in cps:
			DB.execute("insert or ignore into checkpoints values (?,?,?,?)",
			           (cp["seq"], json.dumps(cp["body"], sort_keys=True), cp["signature"], now()))
		latest = DB.execute("select seq, body from checkpoints order by seq desc limit 1").fetchone()
		if latest:
			for stream, hd in json.loads(latest["body"]).get("heads", {}).items():
				r = DB.execute("select chain_hash from segments where stream=? and seg_no=?", (stream, hd["seg_no"])).fetchone()
				if r is None:
					behind.append({"stream": stream, "signed_seg_no": hd["seg_no"], "checkpoint": latest["seq"]})
				elif r[0] != hd["chain_hash"]:
					alert("checkpoint_mismatch", f"{latest['seq']}:{stream}", "critical", hd)
	state("vault_behind_checkpoint", "latest", bool(behind), "critical", {"behind": behind})


def monitor_once():
	t = now()
	with LOCK:
		for stream in EXPECTED_STREAMS:
			last = DB.execute("select max(received_at) from lines where stream=?", (stream,)).fetchone()[0]
			state("silence", stream, last is None or t - last > SILENCE_S, "critical",
			      {"last_line_age_s": None if last is None else round(t - last)})
			st = DB.execute("select at, body from status_reports where stream=? order by id desc limit 1", (stream,)).fetchone()
			state("shipper_silent", stream, st is None or t - st["at"] > SILENCE_S, "critical",
			      {"last_status_age_s": None if st is None else round(t - st["at"])})
			if st:
				b = json.loads(st["body"])
				unread = sum(max(0, f["size"] - f["read_offset"]) for f in b.get("files", []))
				lag = b.get("spool_oldest_age_s", 0) > LAG_S or b.get("spool_bytes", 0) + unread > LAG_BYTES
				state("ship_lag", stream, lag, "high", {"spool_bytes": b.get("spool_bytes"), "unread_bytes": unread,
				                                         "spool_oldest_age_s": b.get("spool_oldest_age_s")})
				state("spool_high", stream, b.get("spool_bytes", 0) > LAG_BYTES // 2, "high",
				      {"spool_bytes": b.get("spool_bytes")})
		for f in DB.execute("select stream, file_id, order_no from files").fetchall():
			stream, fid = f["stream"], f["file_id"]
			sealed_to = DB.execute("select max(end_offset) from segments where stream=? and file_id=?", (stream, fid)).fetchone()[0] or 0
			final = DB.execute("select final_size from closures where stream=? and file_id=?", (stream, fid)).fetchone()
			cend = chain.contiguous_end(DB, stream, fid, sealed_to)
			ahead = DB.execute("select min(offset), min(received_at) from lines where stream=? and file_id=? and offset>?",
			                   (stream, fid, cend)).fetchone()
			gap = None
			if ahead[0] is not None and t - ahead[1] > GAP_GRACE_S:
				gap = {"file_id": fid, "missing_from_offset": cend, "next_present_offset": ahead[0]}
			elif final and final[0] > cend and t - DB.execute("select at from closures where stream=? and file_id=?",
			                                                  (stream, fid)).fetchone()[0] > GAP_GRACE_S:
				gap = {"file_id": fid, "missing_from_offset": cend, "closed_at_size": final[0]}
			state("offset_gap", f"{stream}:{fid}", gap is not None, "critical", gap)
		# heartbeat sequence: an issued heartbeat that never arrived while a later one did
		recv = {r[0] for r in DB.execute("select distinct seq from hb_received where received_at>?", (t - 86400,))}
		if recv:
			top = max(recv)
			for seq, issued_at in DB.execute("select seq, issued_at from hb_issued where seq<? and issued_at<? and "
			                                 "issued_at>?", (top, t - HB_DEADLINE_S, t - 86400)).fetchall():
				no_insert = DB.execute("select 1 from hb_results where seq=? and status='db_error'", (seq,)).fetchone()
				state("heartbeat_seq_gap", seq, seq not in recv and not no_insert, "critical",
				      {"missing_seq": seq, "later_seq_received": top}, ack_is_final=True)
		cfg = DB.execute("select at, ok, body from config_reports order by id desc limit 1").fetchone()
		state("checker_silent", "checker", cfg is None or t - cfg["at"] > SILENCE_S, "critical",
		      {"last_config_report_age_s": None if cfg is None else round(t - cfg["at"])})
		if cfg:
			state("config_drift", "db", not cfg["ok"], "critical", json.loads(cfg["body"]))
		for stream in [r[0] for r in DB.execute("select distinct stream from files")]:
			chain.seal(DB, stream, BUCKET)


def loop(fn, every):
	def run():
		while True:
			try:
				fn()
			except Exception as e:  # noqa: BLE001
				log("vault", "loop error", fn=fn.__name__, error=repr(e))
			time.sleep(every)
	threading.Thread(target=run, daemon=True).start()


# --------------------------------------------------------------------------- HTTP


class Handler(BaseHTTPRequestHandler):
	server_version = "a6-vault"

	def log_message(self, *a):
		pass

	def _send(self, code, obj):
		data = json.dumps(obj, default=str).encode()
		self.send_response(code)
		self.send_header("Content-Type", "application/json")
		self.send_header("Content-Length", str(len(data)))
		self.end_headers()
		self.wfile.write(data)

	def _body(self):
		n = int(self.headers.get("Content-Length") or 0)
		return json.loads(self.rfile.read(n) or b"{}")

	def _refuse(self):
		self._send(405, {"error": "the vault is append-only: no update or delete"})

	do_PUT = do_PATCH = do_DELETE = _refuse

	def do_POST(self):
		cn, path = peer_cn(self.connection), urlparse(self.path).path
		try:
			body = self._body()
			if cn.startswith("shipper-") and path in ("/ingest", "/status"):
				stream = cn.removeprefix("shipper-")
				if body.get("stream") != stream:
					return self._send(403, {"error": "certificate is not valid for this stream"})
				if path == "/ingest":
					return self._send(200, ingest(stream, body["batches"]))
				with LOCK:
					DB.execute("insert into status_reports (stream, at, body) values (?,?,?)",
					           (stream, now(), json.dumps(body)))
				return self._send(200, {"ok": True})
			if cn == "checker":
				return self._checker_post(path, body)
			return self._send(403, {"error": f"{cn or 'unknown client'} may not POST {path}"})
		except Exception as e:  # noqa: BLE001
			log("vault", "request error", path=path, error=repr(e))
			return self._send(500, {"error": repr(e)})

	def _checker_post(self, path, body):
		with LOCK:
			if path == "/heartbeat/issued":
				DB.execute("insert or ignore into hb_issued values (?,?,?)", (body["seq"], body["nonce"], now()))
				return self._send(200, {"ok": True})
			if path == "/heartbeat/result":
				DB.execute("insert into hb_results (seq, status, latency, db_rc, detail, at) values (?,?,?,?,?,?)",
				           (body["seq"], body["status"], body.get("latency"), body.get("db_rc"),
				            json.dumps(body.get("detail") or {}), now()))
				if body["status"] != "ok":
					sev = {"late": "high", "received_after_missing": "high"}.get(body["status"], "critical")
					alert(f"heartbeat_{body['status']}", body["seq"], sev, body)
				return self._send(200, {"ok": True})
			if path == "/config":
				DB.execute("insert into config_reports (at, ok, body) values (?,?,?)",
				           (now(), int(bool(body["ok"])), json.dumps(body)))
				return self._send(200, {"ok": True})
			if path == "/chainhead":
				src, hd = body["source"], body["head"]
				for chk in body.get("checks", []):
					if chk["found"] != chk["expected"]:
						alert("app_chain_rewrite", f"{src}:{chk['name']}", "critical", chk)
				prev = DB.execute("select entries from chainheads where source=? order by id desc limit 1", (src,)).fetchone()
				if prev and hd["entries"] < prev[0]:
					alert("app_chain_shrink", src, "critical", {"before": prev[0], "now": hd["entries"]})
				if hd.get("name"):
					DB.execute("insert into chainheads (source, at, name, entry_hash, entries) values (?,?,?,?,?)",
					           (src, now(), hd["name"], hd["entry_hash"], hd["entries"]))
				return self._send(200, {"ok": True})
		return self._send(404, {"error": "unknown path"})

	def do_GET(self):
		cn, u = peer_cn(self.connection), urlparse(self.path)
		if cn != "checker":
			return self._send(403, {"error": "only the checker may read"})
		with LOCK:
			if u.path.startswith("/heartbeat/"):
				seq = int(u.path.rsplit("/", 1)[1])
				r = DB.execute("select received_at, line_ts, stream from hb_received where seq=? order by id limit 1",
				               (seq,)).fetchone()
				iss = DB.execute("select issued_at from hb_issued where seq=?", (seq,)).fetchone()
				return self._send(200, {"seq": seq, "received": bool(r), "received_at": r and r[0],
				                        "latency": (r[0] - iss[0]) if (r and iss) else None})
			if u.path == "/chainheads":
				src = parse_qs(u.query).get("source", [""])[0]
				rows = DB.execute("select name, entry_hash from chainheads where source=? group by name "
				                  "order by min(id) desc limit 50", (src,)).fetchall()
				first = DB.execute("select name, entry_hash from chainheads where source=? order by id limit 1", (src,)).fetchone()
				heads = {r[0]: r[1] for r in rows}
				if first:
					heads[first[0]] = first[1]
				return self._send(200, {"heads": heads})
		return self._send(404, {"error": "unknown path"})


def main():
	loop(monitor_once, 5)
	loop(compare_with_signer, 15)
	loop(checkpoint_once, CHECKPOINT_S)
	srv = ThreadingHTTPServer(("0.0.0.0", env_int("A6_VAULT_PORT", 8443)), Handler)
	srv.socket = server_context("vault").wrap_socket(srv.socket, server_side=True)
	log("vault", "listening", db=DB_PATH, bucket=BUCKET, streams=sorted(EXPECTED_STREAMS))
	srv.serve_forever()


if __name__ == "__main__":
	main()
