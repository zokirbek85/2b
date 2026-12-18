"""G54: a live message about a document goes only to active people who may open that document.

Before the fix everybody who had a list open received the type and number of every changed document,
also of other companies. Frappe also sends some messages to all employees of the site: the result of
a bulk salary assignment, a complete POS closing entry, the number of a bank import. All people below
are connected at the same time; what they receive is recorded in the browser's place.
"""
import concurrent.futures
import json
import subprocess
import time

import pytest
import requests

import people
from frappe_client import SITE, Frappe
from live import WEBSOCKET, Live, in_backend, publish
from people import email
from policy_lib import COMPANY, COMPANY2, DOMAIN, PWD, access_change, bench_execute, own_password, purchase_invoice, uniq

PI = "Purchase Invoice"
CHECK = "api/method/twob_core.live.check"


@pytest.fixture(scope="module")
def p(admin, s, setup):
	return people.create(admin, s)


@pytest.fixture
def guest_of_two(s):
	"""A new accountant of both companies, for tests that take something away."""
	mail = f"{uniq('g54')}@{DOMAIN}".lower()
	s["sysadmin"].insert({"doctype": "User", "email": mail, "first_name": "Live", "send_welcome_email": 0, "new_password": PWD,
	                      "user_type": "System User"})
	access_change(s["sysadmin"], s["sysadmin2"], mail, add_roles=["2B Accountant"],
	              add_permissions=[{"allow": "Company", "for_value": c} for c in (COMPANY, COMPANY2)])
	own_password(mail)
	return Frappe(user=mail, pwd=PWD)


def company_sides(p, *more):
	return {k: p[k] for k in ("a", "b", "ab", *more)}


# --------------------------------------------------------------------------- lists

@pytest.mark.parametrize(("author", "company", "receivers"), [("a", COMPANY, "a ab"), ("b", COMPANY2, "b ab")])
def test_a_saved_document_is_announced_only_to_its_readers(p, author, company, receivers):
	"""Scenarios 1, 2, 3, 11: the other company receives nothing at all, not even the type."""
	with Live(**company_sides(p)) as live:
		live.look_at("a b ab", PI)
		name = purchase_invoice(p[author], 1000, company=company)
		live.settle()
	for k in ("a", "b", "ab"):
		if k in receivers.split():
			assert live.of(k, "list_update", name), (k, live.received[k])
		else:
			assert not live.received[k], (k, live.received[k])


def test_the_right_to_the_list_is_not_enough(p, s):
	"""Scenario 4: people without the right to the type, and an administrator without business rights."""
	others = {"a2": p["a2"], "new": p["new"], "admin_a": p["admin_a"], "sysadmin": s["sysadmin"]}
	may = {k: requests.get(f"{f.base}/api/resource/{PI}", headers=f.s.headers, cookies=f.s.cookies).status_code == 200 for k, f in others.items()}
	assert not may["new"] and not may["sysadmin"], may
	with Live(a=p["a"], **others) as live:
		live.look_at("a a2 new admin_a sysadmin", PI)
		name = purchase_invoice(p["a"], 1000)
		live.look_at("a2 new admin_a sysadmin", PI, name)
		p["a"].update(PI, name, {"remarks": uniq("live")})
		live.settle()
	assert live.of("a", "list_update", name)
	for k, f in others.items():
		opens = f.s.get(f"{f.base}/api/resource/{PI}/{name}").status_code == 200
		assert opens or not live.about(k, name, PI), (k, live.received[k])
	assert not live.received["new"] and not live.received["sysadmin"]


def test_a_reader_without_company_limit_keeps_the_messages(p):
	"""The auditor without a company may open both documents; nothing is taken from them."""
	with Live(free=p["free"]) as live:
		live.look_at("free", PI)
		names = [purchase_invoice(p["a"], 1000), purchase_invoice(p["b"], 1000, company=COMPANY2)]
		live.settle()
	assert all(live.of("free", "list_update", n) for n in names), live.received


