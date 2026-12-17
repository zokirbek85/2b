"""G54, fail closed: without the 2B rule, or when a check fails, no live message is sent.

Each test starts a second websocket service with a fault, next to the normal one. b saves an invoice of
company 2; b and ab may open it, a may not. A fault must stop the messages for everybody, and above
all it must not bring back Frappe's own way of sending to all members of a room.
"""
import concurrent.futures
import json
import time

import pytest

import people
from frappe_client import SITE
from live import Live, Service, in_backend, publish
from people import email
from policy_lib import COMPANY2, purchase_invoice, uniq

PI = "Purchase Invoice"
OURS = "/home/frappe/frappe-bench/apps/twob_core/realtime/server.js"
FRAPPES = "/home/frappe/frappe-bench/apps/frappe/socketio.js"
# the file with the rule: cannot be loaded / loads, but fails for every connection
BROKEN = """
const Module = require("node:module"), load = Module._extensions[".js"];
Module._extensions[".js"] = function (module, file) {
	if (file !== REALTIME + "handlers.js") return load(module, file);
	%s
};
"""
CANNOT_LOAD = BROKEN % 'throw new Error("secret-of-company-2");'
CANNOT_SECURE = BROKEN % 'module.exports = Object.assign(() => { throw new Error("secret-of-company-2"); }, { listen() {} });'
# the question to the server fails in the way named by say()
NO_ANSWER = """
const real_fetch = globalThis.fetch;
globalThis.fetch = async (url, options) => {
	if (!String(url).includes("twob_core.live.check")) return real_fetch(url, options);
	const answer = (status, body) => new Response(body, { status, headers: { "Content-Type": "application/json" } });
	switch (globalThis.FAULT) {
		case "server error": return answer(500, '{"exc_type":"secret-of-company-2"}');
		case "module missing": return answer(417, '{"exc_type":"ValidationError"}');
		case "no connection": throw new TypeError("fetch failed secret-of-company-2");
		case "not json": return answer(200, "<html>secret-of-company-2</html>");
		case "empty": return answer(200, "{}");
		case "no user": return answer(200, '{"message":{"documents":[true,true,true],"users":[]}}');
		case "too short": return answer(200, JSON.stringify({ message: { ...(await (await real_fetch(url, options)).json()).message, documents: [] } }));
		case "not a clear yes": return answer(200, JSON.stringify({ message: { ...(await (await real_fetch(url, options)).json()).message, documents: [1, 1, 1] } }));
		case "right not checked": return answer(200, JSON.stringify({ message: { ...(await (await real_fetch(url, options)).json()).message, documents: [false, false, false], faults: 1 } }));
		case "timeout": { const e = new Error("secret-of-company-2"); e.name = "TimeoutError"; throw e; }
		default: return real_fetch(url, options);
	}
};
"""


@pytest.fixture(scope="module")
def p(admin, s, setup):
	out = people.create(admin, s)
	return {k: out[k] for k in ("a", "b", "ab")}


def everything(p, live, name):
	"""All kinds of messages about b's invoice, and one for the whole site."""
	p["b"].update(PI, name, {"remarks": uniq("live")})
	new = purchase_invoice(p["b"], 1000, company=COMPANY2)
	publish({"event": "poe_POS-1", "docname": "POS Opening Entry/POS-1", "message": {"operation": "Closed", "doc": {"doctype": PI, "name": name}}},
	        {"event": "completed_bulk_leave_allocation", "doctype": "Leave Control Panel", "message": {"success": [], "failure": ["EMP-1"]}},
	        {"event": "msgprint", "message": {"message": f"about {name}"}, "user": email("a")})
	live.settle()
	return new


def look(live, name):
	live.look_at("a b ab", PI)
	live.look_at("b ab a", PI, name)


def no_secret(service, *names):
	for word in ("secret-of-company-2", "Invoice", email("a"), email("b"), *names):
		assert word not in service.log, service.log[-1500:]


@pytest.mark.parametrize(("fault", "text"), [(CANNOT_LOAD, "could not be loaded"), (CANNOT_SECURE, "could not be secured")],
                         ids=["cannot load", "cannot secure"])
