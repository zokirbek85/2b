"""G45 over HTTP: one administrator cannot act as two persons.

Attacks run against a separate administrator account. After every attack the outcome is measured (the
owner's password still works, the attacker's does not), not only the status code. Emergency recovery,
background jobs and the e-mailed login link are in twob_core/tests/test_credentials.py.
"""
import json
import re
import threading

import pytest

from frappe_client import SITE, Frappe, FrappeError
from mailbox import Mailbox
from policy_lib import COMPANY, DOMAIN, PWD, access_change, bench_execute, denied, own_password, uniq

ACCESS, USER = "twob_core.access.", "frappe.core.doctype.user.user."
LOG, CHANGE = "TwoB Approval Log", "TwoB Access Change"
EVIL = "Attacker-Knows-This-9!"
VICTIM, PERSON = f"g45.admin@{DOMAIN}", f"g45.person@{DOMAIN}"


def _login(user, pwd):
	try:
		return Frappe(user=user, pwd=pwd)
	except FrappeError as e:
		assert e.status == 401, e
		return None


def _log(admin, user, action):
	return [r["comment"] for r in admin.get_list(LOG, [["reference_doctype", "=", "User"], ["reference_name", "=", user],
	                                                   ["action", "=", action]], ["comment", "name"])]


def _refused(admin, user):
	return len(_log(admin, user, "Credential Change Refused"))


def _send(sess, http, path, **body):
	return sess._check(sess.s.request(http, f"{sess.base}{path}", json=body))


def _new(s, email):
	if not s["sysadmin"].exists("User", [["name", "=", email]]):
		s["sysadmin"].insert({"doctype": "User", "email": email, "first_name": "g45", "send_welcome_email": 0,
		                      "new_password": PWD, "user_type": "System User"})


@pytest.fixture
def victim(admin, s):
	_new(s, VICTIM)
	if "2B System Administrator" not in {r["role"] for r in admin.get("User", VICTIM)["roles"]}:
		access_change(s["sysadmin"], s["sysadmin2"], VICTIM, reason="g45 test", add_roles=["2B System Administrator"])
	own_password(VICTIM)
	assert _login(VICTIM, PWD)
	yield VICTIM


@pytest.fixture
def attackers(admin, s):
	return {"sysadmin": s["sysadmin"], "coadmin": s["coadmin"], "Administrator": admin}


# --------------------------------------------------------------------------- password, every entry point

def _desk(sess, user):
	doc = sess.call("frappe.client.get", doctype="User", name=user)
	doc["new_password"] = EVIL
	return sess._check(sess.s.post(f"{sess.base}/api/method/frappe.desk.form.save.savedocs", data={"doc": json.dumps(doc), "action": "Save"}))


PASSWORD_PATHS = {
	"REST": lambda x, u: x.update("User", u, {"new_password": EVIL}),
	"REST v2": lambda x, u: _send(x, "PATCH", f"/api/v2/document/User/{u}", new_password=EVIL),
	"client.set_value": lambda x, u: x.call("frappe.client.set_value", doctype="User", name=u, fieldname="new_password", value=EVIL),
	"client.save": lambda x, u: x.call("frappe.client.save", doc={**x.call("frappe.client.get", doctype="User", name=u), "new_password": EVIL}),
	"client.bulk_update": lambda x, u: x.call("frappe.client.bulk_update", docs=json.dumps([{"doctype": "User", "docname": u, "new_password": EVIL}])),
	"Desk form": _desk,
	"Desk bulk edit": lambda x, u: x.call("frappe.desk.doctype.bulk_update.bulk_update.submit_cancel_or_update_docs", doctype="User",
	                                      docnames=json.dumps([u]), action="update", data=json.dumps({"new_password": EVIL})),
	"change_password": lambda x, u: x.call(USER + "change_password", user=u, new_password=EVIL),
	"change_password v2": lambda x, u: _send(x, "POST", "/api/v2/method/User/change_password", user=u, new_password=EVIL),
}


@pytest.mark.parametrize("path", PASSWORD_PATHS)
@pytest.mark.parametrize("who", ["sysadmin", "coadmin", "Administrator"])
def test_nobody_sets_the_password_of_another_administrator(admin, attackers, victim, who, path):
	n = _refused(admin, victim)
	try:
		PASSWORD_PATHS[path](attackers[who], victim)
	except FrappeError as e:
		assert e.status in (403, 404, 417), e
	assert _login(victim, EVIL) is None, "the attacker signed in as the second administrator"
	assert _login(victim, PWD)
	# coadmin has no write right on users; on some paths Frappe stops before the document is reached
	assert _refused(admin, victim) > n or who == "coadmin"


