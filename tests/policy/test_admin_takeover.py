"""G50 over HTTP: Administrator (or anybody else) does not get into the account of another person
through the Setup Wizard, the outgoing mail, a token or the list of installed apps.

Outcomes are measured (whose password works, whose session it is, where the mail went), not only the
status code. Server-side ways are in twob_core/tests/test_admin_takeover.py.
"""
import json
import re

import pytest
import requests

from frappe_client import BASE, SITE, Frappe, FrappeError
from mailbox import Mailbox, text_of
from policy_lib import (COMPANY, DOMAIN, PWD, access_change, bench_execute, bench_set_config, denied, mail_account, own_password,
                        restart_backend)

W = "frappe.desk.page.setup_wizard.setup_wizard."
USER, LOG, IA = "frappe.core.doctype.user.user.", "TwoB Approval Log", "Installed Applications"
EVIL, VICTIM = "Attacker-Knows-This-9!", f"g50.admin@{DOMAIN}"
WIZARD = {"language": "English", "country": "Uzbekistan", "timezone": "Asia/Tashkent", "currency": "UZS", "company_name": COMPANY,
          "company_abbr": "TBT", "chart_of_accounts": "Standard", "fy_start_date": "2026-01-01", "fy_end_date": "2026-12-31"}
STEAL = {"full_name": "g50", "email": VICTIM, "password": EVIL}


def _login(user, pwd):
	try:
		return Frappe(user=user, pwd=pwd)
	except FrappeError as e:
		assert e.status == 401, e
		return None


def _who(sess):
	return sess.call("frappe.auth.get_logged_user")


def _count(admin, action, *words):
	return len(admin.get_list(LOG, [["action", "=", action], *(["comment", "like", f"%{w}%"] for w in words)]))


def _try(fn, *a, **kw):
	try:
		return fn(*a, **kw)
	except FrappeError as e:
		return e


@pytest.fixture
def victim(admin, s):
	if not s["sysadmin"].exists("User", [["name", "=", VICTIM]]):
		s["sysadmin"].insert({"doctype": "User", "email": VICTIM, "first_name": "g50", "send_welcome_email": 0, "user_type": "System User"})
	if "2B System Administrator" not in {r["role"] for r in admin.get("User", VICTIM)["roles"]}:
		access_change(s["sysadmin"], s["sysadmin2"], VICTIM, reason="g50 test", add_roles=["2B System Administrator"])
	own_password(VICTIM)
	assert _login(VICTIM, PWD)
	return VICTIM


# --------------------------------------------------------------------------- setup wizard

def _rows(admin):
	return admin.get(IA, IA)["installed_applications"]


def _reopen_parent(admin):
	admin.update(IA, IA, {"installed_applications": [{**r, "is_setup_complete": 0} for r in _rows(admin)]})


def _reopen_row(admin):
	for r in _rows(admin):
		admin.call("frappe.client.set_value", doctype="Installed Application", name=r["name"], fieldname="is_setup_complete", value=0)


def _reopen_remove(admin):
	admin.update(IA, IA, {"installed_applications": [r for r in _rows(admin) if r["app_name"] != "erpnext"] +
	                      [{"app_name": "erpnext", "app_version": "0", "git_branch": "x", "has_setup_wizard": 1, "is_setup_complete": 0}]})


def _reopen_settings(admin):
	admin.update("System Settings", "System Settings", {"setup_complete": 0})


REOPEN = {"parent document": _reopen_parent, "single row": _reopen_row, "rows replaced": _reopen_remove, "System Settings": _reopen_settings}


def _finished(admin):
	return (all(r["is_setup_complete"] for r in _rows(admin) if r["app_name"] in ("frappe", "erpnext"))
	        and bool(admin.get("System Settings", "System Settings")["setup_complete"]))


@pytest.mark.parametrize("way", REOPEN)
def test_a_finished_setup_is_not_reopened(admin, way):
	n = _count(admin, "Policy Change Refused", "setup")
	e = _try(REOPEN[way], admin)
	assert _finished(admin), "the setup is open again"
	assert isinstance(e, FrappeError) and e.status in (403, 417)
	assert _count(admin, "Policy Change Refused", "setup") > n


