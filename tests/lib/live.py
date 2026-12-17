"""People connected to the websocket service at the same time, and what each of them received (G54)."""
import json
import subprocess
import time

from frappe_client import SITE
from policy_lib import BACKEND

WEBSOCKET = BACKEND.replace("backend", "websocket")
NODE = """
const { io } = require("/home/frappe/frappe-bench/apps/frappe/node_modules/socket.io-client");
const sockets = {}, received = {}, ended = {};
const say = (value) => console.log(JSON.stringify(value));
const ops = {
	connect: ({ key, sid, site, port }) => new Promise((ok) => {
		const headers = { Cookie: `sid=${sid}`, Host: "backend:8000", Origin: "http://backend:8000", "X-Frappe-Site-Name": site };
		const s = io(`http://127.0.0.1:${port}/${site}`, { extraHeaders: headers, transports: ["websocket"], reconnection: false, forceNew: true });
		sockets[key] = s; received[key] ??= []; ended[key] = null;
		s.onAny((event, data) => received[key].push([event, data]));
		s.on("disconnect", (reason) => (ended[key] = reason));
		s.on("connect", () => ok(true)); s.on("connect_error", (err) => ok(err.message));
	}),
	emit: ({ key, args }) => { sockets[key].emit(...args); return true; },
	close: ({ key }) => { sockets[key].close(); return true; },
	received: () => ({ received, ended }),
};
let last = Promise.resolve();
require("node:readline").createInterface({ input: process.stdin }).on("line", (line) => {
	const { op, ...args } = JSON.parse(line);
	last = last.then(() => ops[op](args)).then(say);
}).on("close", () => process.exit(0));
"""


class Live:
	"""with Live(a=session, ...) as live: live.emit("a", "doctype_subscribe", "Item"); ...; live.settle()"""

	port = 9000

	def __init__(self, **sessions):
		self.sessions = sessions
		self.received, self.ended = {}, {}

	def __enter__(self):
		self.node = subprocess.Popen(["docker", "exec", "-i", WEBSOCKET, "node", "-e", NODE], text=True,
		                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
		for key, session in self.sessions.items():
			assert self.connect(key, session) is True, key
		return self

	def __exit__(self, *_error):
		self.node.stdin.close()
		self.node.wait(timeout=20)
		self.node.stdout.close()
		self.node.stderr.close()

	def _do(self, op, **args):
		self.node.stdin.write(json.dumps({"op": op, **args}) + "\n")
		self.node.stdin.flush()
		line = self.node.stdout.readline()
		assert line, self.node.stderr.read()[-1500:]
		return json.loads(line)

	def connect(self, key, session):
		done = self._do("connect", key=key, sid=session.s.cookies.get("sid"), site=SITE, port=self.port)
		time.sleep(0.3)
		return done

	def emit(self, keys, *command):
		for key in keys.split():
			self._do("emit", key=key, args=command)

	def look_at(self, keys, doctype, name=None):
		"""What the browser does for an open list, or an open document."""
		for command in [("doctype_subscribe", doctype)] if name is None else [("doc_subscribe", doctype, name), ("doc_open", doctype, name)]:
			self.emit(keys, *command)
		time.sleep(1.2)

	def close(self, key):
		self._do("close", key=key)

	def settle(self, quiet=1.5, timeout=25):
		"""Waits until nothing new arrives."""
		end, before, since = time.time() + timeout, None, time.time()
		while time.time() < end and time.time() - since < quiet:
			time.sleep(0.25)
			now = self._do("received")
			if now != before:
				before, since = now, time.time()
		self.received, self.ended = before["received"], before["ended"]

	def of(self, key, event, name=None):
		return [d for e, d in self.received[key] if e == event and (name is None or name in json.dumps(d))]

	def about(self, key, *words):
		"""Every message that has one of the words anywhere, also in the name of the event."""
		return [m for m in self.received[key] if any(w in json.dumps(m, ensure_ascii=False) for w in words)]


class Service:
	"""A second websocket service next to the normal one, with a fault built in. `before` runs before the
	service is loaded. The line sent with say() is available to it as globalThis.FAULT."""

	def __init__(self, start, before="", port=9100):
		self.port, self.key = port, f"twob:live:test:{port}"
		self.code = f"""
globalThis.FAULT = "";
const REALTIME = "/home/frappe/frappe-bench/apps/twob_core/realtime/";
require("node:readline").createInterface({{ input: process.stdin }}).on("line", (l) => {{ globalThis.FAULT = l; }}).on("close", () => process.exit(0));
{before}
require("{start}");
"""

	def __enter__(self):
		self.node = subprocess.Popen(["docker", "exec", "-i", "-e", f"FRAPPE_SOCKETIO_PORT={self.port}", "-e", f"TWOB_LIVE_STATUS_KEY={self.key}",
		                              WEBSOCKET, "node", "-e", self.code], text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
		self.before = []
		for line in self.node.stdout:
			if "listening" in line:
				break
			self.before.append(line)
		else:
			raise AssertionError("".join(self.before)[-1500:])
		time.sleep(1)
		return self

	def say(self, fault):
		self.node.stdin.write(fault + "\n")
		self.node.stdin.flush()
		time.sleep(0.2)

	def people(self, **sessions):
		live = Live(**sessions)
		live.port = self.port
		return live

	def status(self):
		"""The signal of this service and what the site makes of it."""
		time.sleep(6)
		out = in_backend(f"""
from frappe.utils.background_jobs import get_redis_connection_without_auth
from twob_core import live
status = json.loads(get_redis_connection_without_auth().get("{self.key}") or b"{{}}")
print(json.dumps([status, live.problems(status)]))
""")
		return json.loads(out.splitlines()[-1])

	def health(self):
		r = subprocess.run(["docker", "exec", "-e", f"TWOB_LIVE_STATUS_KEY={self.key}", WEBSOCKET, "node",
		                    "/home/frappe/frappe-bench/apps/twob_core/realtime/health.js"], capture_output=True, text=True, timeout=30)
		return r.returncode, r.stdout.strip()

	def __exit__(self, *_error):
		self.node.stdin.close()
		self.log = "".join(self.before) + self.node.stdout.read()
		self.node.wait(timeout=20)
		self.node.stdout.close()


def in_backend(code, container=BACKEND):
	"""Runs code inside the bench, as a background process of the application does."""
	start = f'''import frappe, json
frappe.init("{SITE}")
frappe.connect()
for f in frappe.get_hooks("before_job"):
	if f.startswith("twob_core."):
		frappe.call(f)
'''
	out = subprocess.run(["docker", "exec", "-i", "-w", "/home/frappe/frappe-bench/sites", container, "../env/bin/python", "-"],
	                     input=start + code, capture_output=True, text=True, timeout=120)
	assert out.returncode == 0, out.stderr[-2000:]
	return out.stdout.strip()


def publish(*messages):
	"""Each message: the arguments of frappe.publish_realtime."""
	in_backend(f"for m in json.loads({json.dumps(json.dumps(messages))}):\n\tfrappe.publish_realtime(**m)\nfrappe.db.commit()\n")
