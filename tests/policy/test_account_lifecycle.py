"""N1 over HTTP: the state of an account (enabled) changes only through the 2B lifecycle.

Audit finding (security-baseline-audit-g40-g55.md): one 2B System Administrator disabled and enabled any account
alone, also the other System Administrator, and the old roles came back with it. Only Frappe's change history knew.

Rules approved by the Product Owner (D38): disabling is immediate, with a mandatory reason, recorded in the hash-chained
audit trail, and ends sessions, keys and live messages. Enabling is always requested by one administrator and approved by
another of the same companies, within 72 hours; it brings no role back. At least two enabled System Administrators remain;
parallel requests cannot go below that.
"""
import threading

import pytest
from frappe_client import SITE, Frappe, FrappeError
from policy_lib import COMPANY, DOMAIN, PWD, access_change, bench_execute, denied, own_password, uniq

LIFE, ACCESS = "twob_core.lifecycle.", "twob_core.access."
HELP = "twob_core.tests.lifecycle_helpers."
LOG, CHANGE = "TwoB Approval Log", "TwoB Access Change"
SYS = "2B System Administrator"


# --------------------------------------------------------------------------- helpers

def new_person(s, roles=("2B Accountant",), companies=(COMPANY,)):
	mail = f"{uniq('n1')}@{DOMAIN}".lower()
	s["sysadmin"].insert({"doctype": "User", "email": mail, "first_name": "N1", "send_welcome_email": 0, "new_password": PWD,
	                      "user_type": "System User"})
	access_change(s["sysadmin"], s["sysadmin2"], mail, add_roles=list(roles),
	              add_permissions=[{"allow": "Company", "for_value": c} for c in companies])
	own_password(mail)
	return mail


def enabled(admin, user):
	return admin.get("User", user)["enabled"]


def log(admin, user, action):
	return admin.get_list(LOG, [["reference_doctype", "=", "User"], ["reference_name", "=", user], ["action", "=", action]],
	                      ["name", "user", "comment"])


def disable(sess, user, reason="leaves the company"):
	return sess.call(LIFE + "disable_account", user=user, reason=reason)


def ask_enable(sess, user, reason="back from leave"):
	return sess.call(LIFE + "request_account_enable", user=user, reason=reason)["name"]


def approve(sess, name):
	return sess.call(ACCESS + "approve_access_change", name=name, comment="checked")


def business_roles(admin, user):
	return {r["role"] for r in admin.get("User", user)["roles"] if r["role"].startswith("2B ")}


def can_sign_in(user):
	try:
		Frappe(user=user, pwd=PWD)
		return True
	except FrappeError as e:
		assert e.status == 401, e
		return False


def enabled_system_administrators(admin):
	holders = [r["parent"] for r in admin.call("frappe.client.get_list", doctype="Has Role", parent="User",
	                                           filters=[["role", "=", SYS], ["parenttype", "=", "User"]], fields=["parent"], limit_page_length=0)]
	return sorted(u["name"] for u in admin.get_list("User", [["name", "in", holders or [""]], ["enabled", "=", 1]]))


def new_system_administrator(s):
	mail = new_person(s, roles=(SYS,), companies=())
	return mail


def restore_system_administrator(admin, s, user):
	"""Bring a test System Administrator back the way an operator would: enable (two persons), then the role (two persons)."""
	others = [a for a in enabled_system_administrators(admin) if a != user]
	sess = {a: (s[a.split("@")[0]] if a.split("@")[0] in ("sysadmin", "sysadmin2") else Frappe(user=a, pwd=PWD)) for a in others[:2]}
	first, second = list(sess.values())[:2]
	approve(second, ask_enable(first, user, reason="test: restore after the boundary test"))
	access_change(first, second, user, reason="test: restore after the boundary test", add_roles=[SYS])
	own_password(user)


WAYS = {
	"REST": lambda x, u, v: x.update("User", u, {"enabled": v}),
	"client.set_value": lambda x, u, v: x.call("frappe.client.set_value", doctype="User", name=u, fieldname="enabled", value=v),
	"Desk form": lambda x, u, v: x.call("frappe.desk.form.save.savedocs", doc={**x.get("User", u), "enabled": v}, action="Save"),
	"bulk update": lambda x, u, v: x.call("frappe.desk.doctype.bulk_update.bulk_update.submit_cancel_or_update_docs", doctype="User",
	                                      docnames=[u], action="update", data={"enabled": v}),
}


def tried(fn):
	"""Bulk update answers with a list of failures instead of an error."""
	try:
		fn()
	except FrappeError as e:
		return e
	return None


# --------------------------------------------------------------------------- direct changes

@pytest.mark.parametrize("way", WAYS)
def test_one_administrator_does_not_enable_an_account_directly(admin, s, way):
	"""The audit finding: on the old code the account came back with its role, through every way."""
	person = new_person(s)
	bench_execute(SITE, HELP + "set_enabled", email=person, value=0)
	for who in ("sysadmin", "sysadmin2"):
		tried(lambda: WAYS[way](s[who], person, 1))
		assert enabled(admin, person) == 0, f"{who} enabled the account alone through {way}"
	assert not can_sign_in(person)


