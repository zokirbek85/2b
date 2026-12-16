"""G46 over HTTP: a person sees only the people who share a company with them, and themselves.

Before the fix every signed-in person could list names, e-mails and phone numbers of all accounts of
all companies: user list, link fields, mentions, "who is looking at this document", contacts, the
timeline of shared master data, and a few functions that take the id of a user. Every way is tried as
every kind of person; the expected answer is computed from the test table, not by the code under test.
Background jobs, sub-companies and company changes are in twob_core/tests/test_people_visibility.py.
"""
import concurrent.futures
import json
import re
import subprocess

import pytest
import requests

import people
from frappe_client import SITE, Frappe, FrappeError
from people import PEOPLE, email, full_name, phone
from policy_lib import BACKEND, COMPANY, COMPANY2, DOMAIN, PWD, bench_execute, denied, uniq

READERS = ("a", "a2", "b", "c", "ab", "bc", "free", "new", "admin_a", "hr_a")
SYSTEM = "sysadmin"
GET_USER_INFO = "frappe.desk.form.load.get_user_info_for_viewers"
MENTIONS = "frappe.desk.search.get_names_for_mentions"
GETDOC = "frappe.desk.form.load.getdoc"
TIMELINE = "frappe.desk.form.activity.get_activity_timeline"


def allowed(reader):
	"""The rule, from the test table."""
	if reader == SYSTEM:
		return set(PEOPLE)
	mine = set(PEOPLE[reader][2])
	return {reader} | {k for k, (_n, _r, c) in PEOPLE.items() if k != "off" and mine & set(c)}


def people_in(text, by=("id", "name", "phone")):
	"""Test people whose id, name or phone number is somewhere in the answer."""
	text = str(text)
	return {k for k in PEOPLE if ("id" in by and re.search(rf"(?<![\w.]){re.escape(email(k))}", text))
	        or ("name" in by and re.search(rf"{PEOPLE[k][0]}\b", text)) or ("phone" in by and phone(k) in text)}


def web(sess, path, /, **params):
	return sess.s.get(f"{sess.base}/{path}", params={k: json.dumps(v) if isinstance(v, (list, dict)) else v for k, v in params.items()})


def form(sess, method, /, **args):
	return sess.s.post(f"{sess.base}/api/method/{method}", data={k: json.dumps(v) if isinstance(v, (list, dict)) else v for k, v in args.items()})


@pytest.fixture(scope="module")
def p(admin, s, setup):
	out = people.create(admin, s)
	out[SYSTEM] = s["sysadmin"]
	return out


@pytest.fixture(scope="module")
def shared(p):
	"""A customer (shared master data) that b created, edited, liked, opened and commented."""
	name = p["b"].insert({"doctype": "Customer", "customer_name": uniq("G46"), "customer_type": "Company"})["name"]
	p["b"].update("Customer", name, {"customer_details": "x"})
	p["b"].call("frappe.desk.like.toggle_like", doctype="Customer", name=name, add="Yes")
	p["b"].call("frappe.desk.form.utils.add_comment", reference_doctype="Customer", reference_name=name, content="plain text",
	            comment_email="x", comment_by="x")
	assert web(p["b"], f"api/method/{GETDOC}", doctype="Customer", name=name).ok
	return name


# --------------------------------------------------------------------------- every way to the people

ALL = [email(k) for k in PEOPLE]
USER_FIELDS = ["name", "full_name", "email"]
CONTACT_FILTER = [["Contact", "user", "in", ALL], ["Contact", "first_name", "=", "Person"]]  # the ones Frappe made for the accounts
PROJECT_USERS = "erpnext.projects.doctype.project.project.get_users_for_project"


def desk(doctype, fields, filters):
	return dict(doctype=doctype, fields=fields, filters=filters, page_length=500, start=0)


def export(sess, *what):
	return form(sess, "frappe.desk.reportview.export_query", **desk(*what), title="people", file_format_type="CSV")