def test_the_whole_attack_one_person_two_approvals(admin, s, victim):
	"""What worked before: take the second account, then approve one's own request with it."""
	target = s["accountant"].user
	r = s["sysadmin"].call(ACCESS + "request_access_change", user=target, reason="g45 attack", add_roles=["2B Auditor"])
	try:
		s["sysadmin"].call(USER + "change_password", user=victim, new_password=EVIL)
	except FrappeError as e:
		assert e.status == 403, e
	second = _login(victim, EVIL)
	if second:
		second.call(ACCESS + "approve_access_change", name=r["name"])
	after = admin.get(CHANGE, r["name"])["status"]
	if after == "Pending":
		s["sysadmin2"].call(ACCESS + "reject_access_change", name=r["name"], comment="g45 test")
	assert after == "Pending"
	assert "2B Auditor" not in {x["role"] for x in admin.get("User", target)["roles"]}


@pytest.mark.parametrize("who", ["chief", "cfo", "director"])
def test_passwords_of_business_approvers_are_protected_too(admin, s, who):
	for sess in (s["sysadmin"], admin):
		denied(sess.call, USER + "change_password", user=s[who].user, new_password=EVIL)
	assert _login(s[who].user, EVIL) is None and _login(s[who].user, PWD)


# --------------------------------------------------------------------------- other ways into the account

@pytest.mark.parametrize("who,values", [
	("sysadmin", {"social_logins": [{"provider": "google", "userid": "attacker"}]}),
	("sysadmin", {"redirect_url": "https://attacker.test"}),
	("Administrator", {"social_logins": [{"provider": "google", "userid": "attacker"}]}),
	("Administrator", {"reset_password_key": "0" * 64}),
	("Administrator", {"api_key": "attacker", "api_secret": "attacker-secret"}),
])
def test_keys_and_external_logins_are_set_only_by_the_owner(admin, attackers, victim, who, values):
	n = _refused(admin, victim)
	denied(attackers[who].update, "User", victim, values)
	doc = admin.get("User", victim)
	assert "attacker" not in json.dumps(doc) and doc.get("reset_password_key") != "0" * 64
	assert _refused(admin, victim) == n + 1


def test_api_keys_for_another_administrator_are_refused(admin, victim):
	denied(admin.call, USER + "generate_keys", user=victim)
	assert not admin.get("User", victim).get("api_key")


def test_accounts_are_not_renamed_or_merged(admin, s, victim):
	new = f"g45.renamed@{DOMAIN}"
	for sess in (s["sysadmin"], admin):
		denied(sess.call, "frappe.client.rename_doc", doctype="User", old_name=victim, new_name=new)
		denied(sess.call, "frappe.model.rename_doc.update_document_title", doctype="User", docname=victim, name=new)
		denied(sess.call, "frappe.client.rename_doc", doctype="User", old_name=victim, new_name=s["sysadmin"].user, merge=True)
	assert admin.exists("User", [["name", "=", victim]]) and not admin.exists("User", [["name", "=", new]])


@pytest.mark.parametrize("path", ["/api/method/frappe.core.doctype.user.user.impersonate", "/api/v2/method/User/impersonate"])
def test_nobody_works_under_another_name(admin, s, victim, path):
	n = _refused(admin, victim)
	for make in (lambda: Frappe(), lambda: Frappe(user=s["sysadmin"].user, pwd=PWD)):
		sess = make()
		denied(_send, sess, "POST", path, user=victim, reason="g45 test")
		assert sess.call("frappe.auth.get_logged_user") == sess.user
	assert _refused(admin, victim) > n


# --------------------------------------------------------------------------- the owner

def test_the_owner_changes_the_own_password(admin, victim):
	me, other = _login(victim, PWD), _login(victim, PWD)
	me.call(USER + "update_password", new_password="Own-Choice-77!", old_password=PWD, logout_all_sessions=1)
	assert _login(victim, PWD) is None and _login(victim, "Own-Choice-77!")
	denied_status = other.s.get(f"{other.base}/api/method/frappe.auth.get_logged_user").status_code
	assert denied_status in (401, 403), "other sessions end with the old password"
	assert "set by the owner" in " ".join(_log(admin, victim, "Credential Change"))


def test_the_user_card_stays_editable(s, victim):
	phone = uniq("+998")
	assert s["sysadmin"].update("User", victim, {"phone": phone})["phone"] == phone