@pytest.mark.parametrize("way", WAYS)
def test_disabling_goes_through_the_lifecycle_with_a_reason(admin, s, way):
	person = new_person(s)
	tried(lambda: WAYS[way](s["sysadmin"], person, 0))
	assert enabled(admin, person) == 1, f"disabled through {way} without a reason and without an entry"


# --------------------------------------------------------------------------- disable

def test_disabling_is_immediate_recorded_and_ends_every_access(admin, s):
	person = new_person(s)
	session = Frappe(user=person, pwd=PWD)
	bench_execute(SITE, HELP + "give_key", email=person, key=f"n1{uniq('k')}".lower(), secret="n1-old-secret")
	key = admin.get("User", person)["api_key"]
	token = Frappe.with_token(key, "n1-old-secret")
	assert token.call("frappe.auth.get_logged_user") == person
	before = len(log(admin, person, "Account Disabled"))
	r = disable(s["sysadmin"], person, reason="contract ended on 2026-12-18")
	assert r["enabled"] == 0 and enabled(admin, person) == 0
	entry = log(admin, person, "Account Disabled")
	assert len(entry) == before + 1
	assert entry[0]["user"] == s["sysadmin"].user and "contract ended on 2026-12-18" in entry[0]["comment"]
	for attempt in (lambda: session.call("frappe.auth.get_logged_user"), lambda: token.call("frappe.auth.get_logged_user"),
	                lambda: session.get_list("Payment Entry", limit=1)):
		with pytest.raises(FrappeError) as e:
			attempt()
		assert e.value.status in (401, 403)
	assert not can_sign_in(person)
	assert not admin.get("User", person).get("api_key"), "the key was not removed"


@pytest.mark.parametrize("reason", ["", "   ", None])
def test_a_reason_is_mandatory(admin, s, reason):
	person = new_person(s)
	with pytest.raises(FrappeError):
		s["sysadmin"].call(LIFE + "disable_account", user=person, reason=reason)
	assert enabled(admin, person) == 1


def test_who_may_disable(admin, s):
	person = new_person(s)
	for who in ("accountant", "hrm", "chief", "coadmin_tb2"):
		denied(disable, s[who], person)
		assert enabled(admin, person) == 1, who
	assert log(admin, person, "Access Change Refused"), "refusals are recorded"
	denied(disable, s["coadmin"], s["sysadmin2"].user)          # administrators only by a System Administrator
	disable(s["coadmin"], person)                                # the company administrator of the person's company
	assert enabled(admin, person) == 0
	denied(disable, s["coadmin"], person)                        # already disabled: a clear error, no second entry


# --------------------------------------------------------------------------- enable

def test_enabling_needs_a_second_administrator_and_brings_no_role_back(admin, s):
	person = new_person(s)
	disable(s["sysadmin"], person)
	name = ask_enable(s["sysadmin"], person)
	assert enabled(admin, person) == 0, "a request alone enabled the account"
	assert admin.get(CHANGE, name)["status"] == "Pending"
	denied(approve, s["sysadmin"], name)                         # the requester
	assert enabled(admin, person) == 0
	approve(s["sysadmin2"], name)
	assert enabled(admin, person) == 1 and admin.get(CHANGE, name)["status"] == "Applied"
	assert not business_roles(admin, person), "the old roles came back"
	assert log(admin, person, "Account Enabled") and "2B Accountant" in log(admin, person, "Account Enabled")[0]["comment"]
	assert log(admin, person, "Access Change Approved")
	session = Frappe(user=person, pwd=PWD)                       # the owner's own password still works
	denied(session.get_list, "Payment Entry")
	# a role again needs its own two-person access change
	for way in (lambda: s["sysadmin"].update("User", person, {"roles": [{"role": "2B Accountant"}]}),
	            lambda: s["sysadmin"].call("frappe.desk.form.save.savedocs", action="Save",
	                                       doc={**s["sysadmin"].get("User", person), "roles": [{"role": "2B Accountant"}]})):
		tried(way)  # refused, or the rows are dropped by Frappe: either way no role
		assert not business_roles(admin, person)
	access_change(s["sysadmin"], s["sysadmin2"], person, add_roles=["2B Accountant"])
	assert business_roles(admin, person) == {"2B Accountant"}


def test_the_approver_must_hold_the_company_of_the_person(admin, s):
	person = new_person(s)
	disable(s["coadmin"], person)
	name = ask_enable(s["coadmin"], person)
	denied(approve, s["coadmin_tb2"], name)                      # administrator of another company
	assert enabled(admin, person) == 0
	denied(ask_enable, s["coadmin_tb2"], person)                 # nor may they ask
	approve(s["coadmin2"], name)
	assert enabled(admin, person) == 1