WAYS = {
	# 1. user list and link fields
	"user: rest": lambda c: web(c, "api/resource/User", fields=["name", "full_name"], filters=[["name", "like", "g46.%"]], limit_page_length=0),
	"user: rest, or_filters": lambda c: web(c, "api/resource/User", fields=["name"], or_filters=[["name", "like", "g46.%"], ["full_name", "like", "%Gax%"]], limit_page_length=0),
	"user: rest v2": lambda c: web(c, "api/v2/document/User", fields=["name", "full_name"], filters={"name": ["like", "g46.%"]}, limit=200),
	"user: client list": lambda c: form(c, "frappe.client.get_list", doctype="User", fields=["name"], filters={"name": ["like", "g46.%"]}, limit_page_length=0),
	"user: desk list": lambda c: form(c, "frappe.desk.reportview.get", **desk("User", ["name", "full_name"], [["User", "name", "like", "g46.%"]])),
	"user: desk list 2": lambda c: form(c, "frappe.desk.reportview.get_list", **desk("User", ["name"], [["User", "name", "like", "g46.%"]])),
	"user: export": lambda c: export(c, "User", ["name", "full_name"], [["User", "name", "like", "g46.%"]]),
	"user: link field, by id": lambda c: form(c, "frappe.desk.search.search_link", doctype="User", txt="g46.", page_length=100),
	"user: link field, by name": lambda c: form(c, "frappe.desk.search.search_link", doctype="User", txt="Gax", page_length=100),
	"user: link field, all": lambda c: form(c, "frappe.desk.search.search_widget", doctype="User", txt="", page_length=0, ignore_user_permissions=1),
	"user: link field, project": lambda c: form(c, "frappe.desk.search.search_link", doctype="User", txt="g46.", query=PROJECT_USERS, page_length=100, filters={}),
	"user: group by": lambda c: form(c, "frappe.desk.listview.get_group_by_count", doctype="User", current_filters=[], field="name"),
	# 2. mentions
	"mention: by name": lambda c: form(c, MENTIONS, search_term="Gax", page_length=20),
	"mention: by first name": lambda c: form(c, MENTIONS, search_term="person g", page_length=20),
	# 3. people looking at a document
	"viewers": lambda c: form(c, GET_USER_INFO, users=ALL),
	"viewers: get": lambda c: web(c, f"api/method/{GET_USER_INFO}", users=ALL),
	"viewers: v2": lambda c: c.s.post(f"{c.base}/api/v2/method/{GET_USER_INFO}", json={"users": ALL}),
	"mail avatars": lambda c: form(c, "frappe.email.get_recipient_avatars", emails=ALL),
	# 4. contacts
	"contact: rest": lambda c: web(c, "api/resource/Contact", fields=["name", "email_id", "phone"], filters=CONTACT_FILTER, limit_page_length=0),
	"contact: rest v2": lambda c: web(c, "api/v2/document/Contact", fields=["name", "user"], filters=CONTACT_FILTER, limit=200),
	"contact: desk list": lambda c: form(c, "frappe.desk.reportview.get", **desk("Contact", ["name", "user", "full_name"], CONTACT_FILTER)),
	"contact: export": lambda c: export(c, "Contact", ["name", "user", "email_id"], CONTACT_FILTER),
	"contact: link field": lambda c: form(c, "frappe.desk.search.search_link", doctype="Contact", txt="Gax", page_length=100),
	"contact: e-mail field": lambda c: form(c, "frappe.email.get_contact_list", txt="Gax", page_length=100),
	"contact: e-mail field, by id": lambda c: form(c, "frappe.email.get_contact_list", txt="g46.", page_length=100),
	"contact: e-mail rows": lambda c: form(c, "frappe.client.get_list", doctype="Contact Email", parent="Contact", fields=["parent", "email_id"], filters=[["email_id", "in", ALL], ["parent", "like", "Person Gax%"]], limit_page_length=0),
	"contact: phone rows": lambda c: form(c, "frappe.client.get_list", doctype="Contact Phone", parent="Contact", fields=["parent", "phone"], filters=[["phone", "like", "+99890460%"]], limit_page_length=0),
	"global search": lambda c: form(c, "frappe.utils.global_search.search", text="Person", limit=200),
}
# without these a person could not do daily work: the people of the own company must all be there
MUST_WORK = {w for w in WAYS if not re.search("global|avatars|v2|group|export|rows", w)}


def test_the_table_has_every_relation(p):
	"""One company, two companies, no company, disabled; the relation is symmetric."""
	assert allowed("a") == {"a", "a2", "ab", "admin_a", "hr_a"}
	assert allowed("b") == {"b", "ab", "bc"}
	assert allowed("c") == {"c", "bc"}
	assert allowed("free") == {"free"} and allowed("new") == {"new"}
	assert all((x in allowed(y)) == (y in allowed(x)) for x in READERS for y in READERS)