# --------------------------------------------------------------------------- self-approval by another way

def test_requester_cannot_approve_from_any_session_or_interface(admin, s):
	target, me = s["accountant"].user, s["sysadmin"].user
	r = s["sysadmin"].call(ACCESS + "request_access_change", user=target, reason="g45 self", add_roles=["2B Auditor"])
	n = len(_log(admin, target, "Access Change Refused"))
	method = ACCESS + "approve_access_change"
	sessions = [s["sysadmin"], Frappe(user=me, pwd=PWD), Frappe(user=me.upper(), pwd=PWD)]
	tries = [lambda x: x.call(method, name=r["name"]),
	         # naming somebody else as the decider changes nothing
	         lambda x: x.call(method, name=r["name"], decided_by=s["sysadmin2"].user, user=s["sysadmin2"].user, approver=s["sysadmin2"].user),
	         lambda x: _send(x, "POST", f"/api/v2/method/{method}", name=r["name"]),
	         lambda x: x.update(CHANGE, r["name"], {"status": "Applied", "decided_by": s["sysadmin2"].user}),
	         lambda x: x.update(CHANGE, r["name"], {"requested_by": s["sysadmin2"].user})]
	for sess in sessions:
		for t in tries:
			denied(t, sess)
	doc = admin.get(CHANGE, r["name"])
	assert doc["status"] == "Pending" and doc["requested_by"] == me and not doc.get("decided_by")
	assert len(_log(admin, target, "Access Change Refused")) == n + 9  # 3 sessions x 3 ways through the function
	s["sysadmin2"].call(ACCESS + "reject_access_change", name=r["name"], comment="g45 test")


def _parallel(calls):
	out, gate = [None] * len(calls), threading.Barrier(len(calls))

	def run(i):
		gate.wait()
		try:
			out[i] = calls[i]()
		except FrappeError as e:
			out[i] = e

	threads = [threading.Thread(target=run, args=(i,)) for i in range(len(calls))]
	[t.start() for t in threads]
	[t.join() for t in threads]
	return out


def test_parallel_refusals_do_not_damage_the_audit_chain(admin, s, users):
	"""Every refusal is logged; many at once must not look like a deleted or reordered entry."""
	before = {p["entry"] for p in admin.call("twob_core.audit.verify_chain")["problems"]}
	target = s["accountant"].user
	r = s["sysadmin"].call(ACCESS + "request_access_change", user=target, reason="g45 chain", add_roles=["Desk User"])
	sessions = [Frappe(user=users["sysadmin"], pwd=PWD) for _ in range(8)]
	n = len([c for c in _log(admin, target, "Access Change Refused") if r["name"] in c])
	for _ in range(10):
		out = _parallel([(lambda x: lambda: x.call(ACCESS + "approve_access_change", name=r["name"]))(x) for x in sessions])
		assert all(isinstance(x, FrappeError) for x in out)
	s["sysadmin2"].call(ACCESS + "reject_access_change", name=r["name"], comment="g45 chain")
	assert len([c for c in _log(admin, target, "Access Change Refused") if r["name"] in c]) == n + 80
	after = admin.call("twob_core.audit.verify_chain")["problems"]
	assert not {p["entry"] for p in after} - before, after[:5]


def test_parallel_and_repeated_decisions(admin, s, users):
	target, name_key = s["accountant"].user, "name"
	a1, a2 = users["sysadmin"], users["sysadmin2"]
	r = s["sysadmin"].call(ACCESS + "request_access_change", user=target, reason="g45 parallel", add_roles=["Desk User"])
	approve = lambda u: (lambda x: lambda: x.call(ACCESS + "approve_access_change", name=r[name_key]))(Frappe(user=u, pwd=PWD))  # noqa: E731
	try:
		own = _parallel([approve(a1) for _ in range(6)])
		assert all(isinstance(x, FrappeError) for x in own) and admin.get(CHANGE, r["name"])["status"] == "Pending"
		mixed = _parallel([approve(a1) for _ in range(3)] + [approve(a2) for _ in range(5)])
		assert all(isinstance(x, FrappeError) for x in mixed[:3])
		assert sum(not isinstance(x, FrappeError) for x in mixed) == 1, mixed
		again = [c for c in _log(admin, target, "Access Change Applied") if c.startswith(r["name"])]
		assert len(again) == 1
		with pytest.raises(FrappeError):
			s["sysadmin2"].call(ACCESS + "approve_access_change", name=r["name"])  # repeated later
	finally:
		access_change(s["sysadmin"], s["sysadmin2"], target, reason="g45 reset", remove_roles=["Desk User"])