def test_a_renamed_document_is_announced_to_its_readers_only(p, admin):
	"""The document is no longer found under the name of the room. Renamed in the background by b: a project
	without entries in the approval log, because Frappe also rewrites the names in that log (G55)."""
	name, new = uniq("PROJ-LIVE"), uniq("PROJ-LIVE")
	as_b = f'frappe.set_user("{email("b")}")\n'
	in_backend(f'{as_b}frappe.get_doc(doctype="Project", project_name="{name}", company="{COMPANY2}").insert(ignore_permissions=True, set_name="{name}")\nfrappe.db.commit()\n')
	assert admin.exists("Project", [["name", "=", name]])
	with Live(**company_sides(p)) as live:
		live.look_at("a b ab", "Project")
		live.look_at("a b ab", "Project", name)
		in_backend(f'{as_b}from frappe.model.rename_doc import rename_doc\nrename_doc("Project", "{name}", "{new}", ignore_permissions=True, show_alert=False)\nfrappe.db.commit()\n')
		live.settle()
	assert not admin.exists("TwoB Approval Log", [["reference_name", "in", [name, new]]])
	for k in ("b", "ab"):
		assert live.of(k, "doc_rename", new), live.received[k]
	assert not live.received["a"], live.received["a"]


def test_a_list_message_without_a_document_goes_to_its_author_only(p):
	"""After an import Frappe names only the type; nobody can be checked."""
	with Live(**company_sides(p)) as live:
		live.look_at("a b ab", PI)
		publish({"event": "list_update", "message": {"doctype": PI, "name": None, "user": email("b")}},
		        {"event": "attachment_queue_update", "message": {"document_type": PI}, "room": f"doctype:{PI}"})
		live.settle()
	assert live.of("b", "list_update") and not live.received["a"] and not live.received["ab"], live.received


# --------------------------------------------------------------------------- rights that change while connected

def saved_by_b(p):
	return purchase_invoice(p["b"], 1000, company=COMPANY2)


def test_a_company_taken_away_ends_the_messages(p, s, guest_of_two):
	"""Scenario 5: the connection and its rooms stay, the next message does not arrive."""
	first = saved_by_b(p)
	with Live(x=guest_of_two, b=p["b"]) as live:
		live.look_at("x b", PI)
		live.look_at("x b", PI, first)
		p["b"].update(PI, first, {"remarks": uniq("before")})
		live.settle()
		assert live.of("x", "list_update", first) and live.of("x", "doc_update", first), live.received["x"]
		before = len(live.received["x"])
		access_change(s["sysadmin"], s["sysadmin2"], guest_of_two.user, remove_permissions=[{"allow": "Company", "for_value": COMPANY2}])
		second = saved_by_b(p)
		p["b"].update(PI, first, {"remarks": uniq("after")})
		live.settle()
	assert live.of("b", "list_update", second)
	later = live.received["x"][before:]
	assert not [m for m in later if first in json.dumps(m) or second in json.dumps(m) or PI in json.dumps(m)], later


def test_a_role_taken_away_ends_the_messages(p, s, guest_of_two):
	with Live(x=guest_of_two, b=p["b"]) as live:
		live.look_at("x b", PI)
		access_change(s["sysadmin"], s["sysadmin2"], guest_of_two.user, remove_roles=["2B Accountant"])
		name = saved_by_b(p)
		live.settle()
	assert live.of("b", "list_update", name) and not live.about("x", name, PI), live.received["x"]


@pytest.mark.parametrize("way", ["disabled by the administrator", "disabled, session left", "signed out"])
def test_an_ended_account_receives_nothing(p, s, guest_of_two, way):
	"""Scenario 6, also for messages addressed to the person. The connection is closed as well."""
	with Live(x=guest_of_two, b=p["b"]) as live:
		live.look_at("x b", PI)
		if way == "disabled by the administrator":
			s["sysadmin"].call("twob_core.lifecycle.disable_account", user=guest_of_two.user, reason="test: ended account")  # N1
		elif way == "signed out":
			guest_of_two.call("logout")
		else:
			in_backend(f'frappe.db.set_value("User", "{guest_of_two.user}", "enabled", 0, update_modified=False)\nfrappe.db.commit()\n')
		name = saved_by_b(p)
		publish({"event": "msgprint", "message": {"message": f"about {name}"}, "user": guest_of_two.user})
		live.settle()
	assert live.of("b", "list_update", name)
	assert not live.about("x", name, PI), live.received["x"]
	assert live.ended["x"] == "io server disconnect"