def test_without_the_rule_nobody_receives_anything(p, fault, text):
	"""The service runs, people connect and open their pages, but nothing is sent."""
	name = purchase_invoice(p["b"], 1000, company=COMPANY2)
	with Service(OURS, fault) as service:
		with service.people(**p) as live:
			look(live, name)
			new = everything(p, live, name)
			for k in p:  # a new connection changes nothing
				live.close(k)
				assert live.connect(k, p[k]) is True
			look(live, name)
			new2 = everything(p, live, name)
			# and written straight to the channel and the rooms of Frappe, as a script without 2B would do
			in_backend(f"""
from frappe.utils.background_jobs import get_redis_connection_without_auth
for room in ("all", "website", "user:{email('a')}", "doctype:{PI}", "doc:{PI}/{name}"):
	get_redis_connection_without_auth().publish("events", json.dumps({{"event": "straight", "message": {{"name": "{name}"}}, "room": room, "namespace": "{SITE}"}}))
""")
			live.settle()
		assert live.received == {"a": [], "b": [], "ab": []}
		status, problems = service.status()
		code, _text = service.health()
	assert problems, status
	if fault is CANNOT_LOAD:
		assert not status["rule"] and code == 1 and "could not load the 2B rule" in " ".join(problems)
	else:
		assert status["failures"][SITE]["count"] >= 6
	assert text in service.log
	no_secret(service, name, new, new2)


@pytest.mark.parametrize("fault", ["", CANNOT_LOAD, CANNOT_SECURE], ids=["rule works", "cannot load", "cannot secure"])
def test_frappes_own_service_hears_nothing(p, fault):
	"""Somebody starts Frappe's service as before. Without the rule it used to send everything to everybody."""
	name = purchase_invoice(p["b"], 1000, company=COMPANY2)
	with Service(FRAPPES, fault) as service:
		with service.people(**p) as live:
			look(live, name)
			new = everything(p, live, name)
		seen = {k: [m for m in live.received[k] if m[0] != "doc_viewers"] for k in p}
		if fault:
			assert seen == {"a": [], "b": [], "ab": []}
		else:
			assert not live.about("a", new) and live.of("b", "list_update", new)
		status, problems = service.status()
		assert service.health()[0] == 1
	assert not live.about("a", name) or live.about("a", name) == [["msgprint", {"message": f"about {name}"}]]
	assert problems, status


FAULTS = ["server error", "module missing", "no connection", "not json", "empty", "no user", "too short", "not a clear yes", "right not checked", "timeout"]


def test_without_a_usable_answer_nothing_is_sent(p):
	"""Also while many changes are made at the same time, after a new connection, and from the queue worker. When
	the server answers again, the messages are back without a restart."""
	name = purchase_invoice(p["b"], 1000, company=COMPANY2)
	with Service(OURS, NO_ANSWER) as service:
		with service.people(**p) as live:
			look(live, name)
			good = everything(p, live, name)
			assert live.of("b", "list_update", good) and live.of("ab", "list_update", good) and live.of("b", "doc_update", name)
			assert not live.about("a", good)
			for fault in FAULTS:
				service.say(fault)
				before = {k: len(v) for k, v in live.received.items()}
				new = everything(p, live, name)
				later = {k: v[before[k]:] for k, v in live.received.items()}
				told = [m for v in later.values() for m in v if new in json.dumps(m) or name in json.dumps(m) and m[0] != "msgprint"]
				assert not told, (fault, told)
				if fault not in ("too short", "not a clear yes", "right not checked"):
					assert later == {"a": [], "b": [], "ab": []}, (fault, later)
			service.say("server error")
			for k in p:
				live.close(k)
				live.connect(k, p[k])
			look(live, name)
			before = {k: len(v) for k, v in live.received.items()}
			with concurrent.futures.ThreadPoolExecutor(4) as pool:
				made = list(pool.map(lambda _i: purchase_invoice(p["b"], 1000, company=COMPANY2), range(8)))
			in_backend(f'frappe.set_user("{email("b")}")\nfrappe.enqueue("frappe.client.set_value", doctype="{PI}", name="{name}", '
			           f'fieldname="remarks", value="{uniq("job")}")\nfrappe.db.commit()\n')
			live.settle(quiet=4)
			assert {k: len(v) for k, v in live.received.items()} == before
			service.say("")
			time.sleep(0.5)
			back = purchase_invoice(p["b"], 1000, company=COMPANY2)
			live.settle()
			assert live.of("b", "list_update", back) and live.of("ab", "list_update", back) and not live.about("a", back)
			assert not live.about("b", *made) and not live.about("ab", *made)  # held back for good, not sent later
		status, problems = service.status()
	fault = status["failures"][SITE]
	assert fault["count"] > len(FAULTS) and "live messages failed" in " ".join(problems), (status, problems)
	for reason in ("could not check the rights", "did not answer in time", "no usable answer", "the right to a document could not be checked"):
		assert reason in service.log
	no_secret(service, name, good, back)