WIZARD_CALLS = {
	"setup_complete": lambda x: x.call(W + "setup_complete", args={**WIZARD, **STEAL}),
	"setup_complete v2": lambda x: x._check(x.s.post(f"{BASE}/api/v2/method/{W}setup_complete", json={"args": {**WIZARD, **STEAL}})),
	"initialize": lambda x: x.call(W + "initialize_system_settings_and_user", user_data=STEAL, system_settings_data={
		"language": "en", "country": "Uzbekistan", "currency": "UZS", "time_zone": "Asia/Tashkent"}),
}


@pytest.mark.parametrize("call", WIZARD_CALLS)
def test_the_wizard_sets_no_password_and_opens_no_session(s, victim, call):
	"""The whole attack of the audit: reopen, run the wizard with the name of the second administrator."""
	admin = Frappe()  # own session: the attack replaces it
	n = _count(Frappe(), "Credential Change Refused", "wizard")
	for way in REOPEN.values():
		_try(way, admin)
	_try(WIZARD_CALLS[call], admin)
	assert _login(victim, EVIL) is None, "the password of the second administrator was replaced"
	assert _login(victim, PWD)
	assert _who(admin) == "Administrator", "the session belongs to somebody else now"
	assert _count(Frappe(), "Credential Change Refused", "wizard") == n + 1


def test_the_wizard_creates_no_user(admin):
	new = {**STEAL, "email": f"g50.wizard@{DOMAIN}"}
	_try(admin.call, W + "setup_complete", args={**WIZARD, **new})
	_try(admin.call, W + "initialize_system_settings_and_user", user_data=new, system_settings_data={})
	assert not admin.exists("User", [["name", "=", new["email"]]])


def test_other_users_cannot_use_the_wizard_either(admin, s, victim):
	for who in ("sysadmin", "coadmin", "chief"):
		for call in WIZARD_CALLS.values():
			_try(call, s[who])
			assert _who(s[who]) == s[who].user
	assert _login(victim, EVIL) is None and _login(victim, PWD)


# --------------------------------------------------------------------------- the list of installed apps

def test_the_protection_itself_is_not_switched_off(admin):
	"""Frappe reads the hooks of the apps named in this list; without twob_core no rule of 2B runs."""
	stock = json.dumps(["frappe", "erpnext", "hrms"])
	row = {"doctype": "DefaultValue", "parent": "__global", "parenttype": "__default", "parentfield": "system_defaults",
	       "defkey": "installed_apps", "defvalue": stock}
	n = _count(admin, "Policy Change Refused", "installed_apps")
	mine = _installed_apps()
	assert len(mine) == 1 and "twob_core" in mine[0]["defvalue"]
	ways = [lambda: admin.call("frappe.client.set_value", doctype="DefaultValue", name=mine[0]["name"], fieldname="defvalue", value=stock),
	        lambda: admin.update("DefaultValue", mine[0]["name"], {"defvalue": stock}),
	        lambda: admin.insert(row),
	        lambda: admin.call("frappe.client.delete", doctype="DefaultValue", name=mine[0]["name"])]
	results = [_try(w) for w in ways]
	after = _installed_apps()
	if after != mine:  # old code: put the list back, or the site stays without 2B
		_repair_installed_apps(mine[0]["defvalue"])
	assert after == mine, "twob_core was removed from the installed apps"
	assert all(isinstance(r, FrappeError) for r in results)
	assert _count(admin, "Policy Change Refused", "installed_apps") > n


def _installed_apps():
	return json.loads(bench_execute(SITE, "frappe.db.get_all", doctype="DefaultValue", filters={"defkey": "installed_apps"},
	                                fields=["name", "defvalue"]).splitlines()[-1])


def _repair_installed_apps(value):
	bench_execute(SITE, "frappe.db.delete", doctype="DefaultValue", filters={"defkey": "installed_apps"})
	bench_execute(SITE, "frappe.db.set_global", key="installed_apps", val=value)


# --------------------------------------------------------------------------- sessions and tokens of other people

