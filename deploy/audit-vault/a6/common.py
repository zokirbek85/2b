"""A6 shared helpers: hashing, audit-line parsing, retention categories, mTLS, small JSON HTTP client."""

import base64
import hashlib
import http.client
import json
import os
import re
import ssl
import time

PKI = os.environ.get("A6_PKI", "/pki")


def env_int(name, default):
	return int(os.environ.get(name, default))


def now() -> float:
	return time.time()


def sha256_hex(*parts) -> str:
	h = hashlib.sha256()
	for p in parts:
		h.update(p if isinstance(p, bytes) else str(p).encode())
		h.update(b"\x1f")
	return h.hexdigest()


def canonical(obj) -> bytes:
	return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def b64e(b: bytes) -> str:
	return base64.b64encode(b).decode()


def b64d(s: str) -> bytes:
	return base64.b64decode(s.encode())


# --------------------------------------------------------------------------- server_audit lines
# CSV: timestamp,serverhost,username,host,connectionid,queryid,operation,database,object,retcode


def parse_line(raw: bytes) -> dict:
	s = raw.decode("utf-8", "replace").rstrip("\n")
	head = s.split(",", 8)
	if len(head) < 9:
		return {"ok": False}
	obj, _, retcode = head[8].rpartition(",")
	return {"ok": True, "ts": head[0], "user": head[2], "op": head[6], "db": head[7], "object": obj,
	        "retcode": retcode.strip()}


HEARTBEAT_RE = re.compile(r"twob_audit\.heartbeat\b.*?VALUES\s*\(\s*(\d+)\s*,\s*SHA2\(\s*\\?'([0-9a-f]{16,64})\\?'", re.I)


def heartbeat_of(parsed: dict, checker_user: str):
	"""(seq, nonce) if this is a successful heartbeat INSERT by the checker account."""
	if not parsed.get("ok") or parsed["user"] != checker_user or parsed["op"] != "QUERY" or parsed["retcode"] != "0":
		return None
	m = HEARTBEAT_RE.search(parsed["object"])
	return (int(m.group(1)), m.group(2)) if m else None


# --------------------------------------------------------------------------- retention categories (PO, A6 decision)
# Default 5 years ("accounting"); administrator/security events 5 years; technical diagnostics 12 months.
RETENTION_DAYS = {"accounting": 5 * 366, "security": 5 * 366, "technical": 366}  # summary only; rules below


def retention_until(category: str, line_ts: str, received_at: float) -> float:
	"""Initial A6 policy (PO decision D23; final table after legal and accounting review):
	accounting and security: kept until 31 December of the event year + 5 years ("at least 5 years after
	the reporting year", 3538 Nizom band 26, as cited by the PO); technical: 12 months after the event.
	The event time is the audit timestamp; the receive time is used only if the line has none."""
	import datetime as _dt
	try:
		ev = _dt.datetime.strptime(line_ts[:17], "%Y%m%d %H:%M:%S").replace(tzinfo=_dt.timezone.utc)
	except (ValueError, TypeError):
		ev = _dt.datetime.fromtimestamp(received_at, _dt.timezone.utc)
	if category == "technical":
		return (ev + _dt.timedelta(days=365)).timestamp() if not (ev.month == 2 and ev.day == 29) else \
			ev.replace(year=ev.year + 1, day=28).timestamp()
	return _dt.datetime(ev.year + 5, 12, 31, 23, 59, 59, tzinfo=_dt.timezone.utc).timestamp()
TECHNICAL_TABLES = (
	"tabScheduled Job Log", "tabError Log", "tabSessions", "__global_search", "__UserSettings", "tabRoute History",
	"tabEmail Queue", "tabEmail Queue Recipient", "tabPrepared Report", "tabSuccess Action", "tabNotification Log",
	"tabScheduled Job Type", "tabSystem Health Report", "tabRQ Job", "tabRecorder", "tabWebsite Route Redirect",
	"twob_audit`.`heartbeat", "twob_audit.heartbeat",
)
DDL_DCL_RE = re.compile(r"^'?\s*(create|alter|drop|truncate|rename|grant|revoke|set\s+global|set\s+password|install|uninstall|flush)\b", re.I)


def category_of(parsed: dict, app_users: set) -> str:
	if not parsed.get("ok"):
		return "security"  # unparseable lines are kept as long as security events
	user, op, obj = parsed["user"], parsed["op"], parsed["object"]
	technical_user = user in app_users or user in ("healthcheck",)
	if op in ("CONNECT", "DISCONNECT"):
		return "technical" if technical_user else "security"
	if op != "QUERY":
		return "security"  # FAILED_CONNECT, CHANGEUSER, ...
	if not technical_user:
		return "security"  # any statement by root, maintenance or unknown accounts
	if DDL_DCL_RE.search(obj):
		return "security"
	if any(f"`{t}`" in obj or f" {t} " in obj for t in TECHNICAL_TABLES):
		return "technical"
	return "accounting"  # default: 5 years


# --------------------------------------------------------------------------- mTLS


def server_context(name: str) -> ssl.SSLContext:
	ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
	ctx.minimum_version = ssl.TLSVersion.TLSv1_2
	ctx.load_cert_chain(f"{PKI}/{name}.crt", f"{PKI}/{name}.key")
	ctx.load_verify_locations(f"{PKI}/ca.crt")
	ctx.verify_mode = ssl.CERT_REQUIRED
	return ctx


def client_context(name: str) -> ssl.SSLContext:
	ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
	ctx.minimum_version = ssl.TLSVersion.TLSv1_2
	ctx.load_cert_chain(f"{PKI}/{name}.crt", f"{PKI}/{name}.key")
	ctx.load_verify_locations(f"{PKI}/ca.crt")
	return ctx


def peer_cn(sock) -> str:
	cert = sock.getpeercert() or {}
	for rdn in cert.get("subject", ()):
		for k, v in rdn:
			if k == "commonName":
				return v
	return ""


class Client:
	def __init__(self, host, port, name, timeout=15):
		self.host, self.port, self.timeout = host, port, timeout
		self.ctx = client_context(name)

	def call(self, method, path, body=None):
		conn = http.client.HTTPSConnection(self.host, self.port, context=self.ctx, timeout=self.timeout)
		try:
			data = canonical(body) if body is not None else None
			conn.request(method, path, body=data, headers={"Content-Type": "application/json"})
			r = conn.getresponse()
			payload = r.read()
			out = json.loads(payload) if payload else {}
			if r.status >= 400:
				raise RuntimeError(f"{method} {path} -> HTTP {r.status}: {out}")
			return out
		finally:
			conn.close()


def log(component, msg, **kw):
	print(json.dumps({"t": round(now(), 3), "c": component, "msg": msg, **kw}, default=str), flush=True)
