"""G40-G42 over HTTP: the audit trail and change history are separated by company, standard roles
cannot be granted to anyone, and a company administrator stays inside their own companies.

Each rule has an allowed and a refused case. Background jobs and the sweep over every test user
are in twob_core/tests/test_company_scope.py (bench run-tests).
"""
import json

import pytest

from frappe_client import FrappeError
from policy_lib import (COMPANY, COMPANY2, DOMAIN, PWD, access_change, denied, one, payment, purchase_invoice, request,
                        uniq)

ACCESS = "twob_core.access."
LOG, VERSION, CHANGE, UP = "TwoB Approval Log", "Version", "TwoB Access Change", "User Permission"


def _form(sess, method, **args):
	"""Desk-style form post; returns the raw response (reportview and file downloads)."""
	data = {k: json.dumps(v) if isinstance(v, (list, dict)) else v for k, v in args.items()}
	return sess.s.post(f"{sess.base}/api/method/{method}", data=data)


def _user(admin, s, key):
	"""A fixed user (Frappe allows 60 new users an hour), without roles and companies."""
	email = f"{key}@{DOMAIN}"
	if not admin.exists("User", [["name", "=", email]]):
		s["sysadmin"].insert({"doctype": "User", "email": email, "first_name": key, "send_welcome_email": 0,
		                      "new_password": PWD, "user_type": "System User"})
	roles = [r for r in _roles(admin, email) if r not in ("All", "Guest")]
	perms = admin.get_list(UP, [["user", "=", email]], ["allow", "for_value"])
	if roles or perms:
		access_change(s["sysadmin"], s["sysadmin2"], email, reason="test reset", remove_roles=roles, remove_permissions=perms)
	assert not _roles(admin, email) - {"All", "Guest"} and not admin.exists(UP, [["user", "=", email]])
	return email


@pytest.fixture
def person(admin, s):
	return _user(admin, s, "g42.person")


def _roles(admin, user):
	return {r["role"] for r in admin.get("User", user)["roles"]}


def _company(c):
	return {"allow": "Company", "for_value": c}


# --------------------------------------------------------------------------- G40 audit trail

@pytest.fixture(scope="module")
def vouchers(admin, s, setup):
	"""One voucher with log entries and one with a change history, per company."""
	out = {}
	for company, who in ((COMPANY, "accountant"), (COMPANY2, "accountant_tb2")):
		pi = purchase_invoice(s[who], 50_000_000, company=company)
		request(s[who], "Purchase Invoice", pi)
		draft = purchase_invoice(s[who], 100_000, company=company)
		s[who].update("Purchase Invoice", draft, {"bill_no": uniq("CHANGED")})
		out[company] = {
			"log_doc": pi, "log": one(admin, LOG, [["reference_name", "=", pi]]),
			"version_doc": draft, "version": one(admin, VERSION, [["ref_doctype", "=", "Purchase Invoice"], ["docname", "=", draft]]),
		}
	return out


ROWS = [(LOG, "log", "reference_name", "log_doc"), (VERSION, "version", "docname", "version_doc")]