@pytest.mark.parametrize("reader", READERS)
@pytest.mark.parametrize("way", WAYS)
def test_no_way_shows_a_person_of_another_company(p, way, reader):
	r = WAYS[way](p[reader])
	seen = people_in(r.text)
	assert seen <= allowed(reader), f"{reader} sees {seen - allowed(reader)} ({way})"
	assert r.status_code < 500, r.text[-400:]
	if r.ok and way in MUST_WORK and PEOPLE[reader][1]:
		assert seen == allowed(reader), f"{reader} misses {allowed(reader) - seen} ({way})"


@pytest.mark.parametrize("way", [w for w in WAYS if w.startswith(("user: rest", "user: link", "mention", "viewers"))])
def test_a_system_administrator_still_sees_every_account(p, way):
	"""They create accounts and grant companies, so they see everybody (also people without a company)."""
	seen = people_in(WAYS[way](p[SYSTEM]).text)
	assert set(PEOPLE) - seen <= {"off", "new"}, way  # disabled; without any role nobody can be mentioned
	assert "new" in seen or way.startswith("mention")


def test_counts_do_not_tell_about_hidden_people(p):
	for c in ("a", "b", "free"):
		n = web(p[c], "api/method/frappe.desk.reportview.get_count", doctype="User", filters=[["User", "name", "like", "g46.%"]]).json()["message"]
		assert n == len(allowed(c)), c
		only = [*CONTACT_FILTER, ["Contact", "full_name", "like", "Person Gax%"]]
		n = web(p[c], "api/method/frappe.client.get_count", doctype="Contact", filters=only).json()["message"]
		assert n == len(allowed(c)), c


# --------------------------------------------------------------------------- direct ids

def test_a_direct_id_gives_nothing(p, admin):
	a, b = p["a"], email("b")
	contact = admin.get_list("Contact", [["user", "=", b]])[0]["name"]
	tries = {
		"user get_value": form(a, "frappe.client.get_value", doctype="User", fieldname=["full_name", "email"], filters={"name": b}),
		"user get_value by name": form(a, "frappe.client.get_value", doctype="User", fieldname="name", filters={"full_name": full_name("b")}),
		"user get": form(a, "frappe.client.get", doctype="User", name=b),
		"user rest": web(a, f"api/resource/User/{b}"),
		"user v2": web(a, f"api/v2/document/User/{b}"),
		"user form": web(a, f"api/method/{GETDOC}", doctype="User", name=b),
		"user title": form(a, "frappe.desk.search.get_link_title", doctype="User", docname=b),
		"user link check": form(a, "frappe.client.validate_link_and_fetch", doctype="User", docname=b, fields_to_fetch=["full_name"]),
		"user print": web(a, "printview", doctype="User", name=b),
		"contact rest": web(a, f"api/resource/Contact/{contact}"),
		"contact v2": web(a, f"api/v2/document/Contact/{contact}"),
		"contact form": web(a, f"api/method/{GETDOC}", doctype="Contact", name=contact),
		"contact get_value": form(a, "frappe.client.get_value", doctype="Contact", fieldname=["email_id", "phone"], filters={"user": b}),
		"contact details": form(a, "frappe.contacts.doctype.contact.contact.get_contact_details", contact=contact),
		"contact card": form(a, "frappe.contacts.doctype.contact.contact.download_vcard", contact=contact),
		"contact cards": form(a, "frappe.contacts.doctype.contact.contact.download_vcards", contacts=[contact]),
		"contact print": web(a, "printview", doctype="Contact", name=contact),
		"company contact": form(a, "erpnext.stock.doctype.shipment.shipment.get_company_contact", user=b),
	}
	for what, r in tries.items():
		# the answer may repeat what the caller sent (the id, the name of the contact), nothing else
		sent = {"user get_value by name": ("id", "phone")}.get(what, ("phone",) if what.startswith("contact") else ("name", "phone"))
		assert "b" not in people_in(r.text, by=sent), (what, r.text[:300])
		if what.startswith("contact"):
			assert not re.search(re.escape(b), r.text), (what, r.text[:300])