# --------------------------------------------------------------------------- guessed names and rooms

def test_guessed_names_and_rooms_open_nothing(p):
	"""Scenarios 7 and 8: a enters every room that could carry b's document."""
	name = saved_by_b(p)
	rooms = [f"doc:{PI}/{name}", f"doctype:{PI}", f"twob:doc:{PI}/{name}", f"twob:doctype:{PI}", f"open_doc:{PI}/{name}", f"user:{email('b')}", "all"]
	with Live(a=p["a"], b=p["b"]) as live:
		live.look_at("a", PI)
		live.look_at("a b", PI, name)
		live.emit("a", "doc_subscribe", PI, name.lower())
		live.emit("a", "doc_subscribe", f"{PI}/{name}", "")
		live.emit("a", "doc_subscribe", PI, [name])
		live.emit("a", "doctype_subscribe", [PI])
		live.emit("a", "doctype_subscribe", f"{PI}/{name}")
		for room in rooms:
			for event in ("task_subscribe", "progress_subscribe", "join", "subscribe", "doctype_subscribe", "flow:subscribe"):
				live.emit("a", event, room)
			live.emit("a", "task_subscribe", f"x/../{room}")
		time.sleep(1.5)
		p["b"].update(PI, name, {"remarks": uniq("live")})
		p["b"].call("frappe.desk.form.utils.add_comment", reference_doctype=PI, reference_name=name, content="live text", comment_email="x", comment_by="x")
		publish({"event": "progress", "message": {"percent": 50, "title": "Working"}, "doctype": PI, "docname": name},
		        {"event": "msgprint", "message": {"message": f"for b about {name}"}, "user": email("b")})
		live.settle()
	for event in ("doc_update", "docinfo_update", "progress", "msgprint"):
		assert live.of("b", event), (event, live.received["b"])
	assert not live.received["a"], live.received["a"]


def test_only_the_person_who_started_a_task_follows_it(p):
	"""Frappe lets everybody enter the room of any task; its progress names the documents."""
	task, title = uniq("task"), uniq("DOC")
	message = {"event": "progress", "message": {"percent": 10, "title": f"Updating {PI}", "description": title}, "task_id": task}
	with Live(a=p["a"], b=p["b"], ab=p["ab"]) as live:
		live.emit("b", "task_subscribe", task)
		time.sleep(0.3)
		for k in ("a", "ab"):
			live.emit(k, "task_subscribe", task)
			live.emit(k, "progress_subscribe", task)
		time.sleep(0.5)
		publish(message)
		live.settle()
		live.close("b")  # the number stays with b after the connection has ended
		time.sleep(0.5)
		live.emit("a", "task_subscribe", task)
		time.sleep(0.5)
		publish(message)
		live.settle()
		assert live.connect("b", p["b"]) is True
		live.emit("b", "task_subscribe", task)
		time.sleep(0.5)
		publish(message)
		live.settle()
	assert len(live.of("b", "progress", title)) == 2, live.received["b"]
	assert not live.received["a"] and not live.received["ab"], live.received


# --------------------------------------------------------------------------- messages Frappe sends to the whole site