@pytest.mark.parametrize("doctype,row,field,doc", ROWS)
@pytest.mark.parametrize("who,own,other", [("auditor", COMPANY, COMPANY2), ("auditor_tb2", COMPANY2, COMPANY)])
def test_audit_rows_follow_the_company(s, vouchers, who, own, other, doctype, row, field, doc):
	mine, theirs, sess = vouchers[own], vouchers[other], s[who]
	f_mine, f_theirs = [[doctype, field, "=", mine[doc]]], [[doctype, field, "=", theirs[doc]]]
	# REST list and single document
	assert sess.get_list(doctype, f_mine) and sess.get(doctype, mine[row])
	assert sess.get_list(doctype, f_theirs) == []
	denied(sess.get, doctype, theirs[row])
	# client API
	assert sess.call("frappe.client.get_value", doctype=doctype, filters=f_mine, fieldname="name")
	assert not sess.call("frappe.client.get_value", doctype=doctype, filters=f_theirs, fieldname="name")
	assert sess.call("frappe.client.get_count", doctype=doctype, filters=f_mine) >= 1
	assert sess.call("frappe.client.get_count", doctype=doctype, filters=f_theirs) == 0
	# Desk list, counter and opening the form
	desk = dict(doctype=doctype, fields=["name", field])
	assert mine[row] in _form(sess, "frappe.desk.reportview.get", filters=f_mine, **desk).text
	assert theirs[row] not in _form(sess, "frappe.desk.reportview.get", filters=f_theirs, **desk).text
	assert _form(sess, "frappe.desk.reportview.get_count", filters=f_theirs, **desk).json()["message"] == 0
	assert _form(sess, "frappe.desk.form.load.getdoc", doctype=doctype, name=mine[row]).status_code == 200
	assert _form(sess, "frappe.desk.form.load.getdoc", doctype=doctype, name=theirs[row]).status_code == 403
	# export (the auditor holds the export right)
	export = dict(desk, file_format_type="CSV", title=doctype)
	ok = _form(sess, "frappe.desk.reportview.export_query", filters=f_mine, **export)
	assert ok.status_code == 200 and mine[doc] in ok.text
	assert theirs[doc] not in _form(sess, "frappe.desk.reportview.export_query", filters=f_theirs, **export).text
	everything = _form(sess, "frappe.desk.reportview.export_query", filters=[], **export)
	assert everything.status_code == 200 and mine[doc] in everything.text and theirs[doc] not in everything.text


@pytest.mark.parametrize("who,own,other", [
	("accountant", COMPANY, COMPANY2), ("accountant_tb2", COMPANY2, COMPANY),
	("director", COMPANY, COMPANY2), ("director_tb2", COMPANY2, COMPANY)])
def test_business_roles_see_only_their_own_log(s, vouchers, who, own, other):
	assert s[who].get_list(LOG, [["reference_name", "=", vouchers[own]["log_doc"]]])
	assert s[who].get_list(LOG, [["reference_name", "=", vouchers[other]["log_doc"]]]) == []
	denied(s[who].get, LOG, vouchers[other]["log"])
	# nothing of another company through the request either
	companies = {r["company"] for r in s[who].get_list("TwoB Approval Request", [], ["company"])}
	assert companies == {own}


def test_group_counts_and_dashboard_numbers_do_not_count_other_companies(s, vouchers):
	r = _form(s["auditor_tb2"], "frappe.desk.listview.get_group_by_count", doctype=LOG,
	          current_filters=[[LOG, "reference_name", "=", vouchers[COMPANY]["log_doc"]]], field="action")
	assert r.status_code == 200 and not r.json().get("message"), r.text[:300]


def test_document_panel_still_shows_the_history_of_a_readable_document(s, vouchers):
	mine = vouchers[COMPANY]["log_doc"]
	st = s["accountant"].call("twob_core.approvals.engine.get_status", doctype="Purchase Invoice", name=mine)
	assert [h["action"] for h in st["history"]] == ["Requested"]
	denied(s["accountant_tb2"].call, "twob_core.approvals.engine.get_status", doctype="Purchase Invoice", name=mine)


def test_only_the_administrator_account_sees_every_change(admin, s, vouchers):
	"""Until G43 a System Administrator also saw them; the role may not open the invoices themselves."""
	for v in vouchers.values():
		assert admin.get(VERSION, v["version"]) and admin.get(LOG, v["log"])
		denied(s["sysadmin"].get, VERSION, v["version"])


def test_access_changes_and_user_permissions_follow_the_company(admin, s):
	tb2 = s["accountant_tb2"].user
	own = s["accountant"].user
	theirs = admin.get_list(CHANGE, [["user", "=", tb2]])
	mine = admin.get_list(CHANGE, [["user", "=", own]])
	assert theirs and mine
	for who in ("coadmin", "auditor"):
		assert s[who].get_list(CHANGE, [["user", "=", tb2]]) == []
		assert s[who].get_list(CHANGE, [["user", "=", own]])
		denied(s[who].get, CHANGE, theirs[0]["name"])
		assert s[who].get(CHANGE, mine[0]["name"])
		assert {r["for_value"] for r in s[who].get_list(UP, [["allow", "=", "Company"]], ["for_value"])} == {COMPANY}
		assert s[who].get_list(LOG, [["reference_doctype", "=", "User"], ["reference_name", "=", tb2]]) == []
		assert s[who].get_list(LOG, [["reference_doctype", "=", "User"], ["reference_name", "=", own]])
		assert s[who].get_list(LOG, [["reference_doctype", "=", "User"], ["reference_name", "=", "Administrator"]]) == []
	assert s["accountant"].get_list(LOG, [["reference_doctype", "=", "User"]]) == []  # no right on access changes
	assert s["sysadmin"].get_list(CHANGE, [["user", "=", tb2]]) and s["coadmin_tb2"].get_list(CHANGE, [["user", "=", tb2]])