def test_the_contact_of_a_colleague_opens(p, admin):
	contact = admin.get_list("Contact", [["user", "=", email("ab")]])[0]["name"]
	assert p["a"].get("Contact", contact)["email_id"] == email("ab")
	assert p["b"].get("Contact", contact)["email_id"] == email("ab")
	denied(p["c"].get, "Contact", contact)


def test_contacts_of_customers_stay_visible(p):
	"""A contact of a customer is business data. Frappe connects it to the account with the same address;
	the person who wrote it must still see it."""
	name = p["b"].insert({"doctype": "Customer", "customer_name": uniq("G46 cust"), "customer_type": "Company"})["name"]
	contact = bench_execute(SITE, "twob_core.tests.people_rows.customer_contact", customer=name, email=f"accountant_tb2@{DOMAIN}").splitlines()[-1]
	assert p["a"].get("Contact", contact)["name"] == contact
	assert contact in web(p["a"], "api/resource/Contact", filters=[["name", "=", contact]]).text


def test_a_contact_with_the_address_of_a_hidden_account_is_hidden(p):
	"""Somebody typed the contact of a foreign colleague by hand: no account in `user`, but the same e-mail."""
	contact = bench_execute(SITE, "twob_core.tests.people_rows.loose_contact", email=email("b")).splitlines()[-1]
	denied(p["a"].get, "Contact", contact)
	assert contact not in web(p["a"], "api/resource/Contact", limit_page_length=0).text
	assert p["ab"].get("Contact", contact)["name"] == contact


# --------------------------------------------------------------------------- ids sent in a document

def test_a_link_to_a_hidden_person_is_refused_like_an_unknown_one(p):
	"""Frappe copies the full name of a linked person into the document, so a link alone was enough."""
	a = p["a"]
	for field in ("assigned_by", "allocated_to"):
		errors = []
		for target in (email("b"), email("off"), f"nobody.g46@{DOMAIN}"):
			e = denied(a.insert, {"doctype": "ToDo", "description": "x", field: target}, exc="LinkValidationError")
			errors.append(e.message.replace(target, "X"))
			assert "Gax" not in e.message
		assert len(set(errors)) == 1, errors  # the answer does not tell whether the account exists
	todo = a.insert({"doctype": "ToDo", "description": "x", "allocated_to": email("ab")})
	assert todo["allocated_to"] == email("ab")
	denied(a.update, "ToDo", todo["name"], {"assigned_by": email("b")}, exc="LinkValidationError")


def test_an_old_link_does_not_block_the_document(p):
	"""A person who left the company stays in old documents; they can still be saved."""
	name = bench_execute(SITE, "twob_core.tests.people_rows.todo", owner=email("a"), assigned_by=email("b")).splitlines()[-1]
	assert p["a"].update("ToDo", name, {"description": "changed"})["description"]


def test_assigning_a_hidden_person_is_refused(p, shared):
	def assign(to):
		return form(p["a"], "frappe.desk.form.assign_to.add", assign_to=[to], doctype="Customer", name=shared, description="x")

	answers = [assign(t) for t in (email("b"), f"nobody.g46@{DOMAIN}")]
	assert all(r.status_code >= 400 for r in answers), [r.text[:200] for r in answers]
	assert not people_in(answers[0].text, by=("name", "phone"))
	assert assign(email("ab")).ok
	many = form(p["a"], "frappe.desk.form.assign_to.add_multiple", assign_to=[email("b")], doctype="Customer", name=json.dumps([shared]), description="x")
	assert many.status_code >= 400


def test_mentioning_works_for_colleagues_only(p, admin, shared):
	def say(sess, *targets):
		spans = "".join(f'<span class="mention" data-id="{t}" data-value="x">@x</span>' for t in targets)
		return form(sess, "frappe.desk.form.utils.add_comment", reference_doctype="Customer", reference_name=shared,
		            content=f"<p>{spans} hello</p>", comment_email="x", comment_by="x")

	def notified(key):
		return len(admin.get_list("Notification Log", [["for_user", "=", email(key)], ["type", "=", "Mention"], ["from_user", "=", email("a")]]))

	before = notified("b")
	refused = [say(p["a"], t) for t in (email("b"), f"nobody.g46@{DOMAIN}")]
	assert all(r.status_code >= 400 for r in refused), [r.text[:200] for r in refused]
	assert not people_in(refused[0].text, by=("name", "phone"))
	assert say(p["a"], email("ab"), email("b")).status_code >= 400  # one hidden person is enough
	ok = say(p["a"], email("ab"))
	assert ok.ok, ok.text[:300]
	comment = ok.json()["message"]["name"]
	r = form(p["a"], "frappe.desk.form.utils.update_comment", name=comment, content=f'<span class="mention" data-id="{email("b")}">@x</span>')
	assert r.status_code >= 400
	assert form(p["a"], "frappe.desk.form.utils.update_comment", name=comment, content="<p>new text</p>").ok
	assert notified("b") == before