# --------------------------------------------------------------------------- new accounts

def _person(admin, s):
	"""An account without roles; the administrator who created it knows its password."""
	_new(s, PERSON)
	roles = [r["role"] for r in admin.get("User", PERSON)["roles"] if r["role"] not in ("All", "Guest")]
	perms = admin.get_list("User Permission", [["user", "=", PERSON]], ["allow", "for_value"])
	if roles or perms:
		access_change(s["sysadmin"], s["sysadmin2"], PERSON, reason="g45 reset", remove_roles=roles, remove_permissions=perms)
	s["sysadmin"].call(USER + "change_password", user=PERSON, new_password=EVIL)  # allowed: no roles
	return PERSON


@pytest.mark.parametrize("role", ["2B System Administrator", "2B Chief Accountant"])
def test_password_of_the_creator_ends_with_the_first_role(admin, s, role):
	person = _person(admin, s)
	session = _login(person, EVIL)
	assert session
	access_change(s["sysadmin"], s["sysadmin2"], person, add_roles=[role])
	assert _login(person, EVIL) is None
	assert session.s.get(f"{session.base}/api/method/frappe.auth.get_logged_user").status_code in (401, 403)
	access_change(s["sysadmin"], s["sysadmin2"], person, reason="g45 reset", remove_roles=[role])


def test_administrator_role_for_an_existing_user_needs_a_new_password(admin, s):
	person = _person(admin, s)
	access_change(s["sysadmin"], s["sysadmin2"], person, add_roles=["2B Accountant"], add_permissions=[{"allow": "Company", "for_value": COMPANY}])
	own_password(person)
	access_change(s["sysadmin"], s["sysadmin2"], person, add_roles=["2B Sales Manager"])
	assert _login(person, PWD), "one more business role does not touch the own password"
	access_change(s["sysadmin"], s["sysadmin2"], person, add_roles=["2B Company Administrator"])
	assert _login(person, PWD) is None
	access_change(s["sysadmin"], s["sysadmin2"], person, reason="g45 reset",
	              remove_roles=["2B Accountant", "2B Sales Manager", "2B Company Administrator"])


# --------------------------------------------------------------------------- recovery

def _recover(sess, user):
	return sess.call(ACCESS + "request_account_recovery", user=user, reason="g45 lost password")


def _reject_open(admin, s, user):
	for r in admin.get_list(CHANGE, [["user", "=", user], ["status", "=", "Pending"]], ["name", "requested_by"]):
		who = s["sysadmin2"] if r["requested_by"] != s["sysadmin2"].user else s["sysadmin"]
		who.call(ACCESS + "reject_access_change", name=r["name"], comment="g45 test")


@pytest.fixture
def mailbox(admin):
	name = "G45 Test Mailbox"

	off = {"enable_outgoing": 0, "default_outgoing": 0}  # not deleted: the audit trail refers to it
	with Mailbox() as box:
		on = {"email_id": f"noreply@{DOMAIN}", "enable_outgoing": 1, "default_outgoing": 1, "enable_incoming": 0,
		      "smtp_server": "host.docker.internal", "smtp_port": box.port, "use_tls": 0, "use_ssl_for_outgoing": 0,
		      "no_smtp_authentication": 1}
		if admin.exists("Email Account", [["name", "=", name]]):
			admin.update("Email Account", name, on)
		else:
			admin.insert({"doctype": "Email Account", "email_account_name": name, **on})
		try:
			yield box
		finally:
			admin.update("Email Account", name, off)


def test_recovery_needs_two_other_persons_and_only_the_owner_gets_the_link(admin, s, victim, mailbox):
	old = _login(victim, PWD)
	r = _recover(s["sysadmin"], victim)
	try:
		for who in (s["sysadmin"], old, s["coadmin"], s["chief"], admin):  # requester, owner, no right
			denied(who.call, ACCESS + "approve_access_change", name=r["name"])
		assert _login(victim, PWD) and not mailbox.messages, "nothing happens before the approval"
		done = s["sysadmin2"].call(ACCESS + "approve_access_change", name=r["name"], comment="called back, identity checked")
	finally:
		_reject_open(admin, s, victim)
	assert done["status"] == "Applied" and done["link_sent"] and "key" not in json.dumps(done)
	assert _login(victim, PWD) is None
	assert old.s.get(f"{old.base}/api/method/frappe.auth.get_logged_user").status_code in (401, 403)
	mails = mailbox.wait()
	assert [m[0] for m in mails] == [[victim]]
	key = re.search(r"update-password\?key=([0-9a-f]{56})\b", mails[0][1]).group(1)
	guest = Frappe(user=None)
	guest.call(USER + "update_password", new_password="Recovered-By-Owner-5!", key=key)
	assert _login(victim, "Recovered-By-Owner-5!")
	used = Frappe(user=None)
	assert used.s.post(f"{used.base}/api/method/{USER}update_password", json={"new_password": EVIL, "key": key}).status_code == 410
	assert _login(victim, EVIL) is None
	assert any("account recovery" in c and "old sign-in data removed" in c for c in _log(admin, victim, "Access Change Applied"))
	assert any("reset link sent" in c for c in _log(admin, victim, "Credential Change"))