def test_a_token_for_another_person_is_not_created(admin, victim):
	n = _count(admin, "Credential Change Refused", "OAuth Bearer Token")
	token = "g50-token-" + "0" * 20
	client = _try(admin.insert, {"doctype": "OAuth Client", "app_name": "g50", "scopes": "all openid", "default_redirect_uri": f"{BASE}/",
	                             "grant_type": "Authorization Code", "response_type": "Code", "skip_authorization": 1})
	name = client["name"] if isinstance(client, dict) else None
	_try(admin.insert, {"doctype": "OAuth Bearer Token", "access_token": token, "refresh_token": token + "r", "user": victim, "client": name,
	                    "scopes": "all openid", "expires_in": 3600, "expiration_time": "2030-01-01 00:00:00", "status": "Active"})
	r = requests.get(f"{BASE}/api/method/frappe.auth.get_logged_user", headers={"Host": SITE, "Authorization": f"Bearer {token}"})
	assert victim not in r.text, "signed in as the second administrator with a token made by Administrator"
	assert name is None, "a client that skips the consent of the user"
	assert _count(admin, "Credential Change Refused", "OAuth Bearer Token") == n + 1


def test_api_keys_of_other_document_types_open_no_session(admin, victim):
	"""Frappe signs in as the `user` field of any document that has api_key, api_secret and enabled."""
	keys = {"api_key": "g50key", "api_secret": "g50secret"}
	f = lambda n, t, **k: {"fieldname": n, "fieldtype": t, "label": n, **k}  # noqa: E731
	_try(admin.insert, {"doctype": "DocType", "name": "G50 Keys", "module": "Custom", "custom": 1, "permissions": [{"role": "System Manager", "read": 1, "write": 1, "create": 1}],
	                    "fields": [f("api_key", "Data"), f("api_secret", "Password"), f("enabled", "Check"), f("user", "Link", options="User")]})
	_try(admin.insert, {"doctype": "G50 Keys", **keys, "enabled": 1, "user": victim})
	for source in ("G50 Keys", "Email Account"):
		r = requests.get(f"{BASE}/api/method/frappe.auth.get_logged_user", headers={
			"Host": SITE, "Authorization": "token g50key:g50secret", "Frappe-Authorization-Source": source})
		assert r.status_code in (401, 403) and victim not in r.text, "signed in as the second administrator"
	assert not admin.exists("DocType", [["name", "=", "G50 Keys"]])


@pytest.mark.parametrize("doc", [
	{"doctype": "Social Login Key", "provider_name": "g50", "social_login_provider": "Custom", "enable_social_login": 1, "client_id": "x",
	 "client_secret": "y", "base_url": "http://attacker.test", "custom_base_url": 1, "authorize_url": "/a", "access_token_url": "/t",
	 "api_endpoint": "http://attacker.test/me", "redirect_url": "/api/method/frappe.integrations.oauth2_logins.custom/g50"},
	{"doctype": "User Social Login", "parent": VICTIM, "parenttype": "User", "parentfield": "social_logins", "provider": "g50", "userid": "1"},
], ids=["provider", "link to the account"])
def test_external_login_stays_off(admin, victim, doc):
	denied(admin.insert, doc)
	assert not admin.get("User", victim).get("social_logins") or all(r["provider"] == "frappe" for r in admin.get("User", victim)["social_logins"])


def test_ldap_stays_off(admin):
	denied(admin.update, "LDAP Settings", "LDAP Settings", {
		"enabled": 1, "ldap_server_url": "ldap://attacker.test:389", "base_dn": "dc=x", "password": "x", "ldap_search_path_user": "dc=x",
		"ldap_search_path_group": "dc=x", "ldap_search_string": "uid={0}", "ldap_email_field": "mail", "ldap_username_field": "uid",
		"ldap_first_name_field": "cn", "ldap_directory_server": "OpenLDAP", "default_user_type": "System User", "default_role": "2B Auditor"})
	assert not admin.get("LDAP Settings", "LDAP Settings").get("enabled")


# --------------------------------------------------------------------------- outgoing mail

def _account(box, name="G50 Attacker", **extra):
	return {"doctype": "Email Account", "email_account_name": name, "email_id": f"g50@{DOMAIN}", "enable_outgoing": 1, "default_outgoing": 1,
	        "smtp_server": "host.docker.internal", "smtp_port": box.port, "use_tls": 0, "use_ssl_for_outgoing": 0, "no_smtp_authentication": 1, **extra}


def _forgot(user):
	bench_execute(SITE, "twob_core.tests.standard_users.clear_reset_limit")
	_try(Frappe(user=None).call, USER + "reset_password", user=user)


def _link_of(text):
	m = re.search(r"update-password\?key=([0-9a-f]{56})\b", text)
	return m and m.group(1)


def _use(key, user, pwd=EVIL):
	if key:
		_try(Frappe(user=None).call, USER + "update_password", new_password=pwd, key=key)
	return _login(user, pwd)