# --------------------------------------------------------------------------- G41 standard roles

@pytest.mark.parametrize("role", ["Accounts User", "Accounts Manager", "Stock Manager", "HR Manager", "System Manager",
                                  "system manager"])
def test_standard_roles_are_refused_for_a_user_without_2b_roles(admin, s, role, person):
	for who in ("sysadmin", "sysadmin2"):
		e = denied(s[who].call, ACCESS + "request_access_change", user=person, reason="x", add_roles=[role])
		assert "standard business roles" in e.message
	assert role not in _roles(admin, person)


def test_2b_and_technical_roles_are_still_granted(admin, s, person):
	access_change(s["sysadmin"], s["sysadmin2"], person, add_roles=["2B Accountant", "Desk User"],
	              add_permissions=[_company(COMPANY)])
	assert {"2B Accountant", "Desk User"} <= _roles(admin, person)


@pytest.mark.parametrize("role", ["2B system administrator", "2B SYSTEM ADMINISTRATOR", "2B Company administrator",
                                  "2B System Administrator "])
def test_spelling_of_a_role_does_not_avoid_the_administrator_check(admin, s, role):
	target = s["accountant"].user
	denied(s["coadmin"].call, ACCESS + "request_access_change", user=target, reason="x", add_roles=[role])
	assert not {"2B System Administrator", "2B Company Administrator"} & _roles(admin, target)


def test_roles_cannot_be_written_next_to_the_user_document(admin, s):
	target = s["accountant"].user
	before = _roles(admin, target)
	row = {"doctype": "Has Role", "parent": target, "parenttype": "User", "parentfield": "roles", "role": "2B Director"}
	name = admin.get("User", target)["roles"][0]["name"]
	for sess in (admin, s["sysadmin"], s["coadmin"]):
		denied(sess.insert, row)
		denied(sess.update, "Has Role", name, {"role": "2B Director"})
		# client.insert / client.delete go through the User document: refused by its guard, or (no
		# permlevel-1 right on User.roles) the roles are silently left as they are by Frappe
		for call in (lambda: sess.call("frappe.client.insert", doc=row),
		             lambda: sess.call("frappe.client.delete", doctype="Has Role", name=name)):
			try:
				call()
			except FrappeError as e:
				assert e.status in (403, 404, 417), e
			assert _roles(admin, target) == before, sess.user
	denied(admin.call, "frappe.client.insert", doc=row)


# --------------------------------------------------------------------------- G42 company limit

def _ask(sess, user, **kw):
	return sess.call(ACCESS + "request_access_change", user=user, reason="g42 test", **kw)


def _pending(admin, name):
	return admin.get(CHANGE, name)["status"] == "Pending"


def test_two_company_administrators_manage_their_own_company(admin, s, person):
	access_change(s["coadmin"], s["coadmin2"], person, add_roles=["2B Accountant"], add_permissions=[_company(COMPANY)])
	assert "2B Accountant" in _roles(admin, person)
	access_change(s["coadmin2"], s["coadmin"], person, add_roles=["2B Sales Manager"], remove_roles=["2B Accountant"])
	assert "2B Sales Manager" in _roles(admin, person) and "2B Accountant" not in _roles(admin, person)


