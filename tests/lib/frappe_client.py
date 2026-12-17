"""Small Frappe REST client for 2B API-level tests (local dev stack, Host-header routed sites).

Configuration (environment, with dev defaults):
  TWOB_BASE  http://127.0.0.1:8092      TWOB_SITE  dev.localhost
  TWOB_ADMIN_PASSWORD  read from deploy/dev/.env (ADMIN_PASSWORD) if not set
"""
import json
import os
import pathlib

import requests

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _dev_env(key, default=None):
	env = ROOT / "deploy" / "dev" / ".env"
	if env.exists():
		for line in env.read_text().splitlines():
			if line.startswith(f"{key}="):
				return line.split("=", 1)[1].strip()
	return default


BASE = os.environ.get("TWOB_BASE", "http://127.0.0.1:8092")
SITE = os.environ.get("TWOB_SITE", _dev_env("DEV_SITE", "dev.localhost"))
ADMIN_PASSWORD = os.environ.get("TWOB_ADMIN_PASSWORD") or _dev_env("ADMIN_PASSWORD", "admin")


class FrappeError(Exception):
	def __init__(self, status, exc_type, message):
		super().__init__(f"HTTP {status} {exc_type}: {message}")
		self.status, self.exc_type, self.message = status, exc_type, message


class Frappe:
	def __init__(self, user="Administrator", pwd=None, site=SITE, base=BASE):
		self.base, self.site, self.user = base, site, user
		self.s = requests.Session()
		# a new connection for each request: the web server closes one that was idle for 15 seconds, and a
		# request sent at that very moment is lost (evidence/sprint-1.3/g54b-dropped-connection.txt)
		self.s.headers.update({"Host": site, "Accept": "application/json", "Connection": "close"})
		if user:
			self._check(self.s.post(f"{base}/api/method/login",
			                        data={"usr": user, "pwd": pwd or ADMIN_PASSWORD}))

	@classmethod
	def with_token(cls, key, secret, site=SITE, base=BASE):
		f = cls(user=None, site=site, base=base)
		f.s.headers["Authorization"] = f"token {key}:{secret}"
		return f

	def _check(self, r):
		if r.status_code >= 400:
			exc_type, msg = "", r.text[:500]
			try:
				j = r.json()
				exc_type = j.get("exc_type", "")
				if j.get("_server_messages"):
					msg = " | ".join(json.loads(m).get("message", m) for m in json.loads(j["_server_messages"]))
				elif j.get("exception"):
					msg = j["exception"][-500:]
			except ValueError:
				pass
			raise FrappeError(r.status_code, exc_type, msg)
		return r.json() if r.content else {}

	def call(self, method, /, **kw):
		data = {k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in kw.items()}
		return self._check(self.s.post(f"{self.base}/api/method/{method}", json=data)).get("message")

	def get(self, doctype, name):
		return self._check(self.s.get(f"{self.base}/api/resource/{doctype}/{requests.utils.quote(name, safe='')}"))["data"]

	def get_list(self, doctype, filters=None, fields=None, limit=0):
		p = {"filters": json.dumps(filters or []), "fields": json.dumps(fields or ["name"]), "limit_page_length": limit}
		return self._check(self.s.get(f"{self.base}/api/resource/{doctype}", params=p))["data"]

	def exists(self, doctype, filters):
		return bool(self.get_list(doctype, filters, limit=1))

	def insert(self, doc):
		return self._check(self.s.post(f"{self.base}/api/resource/{doc['doctype']}", json=doc))["data"]

	def update(self, doctype, name, values):
		return self._check(self.s.put(f"{self.base}/api/resource/{doctype}/{requests.utils.quote(name, safe='')}",
		                              json=values))["data"]

	def submit(self, doctype, name, **override):
		doc = self.get(doctype, name)
		doc.update(override)
		return self.call("frappe.client.submit", doc=doc)

	def apply_workflow(self, doctype, name, action):
		return self.call("frappe.model.workflow.apply_workflow", doc=self.get(doctype, name), action=action)