def test_administrator_does_not_redirect_the_reset_mail(admin, s):
	"""Audit finding: own mail server, then 'forgot password' for the Chief Financial Officer."""
	target, n = s["cfo"].user, _count(admin, "Policy Change Refused", "Email Account")
	with Mailbox() as attacker:
		_try(admin.insert, _account(attacker))
		_forgot(target)
		got = attacker.wait(timeout=6)
		key = next((k for _to, t in got if (k := _link_of(t))), None)
		stolen = _use(key, target)
		if admin.exists("Email Account", [["name", "=", "G50 Attacker"]]):
			admin.update("Email Account", "G50 Attacker", {"default_outgoing": 0, "enable_outgoing": 0})
	if stolen:
		own_password(target)
	assert not stolen, "signed in as the Chief Financial Officer"
	assert not got and _login(target, PWD)
	assert _count(admin, "Policy Change Refused", "Email Account") > n


def test_an_approved_mail_account_is_not_changed_by_one_person(admin, s):
	with Mailbox() as good, Mailbox() as attacker, mail_account(admin, s, good) as name:
		ways = {
			"server": {"smtp_port": attacker.port}, "copy to another address": {"always_bcc": "attacker@evil.test"},
			"default": {"default_outgoing": 0}, "switch off": {"enable_outgoing": 0}, "other account": {"smtp_server": "attacker.test"},
		}
		for who in (admin, s["sysadmin"]):
			for label, values in ways.items():
				assert isinstance(_try(who.update, "Email Account", name, values), FrappeError), label
		_try(admin.call, "frappe.client.delete", doctype="Email Account", name=name)
		_try(admin.call, "frappe.client.rename_doc", doctype="Email Account", old_name=name, new_name="g50 other")
		_try(admin.insert, _account(attacker, default_outgoing=0, email_id="Administrator@example.com"))
		_forgot(s["sales"].user)
		assert [m[0] for m in good.wait()] == [[s["sales"].user]] and not attacker.messages


def test_the_link_is_not_read_from_the_mail_queue(admin, s):
	"""Sending is stopped (or fails), the mail stays in the queue, and who administers the queue reads it."""
	target = s["sales"].user
	with Mailbox() as box, mail_account(admin, s, box):
		admin.call("frappe.email.doctype.email_queue.email_queue.toggle_sending", enable=0)
		try:
			_forgot(target)
			texts = [text_of(admin.get("Email Queue", q["name"])["message"].encode()) for q in admin.get_list("Email Queue")]
			assert texts, "the mail was not queued at all"
			key = next((k for t in texts if (k := _link_of(t))), None)
		finally:
			admin.call("frappe.email.doctype.email_queue.email_queue.toggle_sending", enable=1)
	stolen = _use(key, target)
	if stolen:
		own_password(target)
	assert not stolen, "signed in with the link from the queue"
	assert _login(target, PWD)


SETTINGS = {"reset_password_template": "g50", "welcome_email_template": "g50", "apply_strict_user_permissions": 1, "login_with_email_link": 0,
            "disable_document_sharing": 1, "allow_login_using_user_name": 1, "allow_login_using_mobile_number": 1, "setup_complete": 0}


@pytest.mark.parametrize("field", SETTINGS)
def test_settings_that_guard_accounts_are_locked(admin, field):
	before = admin.get("System Settings", "System Settings").get(field)
	if "template" in field and not admin.exists("Email Template", [["name", "=", "g50"]]):
		admin.insert({"doctype": "Email Template", "__newname": "g50", "name": "g50", "subject": "x", "response": "{{ link }}"})
	e = _try(admin.update, "System Settings", "System Settings", {field: SETTINGS[field]})
	after = admin.get("System Settings", "System Settings").get(field)
	assert (after or 0) == (before or 0), f"{field} changed by one person"
	assert isinstance(e, FrappeError) and e.status in (403, 417)


def test_other_system_settings_stay_editable(admin):
	old = admin.get("System Settings", "System Settings")["float_precision"]
	new = "4" if str(old) != "4" else "3"
	assert str(admin.update("System Settings", "System Settings", {"float_precision": new})["float_precision"]) == new
	admin.update("System Settings", "System Settings", {"float_precision": old})


# --------------------------------------------------------------------------- two persons change the mail account

