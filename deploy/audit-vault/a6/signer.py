"""A6 checkpoint signer: the external key. Runs in its own container with its own volume; the Ed25519
private key is generated here and never leaves. It assigns the checkpoint sequence, chains checkpoints
(prev = hash of the previous signed checkpoint) and keeps its own append-only copy, so neither the vault
administrator nor a DB superuser can rebuild a consistent history.

  POST /sign            (CN vault)            {heads} -> {seq, body, signature}
  GET  /checkpoints     (vault, checker, ops) ?after=N
  GET  /pubkey          (any client cert)
"""

import json
import os
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from common import b64e, canonical, env_int, log, now, peer_cn, server_context, sha256_hex

DATA = os.environ.get("A6_SIGNER_DATA", "/signer-data")
GENESIS = "0" * 64
LOCK = threading.Lock()


def load_key():
	path = f"{DATA}/signing-key.pem"
	if not os.path.exists(path):
		key = Ed25519PrivateKey.generate()
		fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o400)
		with os.fdopen(fd, "wb") as f:
			f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
			                          serialization.NoEncryption()))
		log("signer", "generated a new signing key")
	with open(path, "rb") as f:
		return serialization.load_pem_private_key(f.read(), None)


KEY = load_key()
PUB = KEY.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
DB = sqlite3.connect(f"{DATA}/checkpoints.sqlite", isolation_level=None, check_same_thread=False)
DB.executescript("""
create table if not exists checkpoints (seq integer primary key, body text, signature text, at real);
create trigger if not exists cp_no_update before update on checkpoints begin select raise(abort, 'append-only'); end;
create trigger if not exists cp_no_delete before delete on checkpoints begin select raise(abort, 'append-only'); end;
""")


class Refused(Exception):
	pass


def sign(heads):
	with LOCK:
		last = DB.execute("select seq, body, signature from checkpoints order by seq desc limit 1").fetchone()
		if last:  # never sign a rolled-back or forked history (e.g. a vault restored from an older backup)
			for stream, old in json.loads(last[1]).get("heads", {}).items():
				new = heads.get(stream)
				if new is None or new["seg_no"] < old["seg_no"]:
					raise Refused(f"head regression on stream {stream}: signed seg {old['seg_no']}, offered "
					              f"{new and new['seg_no']}")
				if new["seg_no"] == old["seg_no"] and new["chain_hash"] != old["chain_hash"]:
					raise Refused(f"fork on stream {stream} at seg {old['seg_no']}")
		seq = (last[0] + 1) if last else 1
		prev = sha256_hex(canonical(json.loads(last[1])), last[2]) if last else GENESIS
		body = {"seq": seq, "at": round(now(), 3), "prev": prev, "heads": heads}
		sig = b64e(KEY.sign(canonical(body)))
		DB.execute("insert into checkpoints values (?,?,?,?)", (seq, json.dumps(body, sort_keys=True), sig, now()))
	return {"seq": seq, "body": body, "signature": sig}


class Handler(BaseHTTPRequestHandler):
	def log_message(self, *a):
		pass

	def _send(self, code, obj):
		data = json.dumps(obj).encode()
		self.send_response(code)
		self.send_header("Content-Type", "application/json")
		self.send_header("Content-Length", str(len(data)))
		self.end_headers()
		self.wfile.write(data)

	def do_POST(self):
		if peer_cn(self.connection) != "vault" or urlparse(self.path).path != "/sign":
			return self._send(403, {"error": "only the vault may request signatures"})
		body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
		try:
			return self._send(200, sign(body.get("heads", {})))
		except Refused as e:
			log("signer", "REFUSED", reason=str(e))
			return self._send(409, {"error": str(e)})

	def do_GET(self):
		u = urlparse(self.path)
		if u.path == "/pubkey":
			return self._send(200, {"ed25519": b64e(PUB)})
		if u.path == "/checkpoints":
			after = int(parse_qs(u.query).get("after", ["0"])[0])
			rows = DB.execute("select seq, body, signature from checkpoints where seq>? order by seq", (after,)).fetchall()
			return self._send(200, {"checkpoints": [{"seq": r[0], "body": json.loads(r[1]), "signature": r[2]} for r in rows]})
		return self._send(404, {"error": "unknown path"})

	def _refuse(self):
		self._send(405, {"error": "append-only"})

	do_PUT = do_PATCH = do_DELETE = _refuse


def main():
	srv = ThreadingHTTPServer(("0.0.0.0", env_int("A6_SIGNER_PORT", 8444)), Handler)
	srv.socket = server_context("signer").wrap_socket(srv.socket, server_side=True)
	log("signer", "listening", pubkey=b64e(PUB))
	srv.serve_forever()


if __name__ == "__main__":
	main()