def test_site_wide_messages_reach_only_readers(p, admin, setup):
	"""Frappe has no receiver for these. The documents belong to company 2 or do not exist."""
	invoice = saved_by_b(p)
	link = '<a href="http://x/desk/salary-structure-assignment/SSA-LIVE-1">SSA-LIVE-1</a>'
	messages = [
		{"event": "completed_bulk_salary_structure_assignment", "doctype": "Bulk Salary Structure Assignment",
		 "message": {"success": [{"doc": link, "employee": "EMP-LIVE"}], "failure": ["EMP-LIVE-2"]}},
		{"event": "completed_bulk_leave_allocation", "doctype": "Bulk Salary Structure Assignment", "message": {"success": [], "failure": ["EMP-LIVE"]}},
		{"event": "completed_bulk_shift_assignment", "doctype": "Shift Assignment Tool", "message": {"success": [], "failure": []}},
		{"event": "poe_POS-LIVE-1", "docname": "POS Opening Entry/POS-LIVE-1",
		 "message": {"operation": "Closed", "doc": {"doctype": "POS Closing Entry", "name": "PCE-LIVE", "grand_total": 777}}},
		{"event": "data_import_refresh", "message": {"data_import": "BSI-LIVE"}},
		{"event": "ledger_merge_progress", "message": {"ledger_merge": "LM-LIVE", "current": 1, "total": 2}},
		{"event": "ledger_merge_refresh", "message": {"ledger_merge": "LM-LIVE"}},
		{"event": "kanban_board_update", "doctype": PI, "message": {"board_name": "KB-LIVE", "reference_doctype": PI}},
		{"event": "studio_doc_update", "message": {"doctype": PI, "name": invoice}},
		{"event": "some_new_event", "message": {"anything": invoice}},
		{"event": "toString", "message": {"anything": invoice}},
		{"event": "update_message", "message": {"reply": invoice}, "room": "website"},
		{"event": "own_room", "message": {"reply": invoice}, "room": "my own room"},
		{"event": "version-update"},
	]
	with Live(**company_sides(p, "hr_a", "new")) as live:
		publish(*messages)
		live.settle()
	for k in live.received:  # "new" has no role and therefore no desk
		assert [e for e, _d in live.received[k]] == (["version-update"] if k != "new" else []), (k, live.received[k])


def test_bulk_results_reach_the_hr_people_of_the_company(p, admin, s):
	"""The employee belongs to company 1: the HR manager of that company sees the result, nobody else."""
	employee = admin.get_list("Employee", [["company", "=", COMPANY]], limit=1)
	if not employee:
		employee = [admin.insert({"doctype": "Employee", "first_name": "Live", "company": COMPANY, "gender": "Male", "date_of_birth": "1990-01-01",
		                          "date_of_joining": "2026-01-01"})]
	name = employee[0]["name"]
	with Live(hr_a=p["hr_a"], hr_b=s["hrm_tb2"], a2=p["a2"], b=p["b"]) as live:
		publish({"event": "completed_bulk_leave_allocation", "doctype": "Bulk Salary Structure Assignment", "message": {"success": [], "failure": [name]}})
		live.settle()
	assert live.of("hr_a", "completed_bulk_leave_allocation", name), live.received
	assert not live.received["hr_b"] and not live.received["b"], live.received


def test_a_document_inside_a_personal_message_is_checked(p):
	"""A call popup carries the whole document."""
	name = saved_by_b(p)
	with Live(a=p["a"], b=p["b"]) as live:
		publish(*({"event": "show_call_popup", "message": {"doctype": PI, "name": name, "grand_total": 1000}, "user": email(k)} for k in "ab"),
		        {"event": "notification", "user": email("a")})
		live.settle()
	assert live.of("b", "show_call_popup", name)
	assert [e for e, _d in live.received["a"]] == ["notification"], live.received["a"]


# --------------------------------------------------------------------------- background jobs, reconnect, parallel

def test_background_jobs_follow_the_same_rule(p):
	"""Scenario 9: the change is made by the queue worker."""
	name = saved_by_b(p)
	with Live(**company_sides(p)) as live:
		live.look_at("a b ab", PI)
		live.look_at("a b ab", PI, name)
		in_backend(f'frappe.set_user("{email("b")}")\nfrappe.enqueue("frappe.client.set_value", doctype="{PI}", name="{name}", '
		           f'fieldname="remarks", value="{uniq("job")}")\nfrappe.db.commit()\n')
		live.settle(quiet=4)
	for k in ("b", "ab"):
		assert live.of(k, "list_update", name) and live.of(k, "doc_update", name), (k, live.received[k])
	assert not live.received["a"], live.received["a"]


def test_after_a_new_connection_the_rule_is_the_same(p):
	"""Scenario 10: the browser connects again and enters its rooms again."""
	with Live(**company_sides(p)) as live:
		live.look_at("a b ab", PI)
		for k in ("a", "b", "ab"):
			live.close(k)
		missed = saved_by_b(p)
		for k in ("a", "b", "ab"):
			assert live.connect(k, p[k]) is True
		unlisted = saved_by_b(p)  # connected, but no list open yet
		live.settle()
		live.look_at("a b ab", PI)
		name = saved_by_b(p)
		live.settle()
	assert not live.received["a"], live.received["a"]
	for k in ("b", "ab"):
		assert live.of(k, "list_update", name) and not live.about(k, missed, unlisted), live.received[k]


