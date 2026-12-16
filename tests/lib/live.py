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
	connect: ({ key, sid, site }) => new Promise((ok) => {
		const headers = { Cookie: `sid=${sid}`, Host: "backend:8000", Origin: "http://backend:8000", "X-Frappe-Site-Name": site };
		const s = io(`http://127.0.0.1:9000/${site}`, { extraHeaders: headers, transports: ["websocket"], reconnection: false, forceNew: true });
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
		done = self._do("connect", key=key, sid=session.s.cookies.get("sid"), site=SITE)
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


def in_backend(code, container=BACKEND):
	"""Runs code inside the bench, as a background process of the application does."""
	start = f'import frappe, json\nfrappe.init("{SITE}")\nfrappe.connect()\n'
	out = subprocess.run(["docker", "exec", "-i", "-w", "/home/frappe/frappe-bench/sites", container, "../env/bin/python", "-"],
	                     input=start + code, capture_output=True, text=True, timeout=120)
	assert out.returncode == 0, out.stderr[-2000:]
	return out.stdout.strip()


def publish(*messages):
	"""Each message: the arguments of frappe.publish_realtime."""
	in_backend(f"for m in json.loads({json.dumps(json.dumps(messages))}):\n\tfrappe.publish_realtime(**m)\nfrappe.db.commit()\n")