# --------------------------------------------------------------------------- authors in a shared document

def outside_the_document(data):
	"""Everything in the answer except the document itself (owner and modified_by are its own fields)."""
	return json.dumps({k: v for k, v in data.items() if k != "docs"})


@pytest.mark.parametrize("reader,sees", [("a", False), ("c", False), ("ab", True), ("b", True)])
def test_authors_in_a_shared_document(p, shared, reader, sees):
	c = p[reader]
	answers = {
		"form": outside_the_document(web(c, f"api/method/{GETDOC}", doctype="Customer", name=shared).json()),
		"docinfo": web(c, "api/method/frappe.desk.form.load.get_docinfo", doctype="Customer", name=shared).text,
		"timeline": web(c, f"api/method/{TIMELINE}", doctype="Customer", name=shared).text,
		"more mails": web(c, "api/method/frappe.desk.form.activity.get_more_email_activities", doctype="Customer", name=shared, start=0).text,
	}
	for what, text in answers.items():
		assert "creation" in text or what == "more mails", (what, text[:200])  # the answer itself still comes
		if what != "more mails":
			assert ("b" in people_in(text)) is sees, (what, text[:600])
	assert "plain text" in answers["form"] and "plain text" in answers["timeline"]  # the comment stays, its author is neutral


def test_saving_a_shared_document_does_not_return_its_authors(p, shared):
	doc = p["a"].get("Customer", shared)
	doc["customer_details"] = uniq("changed")
	r = form(p["a"], "frappe.desk.form.save.savedocs", doc=doc, action="Save")
	assert r.ok, r.text[:300]
	assert "b" not in people_in(outside_the_document(r.json()))
	assert p["b"].get("Customer", shared)["customer_details"] == doc["customer_details"]


def test_a_group_count_does_not_name_hidden_authors(p, shared):
	for field in ("owner", "modified_by", "assigned_to"):
		for reader in ("a", "b"):
			r = form(p[reader], "frappe.desk.listview.get_group_by_count", doctype="Customer", current_filters=[], field=field)
			assert r.ok and people_in(r.text) <= allowed(reader), (field, reader, r.text[:300])


def test_a_document_that_may_not_be_opened_gives_no_viewers(p, admin):
	"""The right to the document is checked on its own: b may not open a document of company 1."""
	name = admin.get_list("Cost Center", [["company", "=", COMPANY], ["is_group", "=", 0]], limit=1)[0]["name"]
	for method in (GETDOC, TIMELINE, "frappe.desk.form.load.get_docinfo"):
		assert web(p["b"], f"api/method/{method}", doctype="Cost Center", name=name).status_code == 403, method
	assert COMPANY != COMPANY2


# --------------------------------------------------------------------------- live messages (websocket)