def test_wrong_state_and_old_requests_are_refused(admin, s):
	person = new_person(s)
	denied(ask_enable, s["sysadmin"], person)                    # enabled already
	disable(s["sysadmin"], person)
	name = ask_enable(s["sysadmin"], person)
	with pytest.raises(FrappeError):
		ask_enable(s["sysadmin2"], person)                       # one request at a time
	bench_execute(SITE, HELP + "age_request", name=name, hours=73)
	with pytest.raises(FrappeError) as e:
		approve(s["sysadmin2"], name)
	assert "72" in e.value.message
	assert admin.get(CHANGE, name)["status"] == "Expired" and enabled(admin, person) == 0
	with pytest.raises(FrappeError):
		approve(s["sysadmin2"], name)                            # an expired request stays expired
	name = ask_enable(s["sysadmin"], person)                     # a new request is possible
	with pytest.raises(FrappeError):
		s["sysadmin2"].call(ACCESS + "reject_access_change", name=name, comment="")
	s["sysadmin2"].call(ACCESS + "reject_access_change", name=name, comment="not justified")
	assert enabled(admin, person) == 0
	with pytest.raises(FrappeError):
		approve(s["sysadmin2"], name)                            # rejected is final
	assert log(admin, person, "Access Change Rejected")


def test_nobody_enables_the_own_account(admin, s):
	denied(ask_enable, s["sysadmin"], s["sysadmin"].user)
	person = new_person(s)
	disable(s["sysadmin"], person)
	with pytest.raises(FrappeError):
		Frappe(user=person, pwd=PWD)                             # a disabled person cannot sign in to ask


def test_an_employee_status_does_not_change_the_account(admin, s):
	"""ERPNext enables and disables the account linked to an employee from the employee status, past every permission.
	In 2B the link itself is refused, because ERPNext then adds its own role Employee (G41). The status change is refused
	by N1 as well: the bench test saves the account the way ERPNext does (Administrator, ignore_permissions)."""
	person = new_person(s)
	hrm = s["hrm"]
	emp = hrm.insert({"doctype": "Employee", "first_name": "N1", "last_name": uniq("emp"), "gender": "Male", "company": COMPANY,
	                  "date_of_birth": "1990-01-01", "date_of_joining": "2024-01-01", "status": "Active"})["name"]
	denied(hrm.update, "Employee", emp, {"user_id": person})
	assert not admin.get("Employee", emp).get("user_id")
	hrm.update("Employee", emp, {"status": "Left", "relieving_date": "2026-12-18"})
	assert enabled(admin, person) == 1


# --------------------------------------------------------------------------- at least two System Administrators

@pytest.fixture
def only_two(admin, s):
	"""Exactly sysadmin and sysadmin2 enabled; others of earlier tests are disabled first and restored afterwards."""
	keep = {s["sysadmin"].user, s["sysadmin2"].user}
	extra = [a for a in enabled_system_administrators(admin) if a not in keep]
	for a in extra:
		disable(s["sysadmin"], a, reason="test: N1 boundary, restored afterwards")
	assert enabled_system_administrators(admin) == sorted(keep)
	yield
	for a in keep:
		if not enabled(admin, a):
			restore_system_administrator(admin, s, a)
			s[a.split("@")[0]] = Frappe(user=a, pwd=PWD)
	for a in enabled_system_administrators(admin):
		if a not in keep:
			disable(s["sysadmin"], a, reason="test: N1 boundary, temporary administrator")
	for a in extra:
		restore_system_administrator(admin, s, a)


def test_two_system_administrators_always_remain(admin, s, only_two):
	for target in (s["sysadmin2"].user, s["sysadmin"].user):
		e = denied(disable, s["sysadmin"], target)
		assert "two" in e.message.lower()
	assert len(enabled_system_administrators(admin)) == 2
	third = new_system_administrator(s)
	disable(s["sysadmin"], third, reason="temporary administrator leaves")
	assert len(enabled_system_administrators(admin)) == 2


@pytest.mark.parametrize("round_", range(3))
def test_parallel_disabling_never_goes_below_two(admin, s, only_two, round_):
	"""Five requests at the same moment against four System Administrators; a disabled actor's request that was already
	running is refused as well."""
	t1, t2 = new_system_administrator(s), new_system_administrator(s)
	attempts = [(s["sysadmin"].user, t1), (s["sysadmin"].user, t2), (t1, s["sysadmin2"].user), (t2, s["sysadmin2"].user), (t1, t2)]
	sessions = [Frappe(user=actor, pwd=PWD) for actor, _ in attempts]
	done, gate = [], threading.Barrier(len(attempts))

	def run(x, target):
		gate.wait()
		try:
			disable(x, target, reason="test: parallel disabling")
			done.append(target)
		except FrappeError:
			pass

	threads = [threading.Thread(target=run, args=(x, target)) for x, (_, target) in zip(sessions, attempts)]
	for t in threads:
		t.start()
	for t in threads:
		t.join()
	left = enabled_system_administrators(admin)
	assert len(left) >= 2 and s["sysadmin"].user in left, (left, done)
	assert len(done) == len(set(done)) == 4 - len(left), (left, done)