def test_parallel_changes_do_not_mix(p):
	"""Scenario 10: both companies save at the same time; everybody receives exactly their own, once."""
	with Live(**company_sides(p)) as live:
		live.look_at("a b ab", PI)
		sessions = [Frappe(user=email(k), pwd=PWD) for k in "abab"]
		def save(i):
			return [(i % 2, purchase_invoice(sessions[i], 1000, company=COMPANY2 if i % 2 else COMPANY)) for _ in range(4)]
		with concurrent.futures.ThreadPoolExecutor(4) as pool:
			made = [x for part in pool.map(save, range(4)) for x in part]
		live.settle(quiet=3)
	own = {"a": {n for side, n in made if not side}, "b": {n for side, n in made if side}, "ab": {n for _side, n in made}}
	for k, names in own.items():
		got = [d["name"] for d in live.of(k, "list_update")]
		assert set(got) == names and len(got) == len(names), (k, sorted(got), sorted(names))
		assert len(live.received[k]) == len(got)


def test_messages_keep_their_order(p):
	name = saved_by_b(p)
	with Live(b=p["b"]) as live:
		live.look_at("b", PI, name)
		publish(*({"event": "progress", "message": {"percent": i, "title": "x"}, "doctype": PI, "docname": name} for i in range(60)))
		live.settle()
	assert [d["percent"] for d in live.of("b", "progress")] == list(range(60))


# --------------------------------------------------------------------------- the question to the server

def check(f, documents=(), users=()):
	return f.s.get(f"{f.base}/{CHECK}", params={"documents": json.dumps(documents), "users": json.dumps(users)}).json()["message"]


def test_the_server_answers_only_for_the_signed_in_person(p):
	name = saved_by_b(p)
	asked = [[PI, name], [PI, "does-not-exist"], ["No Such Type", "x"], ["", ""], [PI, None], ["Company", COMPANY], ["Company", COMPANY2]]
	assert check(p["a"], asked, [email("ab"), email("b")]) == {
		"user": email("a"), "documents": [False] * 5 + [True, False], "users": [email("ab")]}
	assert check(p["b"], asked)["documents"] == [True] + [False] * 4 + [False, True]
	guest = Frappe(user=None)
	assert check(guest, asked, [email("b")]) == {"user": None}
	assert p["a"].s.post(f"{p['a'].base}/{CHECK}", json={}).status_code == 403  # reads only


def test_the_question_does_not_keep_a_session_alive(p):
	"""Otherwise a forgotten open page would never be signed out."""
	mail = email("a2")
	f = Frappe(user=mail, pwd=PWD)
	assert check(f)["user"] == mail
	sid = in_backend(f'print(frappe.db.sql("select sid from tabSessions where user=%s order by lastupdate desc limit 1", "{mail}")[0][0])').splitlines()[-1]
	in_backend(f'''
from datetime import timedelta
data = frappe.cache.hget("session", "{sid}")
old = frappe.utils.now_datetime() - timedelta(minutes=30)
data["last_updated"] = str(old)
frappe.cache.hset("session", "{sid}", data)
frappe.db.sql("update tabSessions set lastupdate=%s where sid=%s", (old, "{sid}"))
frappe.db.commit()
''')
	age = f'''
last = frappe.db.sql("select lastupdate from tabSessions where sid=%s", "{sid}")[0][0]
print(int((frappe.utils.now_datetime() - last).total_seconds()))
'''
	assert check(f)["user"] == mail
	time.sleep(1)
	assert int(in_backend(age).splitlines()[-1]) > 1700
	f.s.get(f"{f.base}/api/method/frappe.auth.get_logged_user")  # a request of the person does
	time.sleep(1)
	assert int(in_backend(age).splitlines()[-1]) < 60


# --------------------------------------------------------------------------- the rule itself, without a server