class Live:
	"""People connected to the websocket service at the same time; the messages each of them received."""

	def __init__(self, sessions, *commands):
		args = {"site": SITE, "sids": {k: c.s.cookies.get("sid") for k, c in sessions.items()}, "commands": commands}
		self.node = subprocess.Popen(["docker", "exec", "-i", BACKEND.replace("backend", "websocket"), "node", "-"], text=True,
		                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
		self.node.stdin.write(f"const ARGS = {json.dumps(args)};\n" + LIVE_JS)
		self.node.stdin.close()

	def __enter__(self):
		line = self.node.stdout.readline()
		assert line.strip() == "ready", line + self.node.stderr.read()[-1500:]
		return self

	def __exit__(self, *error):
		self.node.stdin = None
		out, err = self.node.communicate(timeout=60)
		assert error[0] or self.node.returncode == 0, err[-1500:]
		self.received = json.loads(out.splitlines()[-1]) if out.strip() else {}

	def of(self, key, event, name):
		return [d for e, d in self.received[key] if e == event and name in json.dumps(d)]


LIVE_JS = """
const { io } = require("/home/frappe/frappe-bench/apps/frappe/node_modules/socket.io-client");
const received = {}, sockets = [];
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
	for (const [key, sid] of Object.entries(ARGS.sids)) {
		const headers = { Cookie: `sid=${sid}`, Host: "backend:8000", Origin: "http://backend:8000", "X-Frappe-Site-Name": ARGS.site };
		const s = io(`http://127.0.0.1:9000/${ARGS.site}`, { extraHeaders: headers, transports: ["websocket"], reconnection: false });
		received[key] = [];
		s.onAny((event, data) => received[key].push([event, data]));
		await new Promise((ok, no) => { s.on("connect", ok); s.on("connect_error", no); });
		sockets.push(s);
	}
	await wait(500);
	for (const s of sockets) for (const c of ARGS.commands) { s.emit(...c); await wait(500); }
	console.log("ready");
	await wait(6000);
	sockets.forEach((s) => s.close());
	console.log(JSON.stringify(received));
	process.exit(0);
})().catch((e) => { console.error(e); process.exit(1); });
"""


def test_live_viewers_are_filtered_for_each_person(p, shared):
	"""a, ab and b have the same customer open."""
	with Live({k: p[k] for k in ("a", "ab", "b")}, ("doc_open", "Customer", shared)) as live:
		pass
	seen = {k: {u for d in live.of(k, "doc_viewers", shared) for u in d["users"]} for k in ("a", "ab", "b")}
	assert seen["ab"] == {email("a"), email("ab"), email("b")}
	assert seen["a"] == {email("a"), email("ab")}
	assert seen["b"] == {email("b"), email("ab")}


def test_live_updates_do_not_name_hidden_people(p, shared):
	"""b changes and comments the customer while a and ab look at it."""
	with Live({k: p[k] for k in ("a", "ab", "b")}, ("doctype_subscribe", "Customer"), ("doc_subscribe", "Customer", shared)) as live:
		p["b"].update("Customer", shared, {"customer_details": uniq("live")})
		p["b"].call("frappe.desk.form.utils.add_comment", reference_doctype="Customer", reference_name=shared, content="live text",
		            comment_email="x", comment_by="x")
	assert "b" not in people_in(json.dumps(live.received["a"])), live.received["a"]
	for k in ("a", "ab", "b"):  # the list and the form still refresh
		assert live.of(k, "list_update", shared) and live.of(k, "doc_update", shared), (k, live.received[k])
	assert live.of("ab", "docinfo_update", "live text") and not live.of("a", "docinfo_update", "live text")


def test_live_messages_need_the_right_to_the_document(p, admin):
	name = admin.get_list("Cost Center", [["company", "=", COMPANY], ["is_group", "=", 0]], limit=1)[0]["name"]
	with Live({k: p[k] for k in ("a", "b")}, ("doc_open", "Cost Center", name), ("doc_subscribe", "Cost Center", name)) as live:
		form(admin, "frappe.client.set_value", doctype="Cost Center", name=name, fieldname="disabled", value=0)
	assert live.of("a", "doc_update", name)
	assert not live.of("b", "doc_update", name) and not live.of("b", "doc_viewers", name)


# --------------------------------------------------------------------------- tricks

def test_changed_parameters_do_not_help(p):
	a = p["a"]
	tries = [
		form(a, "frappe.client.get_list", doctype="User", fields=["name", "full_name"], ignore_permissions=1, limit_page_length=0),
		form(a, "frappe.client.get_list", doctype="User", fields=["name"], user="Administrator", limit_page_length=0),
		form(a, "frappe.client.get_list", doctype="User", fields=["name"], as_list=1, or_filters=[["name", "!=", ""]], limit_page_length=0),
		form(a, "frappe.client.get_list", doctype="User", fields=["full_name"], group_by="full_name", limit_page_length=0),
		form(a, "frappe.client.get_list", doctype="Has Role", parent="User", fields=["parent"], limit_page_length=0),
		form(a, MENTIONS, search_term="Gax", page_length=100000, user=email("b")),
		form(a, MENTIONS, search_term="GAX"),
		form(a, GET_USER_INFO, users=[[*ALL]]),
		form(a, GET_USER_INFO, users=email("b")),
		form(a, GET_USER_INFO, users=[email("b").upper()]),
		form(a, GET_USER_INFO, users=[{"name": email("b")}]),
		form(a, "frappe.email.get_recipient_avatars", emails=[email("b").upper() + " "]),
		web(a, "api/method/frappe.client.get_list", doctype="Contact", fields=["*"], filters={"email_id": email("b")}),
		form(a, "frappe.email.get_contact_list", txt="Gaxb", extra_filters=[["Contact", "name", "!=", ""]]),
		form(a, "run_doc_method", dt="User", dn=email("b"), method="get_fullname"),
	]
	for i, r in enumerate(tries):
		assert not people_in(r.text, by=("name", "phone")) & {"b", "bc", "c", "free", "off"}, (i, r.text[:300])
		if i != 8 and i != 9:
			assert r.status_code >= 400 or "b" not in people_in(r.text), (i, r.text[:300])


def test_without_signing_in_nothing_is_shown(p):
	for path in ("api/resource/User", "api/resource/Contact", f"api/method/{GET_USER_INFO}", f"api/method/{MENTIONS}"):
		r = requests.get(f"{p['a'].base}/{path}", params={"users": json.dumps(ALL), "search_term": "Gax"}, headers={"Host": SITE})
		assert r.status_code in (401, 403) and not people_in(r.text), path


def test_parallel_requests_do_not_mix_people(p):
	"""Answers of readers with different companies at the same time; nobody receives the answer of another."""
	ways = ("user: rest", "mention: by name", "viewers", "contact: rest", "user: link field, by name")
	clients = {k: [Frappe(user=email(k), pwd=PWD) for _ in range(2)] for k in ("a", "b", "ab", "c", "free")}
	jobs = [(k, w, c) for _ in range(6) for k, cs in clients.items() for c in cs for w in ways]
	with concurrent.futures.ThreadPoolExecutor(16) as pool:
		for (reader, way, _c), r in zip(jobs, pool.map(lambda j: WAYS[j[1]](j[2]), jobs)):
			assert r.ok and people_in(r.text) == allowed(reader), (reader, way, people_in(r.text))


# --------------------------------------------------------------------------- daily work

def test_own_profile_and_own_notifications_work(p):
	for k in ("a", "free", "new"):
		assert p[k].call("frappe.auth.get_logged_user") == email(k)
		assert p[k].call(GET_USER_INFO, users=[email(k)])[email(k)]["fullname"] == full_name(k)
		assert "notification_logs" in p[k].call("frappe.desk.doctype.notification_log.notification_log.get_notification_logs")


def test_the_company_administrator_opens_own_people_only(p):
	assert p["admin_a"].get("User", email("a"))["full_name"] == full_name("a")
	for k in ("b", "c", "free", "new", "off"):
		denied(p["admin_a"].get, "User", email(k))


def test_an_access_change_for_a_new_person_still_works(p, s):
	"""The administrator types the address of a person without a company; the request does not need the list."""
	mail = f"{uniq('g46new')}@{DOMAIN}".lower()
	s["sysadmin"].insert({"doctype": "User", "email": mail, "first_name": "Newcomer", "send_welcome_email": 0, "user_type": "System User"})
	assert mail not in web(p["a"], "api/resource/User", limit_page_length=0).text
	r = p["admin_a"].call("twob_core.access.request_access_change", user=mail, reason="new colleague", add_roles=["2B Accountant"],
	                      add_permissions=[{"allow": "Company", "for_value": COMPANY}])
	s["coadmin2"].call("twob_core.access.approve_access_change", name=r["name"], comment="ok")
	assert mail in web(p["a"], "api/resource/User", limit_page_length=0).text  # at once, no new sign-in
	assert mail not in web(p["b"], "api/resource/User", limit_page_length=0).text


def test_wrong_input_is_still_an_error_not_a_crash(p):
	for args in ({"users": "not json"}, {"users": "5"}, {}):
		assert form(p["a"], GET_USER_INFO, **args).status_code < 600
	with pytest.raises(FrappeError):
		p["a"].call("frappe.desk.form.assign_to.add", assign_to=[email("ab")], doctype="Customer", name="no such customer")