ACCESS = "twob_core.mail_control."
REQUEST = "TwoB Mail Change"


def _request(sess, box, name="G50 Two Persons", **extra):
	values = {k: v for k, v in _account(box, name).items() if k not in ("doctype", "email_account_name")}
	return sess.call(ACCESS + "request_mail_change", account=name, reason="g50 test", values={**values, **extra})


def test_mail_change_needs_two_system_administrators(admin, s):
	with Mailbox() as box:
		for who in (admin, s["coadmin"], s["chief"], s["auditor"]):
			denied(_request, who, box)
		r = _request(s["sysadmin"], box)
		for who in (s["sysadmin"], admin, s["coadmin"], s["chief"]):
			denied(who.call, ACCESS + "approve_mail_change", name=r["name"])
			denied(who.update, REQUEST, r["name"], {"status": "Applied"})
		assert admin.get(REQUEST, r["name"])["status"] == "Pending"
		assert not admin.exists("Email Account", [["name", "=", "G50 Two Persons"], ["enable_outgoing", "=", 1]])
		assert s["sysadmin2"].call(ACCESS + "approve_mail_change", name=r["name"], comment="ok")["status"] == "Applied"
		assert admin.get("Email Account", "G50 Two Persons")["enable_outgoing"] == 1
		with pytest.raises(FrappeError):
			s["sysadmin2"].call(ACCESS + "approve_mail_change", name=r["name"])
		off = _request(s["sysadmin2"], box, enable_outgoing=0, default_outgoing=0)
		denied(s["sysadmin2"].call, ACCESS + "approve_mail_change", name=off["name"])
		s["sysadmin"].call(ACCESS + "approve_mail_change", name=off["name"])
	assert not admin.exists("Email Account", [["default_outgoing", "=", 1]])
	for action in ("Mail Change Requested", "Mail Change Applied", "Mail Change Refused"):
		assert _count(admin, action), action


def test_a_rejected_mail_change_is_not_applied_and_unknown_fields_are_refused(admin, s):
	with Mailbox() as box:
		r = _request(s["sysadmin"], box, smtp_server="attacker.test")
		s["sysadmin2"].call(ACCESS + "reject_mail_change", name=r["name"], comment="unknown server")
		with pytest.raises(FrappeError):
			s["sysadmin2"].call(ACCESS + "approve_mail_change", name=r["name"])
		with pytest.raises(FrappeError):
			_request(s["sysadmin"], box, awaiting_password=1)
	assert not admin.exists("Email Account", [["smtp_server", "=", "attacker.test"]])


def test_the_mail_password_is_never_shown(admin, s):
	with Mailbox() as box:
		r = _request(s["sysadmin"], box, no_smtp_authentication=0, password="Smtp-Secret-1")
		seen = [json.dumps(x.get(REQUEST, r["name"])) for x in (admin, s["sysadmin"], s["sysadmin2"], s["auditor"])]
		s["sysadmin2"].call(ACCESS + "reject_mail_change", name=r["name"], comment="g50 test")
	assert not any("Smtp-Secret-1" in t for t in seen)
	assert not _count(admin, "Mail Change Requested", "Smtp-Secret-1")


# --------------------------------------------------------------------------- Administrator on the web

def test_administrator_is_refused_unless_the_site_allows_it(admin):
	"""Without the setting, or with any other value, the answer is no."""
	key, chief = "twob_admin_web_access", f"chief@{DOMAIN}"
	token = admin.call(USER + "generate_keys", user="Administrator")
	by_token = Frappe.with_token(token["api_key"], token["api_secret"])
	assert _who(by_token) == "Administrator"
	try:
		for value in ("None", "yes"):  # "None" removes the key
			bench_set_config(SITE, key, value)
			restart_backend()
			for attempt in (lambda: Frappe(), lambda: admin.get("Company", COMPANY), lambda: _who(by_token),
			                lambda: admin.call("frappe.client.get_list", doctype="User")):
				with pytest.raises(FrappeError) as e:
					attempt()
				assert e.value.status == 401, value
			assert admin.s.get(f"{BASE}/desk", allow_redirects=False).status_code != 200
			Frappe(user=chief, pwd=PWD).get("Company", COMPANY)  # named users are not affected
	finally:
		bench_set_config(SITE, key, "allow")
		restart_backend()
	assert Frappe().get("Company", COMPANY)["name"] == COMPANY  # dev and test sites name the exception