def test_rooms_without_a_rule_stay_silent(p):
	"""A message to a room that has no rule is not sent, even if people are in it: whoever has a document open is in
	its room of viewers. Frappe's names of rooms lead nowhere, and a message without a room (all sites) either."""
	name = purchase_invoice(p["b"], 1000, company=COMPANY2)
	word = uniq("room")
	with Live(**p) as live:
		look(live, name)
		rooms = [f"open_doc:{PI}/{name}", f"twob:open_doc:{PI}/{name}", f"twob:doc:{PI}/{name}", f"twob:user:{email('b')}", "website", "twob:all", word, ""]
		in_backend(f"""
from frappe.utils.background_jobs import get_redis_connection_without_auth
for channel in ("events", "twob:events"):
	for room in json.loads('{json.dumps(rooms)}'):
		get_redis_connection_without_auth().publish(channel, json.dumps({{"event": "{word}", "message": {{"text": "x"}}, "room": room, "namespace": "{SITE}"}}))
""")
		publish({"event": f"{word}-ok", "message": {"text": "x"}, "user": email("b")})  # the way itself works
		live.settle()
		assert [m[0] for m in live.about("b", word)] == [f"{word}-ok"]
		assert not live.about("a", word) and not live.about("ab", word)


def test_the_normal_service_is_in_force(p, s, admin):
	"""The service the site really uses: signal, readiness, health and the own channel in web, worker and console."""
	own = Service(OURS)
	own.key = "twob:live:status"
	status, _problems = own.status()
	assert status["guarded"] and status["rule"] and own.health()[0] == 0, status
	words = ("websocket", "2B rule", "Frappe's own service")
	assert not [x for x in s["sysadmin"].call("twob_core.readiness.report")["problems"] if any(w in x for w in words)]
	heard = in_backend("""
import threading, time
from frappe.utils.background_jobs import get_redis_connection_without_auth
sub = get_redis_connection_without_auth().pubsub(); sub.subscribe("events", "twob:events")
frappe.enqueue("frappe.publish_progress", percent=5, title="from-a-job")
frappe.publish_realtime("from-the-console", user="nobody@x.test")
end, got = time.time() + 8, {}
while time.time() < end and len(got) < 2:
	m = sub.get_message(timeout=1)
	if m and m["type"] == "message":
		for word in ("from-a-job", "from-the-console"):
			if word in m["data"].decode(): got[word] = m["channel"].decode()
print(json.dumps(got))
""")
	assert json.loads(heard.splitlines()[-1]) == {"from-a-job": "twob:events", "from-the-console": "twob:events"}, heard


def test_a_stopped_or_outdated_service_is_not_ready(p):
	out = json.loads(in_backend("""
from twob_core import live
good = live.read_status()
cases = {"none": {}, "rule": {**good, "rule": False}, "guarded": {**good, "guarded": False}, "version": {**good, "version": "x"}, "good": {**good, "failures": {}}}
print(json.dumps({k: live.problems(v) for k, v in cases.items()}))
""").splitlines()[-1])
	assert out.pop("good") == []
	assert all(out.values()), out