UNIT = """
const handlers = require("/home/frappe/frappe-bench/apps/twob_core/realtime/handlers.js");
const { EventEmitter } = require("node:events");
const node_utils = require("/home/frappe/frappe-bench/apps/frappe/node_utils.js");
(async () => {
	const out = {};
	for (const mode of ["yes", "no", "error", "503", "nothing", "other person", "short"]) {
		let deliver;
		const nsp = { name: "/s", adapter: { rooms: new Map() }, sockets: new Map() };
		const socket = Object.assign(new EventEmitter(), { id: "1", nsp, user: "a@x.test", user_type: "System User", connected: true, sent: [], asked: [], left: [] });
		const real_emit = socket.emit.bind(socket);
		socket.leave = (room) => { socket.left.push(room); nsp.adapter.rooms.get(room)?.delete("1"); };
		socket.join = (room) => nsp.adapter.rooms.set(room, new Set(["1"]));
		socket.disconnect = () => { socket.connected = false; };
		socket.has_permission = async () => {};
		socket.frappe_request = async (_path, args) => {
			const documents = JSON.parse(args.documents);
			socket.asked.push(new URLSearchParams(args).toString().length);
			if (mode === "error") throw new Error("no connection");
			const answer = { user: mode === "other person" ? "b@x.test" : "a@x.test", documents: documents.map(() => mode !== "no"), users: [] };
			if (mode === "short") answer.documents = [];
			return { ok: mode !== "503", json: async () => (mode === "nothing" ? {} : { message: answer }) };
		};
		nsp.sockets.set("1", socket);
		nsp.server = { of: () => nsp };
		socket.join("all"); socket.join("website"); socket.join("user:a@x.test");
		RELAYS.length = 0;
		delete require.cache[require.resolve("/home/frappe/frappe-bench/apps/twob_core/realtime/handlers.js")];
		require("/home/frappe/frappe-bench/apps/twob_core/realtime/handlers.js")(socket);
		await new Promise((r) => setTimeout(r, 20));
		socket.emit = (event, data) => { socket.sent.push(event); };
		const failure = Array.from({ length: 400 }, (_, i) => `Xodim № ${i}`);
		for (const m of [
			{ room: "user:a@x.test", event: "personal", message: {} },
			{ room: "all", event: "completed_bulk_leave_allocation", message: { success: [], failure } },
			{ room: "all", event: "unknown", message: {} },
		]) RELAYS[0](JSON.stringify({ namespace: "s", ...m }));
		await new Promise((r) => setTimeout(r, 200));
		out[mode] = { sent: socket.sent, asked: socket.asked.length, longest: Math.max(...socket.asked), connected: socket.connected,
			frappe_rooms: ["all", "website", "user:a@x.test"].filter((r) => nsp.adapter.rooms.get(r)?.size) };
	}
	console.log(JSON.stringify(out));
	process.exit(0);
})();
"""
FAKE_REDIS = """
const RELAYS = [];
require("/home/frappe/frappe-bench/apps/frappe/node_utils.js").get_redis_subscriber = () => ({ on() {}, connect: async () => {}, subscribe: (_c, f) => RELAYS.push(f) });
"""


def test_without_a_clear_yes_nothing_is_sent():
	out = subprocess.run(["docker", "exec", "-i", WEBSOCKET, "node", "-"], input=FAKE_REDIS + UNIT, capture_output=True, text=True, timeout=60)
	assert out.returncode == 0 and out.stdout, out.stderr[-2000:]
	r = json.loads(out.stdout.splitlines()[-1])
	assert r["yes"]["sent"] == ["personal", "completed_bulk_leave_allocation"]
	assert r["yes"]["asked"] > 5 and r["yes"]["longest"] < 4000  # 400 documents: several questions, none too long
	assert r["no"]["sent"] == ["personal"] and r["no"]["asked"] <= 3  # refused at the first question, the rest is not asked
	assert r["short"]["sent"] == ["personal"]
	for mode in ("error", "503", "nothing", "other person"):
		assert r[mode]["sent"] == [], (mode, r[mode])
	assert [m for m in r if not r[m]["connected"]] == ["other person"]
	assert all(not v["frappe_rooms"] for v in r.values())