def test_without_mail_the_recovery_changes_nothing(admin, s, victim):
	assert not admin.exists("Email Account", [["default_outgoing", "=", 1]])
	r = _recover(s["sysadmin"], victim)
	try:
		with pytest.raises(FrappeError) as e:
			s["sysadmin2"].call(ACCESS + "approve_access_change", name=r["name"])
		assert "e-mail" in e.value.message
		assert admin.get(CHANGE, r["name"])["status"] == "Pending" and _login(victim, PWD)
	finally:
		_reject_open(admin, s, victim)


def test_who_may_request_a_recovery(admin, s, victim):
	n = len(_log(admin, victim, "Access Change Refused"))
	for who in ("coadmin", "chief", "auditor"):  # a company administrator does not open a system administrator
		denied(_recover, s[who], victim)
	denied(_recover, admin, victim)
	assert len(_log(admin, victim, "Access Change Refused")) == n + 4
	denied(_recover, s["sysadmin"], s["sysadmin"].user.upper())
	denied(_recover, s["coadmin"], s["accountant_tb2"].user)  # other company (G42)
	r = _recover(s["coadmin"], s["accountant"].user)
	denied(s["coadmin_tb2"].call, ACCESS + "approve_access_change", name=r["name"])
	_reject_open(admin, s, s["accountant"].user)


def test_company_administrator_does_not_recover_an_administrator_of_the_same_company(admin, s, mailbox):
	"""Same company, so only the rule about administrator roles stands in the way."""
	person, roles = _person(admin, s), ["2B Company Administrator"]
	access_change(s["sysadmin"], s["sysadmin2"], person, add_roles=roles, add_permissions=[{"allow": "Company", "for_value": COMPANY}])
	own_password(person)
	try:
		denied(_recover, s["coadmin"], person)
		r = _recover(s["sysadmin"], person)
		denied(s["coadmin"].call, ACCESS + "approve_access_change", name=r["name"])
		assert admin.get(CHANGE, r["name"])["status"] == "Pending" and _login(person, PWD)
	finally:
		_reject_open(admin, s, person)
		access_change(s["sysadmin"], s["sysadmin2"], person, reason="g45 reset", remove_roles=roles)


def test_attempt_without_any_right_is_logged(admin, s, victim):
	"""Frappe refuses this before the rule of 2B is reached; the attempt must still be in the trail."""
	n = _refused(admin, victim)
	denied(s["accountant"].update, "User", victim, {"new_password": EVIL})
	assert _refused(admin, victim) == n + 1 and _login(victim, EVIL) is None


def test_parallel_recovery_requests_give_one_request(admin, s, users, victim):
	_reject_open(admin, s, victim)
	sess = [Frappe(user=users[k], pwd=PWD) for k in ("sysadmin", "sysadmin2") for _ in range(4)]
	try:
		_parallel([lambda x=x: _recover(x, victim) for x in sess])
		assert len(admin.get_list(CHANGE, [["user", "=", victim], ["status", "=", "Pending"]])) == 1
	finally:
		_reject_open(admin, s, victim)


def test_forgotten_password_link(admin, s, victim, mailbox):
	"""Self service by e-mail stays for business users; an administrator needs a recovery by two persons."""
	bench_execute(SITE, "twob_core.tests.standard_users.clear_reset_limit")
	n = _refused(admin, victim)
	for user in (victim, s["sales"].user):
		Frappe(user=None).call(USER + "reset_password", user=user)
	mails = mailbox.wait()
	assert [m[0] for m in mails] == [[s["sales"].user]]
	assert _refused(admin, victim) == n + 1 and not admin.get("User", victim).get("reset_password_key")
	assert _login(s["sales"].user, PWD)