def test_company_administrator_cannot_request_for_another_company(admin, s, person):
	tb2, mine = s["accountant_tb2"].user, s["accountant"].user
	for user, kw in (
		(tb2, {"add_roles": ["2B Director"]}),                                              # user of another company
		(tb2, {"remove_roles": ["2B Accountant"]}),
		(tb2, {"add_permissions": [_company(COMPANY)]}),                                    # pulling a user over
		(mine, {"add_permissions": [_company(COMPANY2)]}),                                  # opening another company
		(mine, {"add_permissions": [{"allow": "company", "for_value": COMPANY2.lower()}]}),  # ... by spelling
		(mine, {"remove_permissions": [_company(COMPANY)]}),                                # no company = all companies
		(person, {"add_roles": ["2B Accountant"]}),                                            # role without a company
		(person, {"add_roles": ["2B Accountant"], "add_permissions": [_company(COMPANY2)]}),
		(s["sysadmin2"].user, {"add_roles": ["2B Auditor"]}),                               # unrestricted user
		(s["sysadmin2"].user, {"add_permissions": [_company(COMPANY)]}),                    # ... locked into one company
	):
		denied(_ask, s["coadmin"], user, **kw)
	# the administrator of the other company may do what coadmin may not
	r = _ask(s["coadmin_tb2"], tb2, add_roles=["2B Sales Manager"])
	s["sysadmin"].call(ACCESS + "reject_access_change", name=r["name"], comment="test only")


def test_warehouse_limits_must_belong_to_the_own_company(admin, s, person):
	wh2 = one(admin, "Warehouse", [["company", "=", COMPANY2], ["is_group", "=", 0]])
	wh1 = one(admin, "Warehouse", [["company", "=", COMPANY], ["is_group", "=", 0]])
	base = {"add_roles": ["2B Warehouse Staff"]}
	denied(_ask, s["coadmin"], person, **base, add_permissions=[_company(COMPANY), {"allow": "Warehouse", "for_value": wh2}])
	access_change(s["coadmin"], s["coadmin2"], person, **base,
	              add_permissions=[_company(COMPANY), {"allow": "Warehouse", "for_value": wh1}])
	assert admin.exists(UP, [["user", "=", person], ["for_value", "=", wh1]])


def test_company_administrator_cannot_decide_for_another_company(admin, s):
	tb2 = s["accountant_tb2"].user
	r = _ask(s["sysadmin"], tb2, add_roles=["2B Director"])
	denied(s["coadmin"].call, ACCESS + "approve_access_change", name=r["name"])
	denied(s["coadmin"].call, ACCESS + "reject_access_change", name=r["name"], comment="x")
	assert _pending(admin, r["name"])
	assert s["coadmin_tb2"].call(ACCESS + "reject_access_change", name=r["name"], comment="own company")["status"] == "Rejected"
	assert "2B Director" not in _roles(admin, tb2)


def test_the_limit_is_checked_again_when_the_change_is_approved(admin, s, person):
	"""A request that was inside the company when written is refused once the user also has another company."""
	access_change(s["sysadmin"], s["sysadmin2"], person, add_roles=["2B Accountant"], add_permissions=[_company(COMPANY)])
	r = _ask(s["coadmin"], person, add_roles=["2B Sales Manager"])
	access_change(s["sysadmin"], s["sysadmin2"], person, add_permissions=[_company(COMPANY2)])
	denied(s["coadmin2"].call, ACCESS + "approve_access_change", name=r["name"])    # decider outside
	denied(s["sysadmin2"].call, ACCESS + "approve_access_change", name=r["name"])   # requester now outside
	assert _pending(admin, r["name"]) and "2B Sales Manager" not in _roles(admin, person)
	s["sysadmin2"].call(ACCESS + "reject_access_change", name=r["name"], comment="requester has no right any more")


def test_self_request_is_refused_also_with_other_spelling(s):
	me = s["sysadmin"].user
	for name in (me, me.upper(), me.capitalize()):
		denied(_ask, s["sysadmin"], name, add_roles=["2B Auditor"])


def test_system_administrators_work_across_companies(admin, s, person):
	access_change(s["sysadmin"], s["sysadmin2"], person, add_roles=["2B Auditor"],
	              add_permissions=[_company(COMPANY), _company(COMPANY2)])
	assert len(admin.get_list(UP, [["user", "=", person], ["allow", "=", "Company"]])) == 2


def test_unknown_values_are_refused(s):
	with pytest.raises(FrappeError):
		_ask(s["sysadmin"], s["accountant"].user, add_permissions=[_company("No Such Company")])
