"""Sprint 1.2 security gaps 1-4 (PO priorities): dual authorization of approval rules, security
settings and access changes; Administrator hardening; audit trail integrity; DB-level audit.

Bench-side counterparts (background jobs, direct SQL tampering): apps/twob_core/twob_core/tests/test_security.py.
"""
import subprocess
import time

import pytest
from frappe_client import SITE, Frappe, FrappeError
from policy_lib import (COMPANY, DB_CONTAINER, DOMAIN, PWD, activate, bench_set_config, denied, purchase_invoice,
                        request, restart_backend, uniq)


def s_user(key):
	return f"{key}@{DOMAIN}"

ACCESS = "twob_core.access."


def _rule_of(s, bill_prefix):
	pi = purchase_invoice(s["accountant"], 500_000)
	s["accountant"].update("Purchase Invoice", pi, {"bill_no": uniq(bill_prefix)})
	try:
		return request(s["accountant"], "Purchase Invoice", pi)["rule"]
	except FrappeError as e:
		return None if "No approval rule" in e.message else e


# --------------------------------------------------------------------------- 1. approval rules

def test_rule_change_takes_effect_only_after_a_second_person_activates_it(admin, s, setup):
	prefix = uniq("DC")
	name = f"TBT PI dual control {prefix}"
	s["coadmin"].insert({"doctype": "TwoB Approval Rule", "rule_name": name, "company": COMPANY,
	                     "document_type": "Purchase Invoice", "priority": 60, "min_amount": 0,
	                     "condition": f"doc.bill_no and doc.bill_no.startswith('{prefix}')",
	                     "levels": [{"approver_role": "2B Director"}]})
	rule = admin.get("TwoB Approval Rule", name)
	assert rule["activation_status"] == "Pending activation" and not rule.get("active_config")
	assert rule["pending_changed_by"] == s["coadmin"].user
	assert _rule_of(s, prefix) != name  # a saved draft is not effective

	denied(activate, s["coadmin"], "TwoB Approval Rule", name)      # the editor cannot activate
	denied(activate, admin, "TwoB Approval Rule", name)             # Administrator cannot activate
	denied(activate, s["chief"], "TwoB Approval Rule", name)        # not an activator role
	activate(s["sysadmin"], "TwoB Approval Rule", name)
	rule = admin.get("TwoB Approval Rule", name)
	assert rule["activation_status"] == "Active" and rule["activated_by"] == s["sysadmin"].user
	assert _rule_of(s, prefix) == name

	# a later edit (disable) is again pending: the active configuration keeps applying
	s["coadmin"].update("TwoB Approval Rule", name, {"enabled": 0})
	assert admin.get("TwoB Approval Rule", name)["activation_status"] == "Pending activation"
	assert _rule_of(s, prefix) == name
	activate(s["cfo"], "TwoB Approval Rule", name)
	assert _rule_of(s, prefix) != name

	trail = [r["action"] for r in admin.get_list("TwoB Approval Log", [["reference_doctype", "=", "TwoB Approval Rule"],
	         ["reference_name", "=", name]], ["action"], limit=0)]
	assert trail.count("Config Changed") == 2 and trail.count("Config Activated") == 2


def test_engine_owned_activation_fields_cannot_be_forged(admin, s, setup):
	name = f"TBT PI forged {uniq('F')}"
	s["coadmin"].insert({"doctype": "TwoB Approval Rule", "rule_name": name, "company": COMPANY,
	                     "document_type": "Purchase Invoice", "min_amount": 0, "enabled": 0,
	                     "levels": [{"approver_role": "2B Director"}],
	                     "activation_status": "Active", "active_config": '{"enabled": 1}', "activated_by": s["cfo"].user})
	rule = admin.get("TwoB Approval Rule", name)
	assert rule["activation_status"] == "Pending activation" and not rule.get("active_config") and not rule.get("activated_by")


def test_active_rule_cannot_be_deleted(admin, s, setup):
	denied(s["sysadmin"].call, "frappe.client.delete", doctype="TwoB Approval Rule", name="TBT PE pay")
	assert admin.exists("TwoB Approval Rule", [["name", "=", "TBT PE pay"]])


def test_security_settings_change_needs_second_person(admin, s, setup):
	dt = "TwoB Security Settings"
	orig = admin.get(dt, dt)
	assert orig["activation_status"] == "Active"
	active_before = orig["active_config"]
	roles = (orig.get("chart_authority_roles") or "").rstrip("\n")
	s["sysadmin"].update(dt, dt, {"chart_authority_roles": roles + "\n2B Accountant"})
	cur = admin.get(dt, dt)
	assert cur["activation_status"] == "Pending activation" and cur["active_config"] == active_before
	try:
		denied(activate, s["sysadmin"], dt, dt)
		denied(activate, admin, dt, dt)
		activate(s["sysadmin2"], dt, dt)
		assert "2B Accountant" in admin.get(dt, dt)["active_config"]
	finally:
		s["sysadmin2"].update(dt, dt, {"chart_authority_roles": roles})
		activate(s["sysadmin"], dt, dt)
	assert admin.get(dt, dt)["active_config"] == active_before


# --------------------------------------------------------------------------- 2. roles and permissions

@pytest.fixture(scope="module")
def target(s):
	email = f"{uniq('tmp.access')}@{DOMAIN}"
	s["sysadmin"].insert({"doctype": "User", "email": email, "first_name": "tmp access", "send_welcome_email": 0,
	                      "new_password": PWD, "user_type": "System User"})
	return email


def _roles(admin, user):
	return {r["role"] for r in admin.get("User", user)["roles"]}


def test_direct_role_and_user_permission_changes_are_refused_for_everyone(admin, s, target):
	for sess in (s["sysadmin"], admin):
		try:  # refused by the guard, or (no permlevel-1 right on User.roles) silently not applied by Frappe
			sess.update("User", target, {"roles": [{"role": "2B Auditor"}]})
		except FrappeError as e:
			assert e.status in (403, 417), e
		assert "2B Auditor" not in _roles(admin, target)
		denied(sess.insert, {"doctype": "User Permission", "user": target, "allow": "Company", "for_value": COMPANY})
	assert "2B Auditor" not in _roles(admin, target)
	# existing permissions cannot be removed directly either
	up = admin.get_list("User Permission", [["user", "=", s["accountant"].user]], ["name"], limit=1)[0]["name"]
	denied(admin.call, "frappe.client.delete", doctype="User Permission", name=up)


def test_access_change_is_requested_and_approved_by_two_different_administrators(admin, s, target):
	r = s["sysadmin"].call(ACCESS + "request_access_change", user=target, reason="new auditor",
	                       add_roles=["2B Auditor"], add_permissions=[{"allow": "Company", "for_value": COMPANY}])
	assert "2B Auditor" not in _roles(admin, target)  # nothing changes before approval
	denied(s["sysadmin"].call, ACCESS + "approve_access_change", name=r["name"])  # requester
	denied(admin.call, ACCESS + "approve_access_change", name=r["name"])          # Administrator
	denied(s["chief"].call, ACCESS + "approve_access_change", name=r["name"])     # not an administrator
	res = s["sysadmin2"].call(ACCESS + "approve_access_change", name=r["name"], comment="ok")
	assert res["status"] == "Applied"
	assert "2B Auditor" in _roles(admin, target)
	assert admin.exists("User Permission", [["user", "=", target], ["allow", "=", "Company"], ["for_value", "=", COMPANY]])
	ch = admin.get("TwoB Access Change", r["name"])
	assert ch["requested_by"] == s["sysadmin"].user and ch["decided_by"] == s["sysadmin2"].user
	trail = [x["action"] for x in admin.get_list("TwoB Approval Log", [["reference_doctype", "=", "User"],
	         ["reference_name", "=", target]], ["action"], limit=0)]
	assert {"Access Change Requested", "Access Change Approved", "Access Change Applied"} <= set(trail)


def test_requester_target_and_self_cannot_decide(admin, s, target):
	denied(s["sysadmin"].call, ACCESS + "request_access_change", user=s["sysadmin"].user, reason="me",
	       add_roles=["2B Auditor"])
	for affected, other in (("sysadmin", "coadmin"), ("coadmin", "sysadmin")):
		user = s[affected].user
		r = s["sysadmin2"].call(ACCESS + "request_access_change", user=user, reason="extra role", add_roles=["2B Auditor"])
		for act in ("approve", "reject"):
			e = denied(s[affected].call, f"{ACCESS}{act}_access_change", name=r["name"], comment="mine")
			assert "affected user" in e.message
		if affected == "sysadmin":  # G42: a company administrator does not decide about a user of all companies
			denied(s[other].call, ACCESS + "reject_access_change", name=r["name"], comment="not needed")
		else:
			s[other].call(ACCESS + "reject_access_change", name=r["name"], comment="not needed")
		assert "2B Auditor" not in _roles(admin, user)


def test_company_administrator_cannot_grant_administrator_roles(admin, s, target):
	denied(s["coadmin"].call, ACCESS + "request_access_change", user=target, reason="promote",
	       add_roles=["2B System Administrator"])
	denied(s["chief"].call, ACCESS + "request_access_change", user=target, reason="x", add_roles=["2B Accountant"])
	denied(admin.call, ACCESS + "request_access_change", user=target, reason="x", add_roles=["2B Accountant"])


def test_2b_users_get_no_standard_business_roles_but_technical_roles_are_allowed(admin, s, target):
	for role in ("Accounts User", "Accounts Manager", "Stock Manager", "System Manager", "HR Manager"):
		e = denied(s["sysadmin"].call, ACCESS + "request_access_change", user=target, reason="x", add_roles=[role])
		assert "standard business roles" in e.message
	r = s["sysadmin"].call(ACCESS + "request_access_change", user=target, reason="desk access", add_roles=["Desk User"])
	assert s["sysadmin2"].call(ACCESS + "approve_access_change", name=r["name"])["status"] == "Applied"
	assert {"2B Auditor", "Desk User"} <= _roles(admin, target)
	# and no 2B test user holds any role outside 2B + technical + automatic roles
	technical = {"Desk User", "All", "Guest"}
	for key in ("accountant", "chief", "cfo", "wm", "ws", "hrm", "sysadmin", "coadmin", "auditor", "api"):
		extra = {r for r in _roles(admin, s[key].user) if not r.startswith("2B ")} - technical
		assert not extra, (key, extra)


def test_rights_of_2b_roles_cannot_be_changed_at_runtime(admin, s):
	for sess in (admin, s["sysadmin"]):
		denied(sess.insert, {"doctype": "Custom DocPerm", "parent": "Journal Entry", "parenttype": "DocType",
		                     "parentfield": "permissions", "role": "2B Accountant", "permlevel": 0, "read": 1, "cancel": 1})
	denied(admin.call, "frappe.core.page.permission_manager.permission_manager.update", doctype="Journal Entry",
	       role="2B Accountant", permlevel=0, ptype="delete", value=1)
	denied(admin.call, "frappe.core.page.permission_manager.permission_manager.add", parent="Salary Slip",
	       role="2B Accountant", permlevel=0)


# --------------------------------------------------------------------------- 3. Administrator hardening

def _admin_logs(admin, action):
	return admin.get_list("TwoB Approval Log", [["reference_doctype", "=", "User"], ["reference_name", "=", "Administrator"],
	                      ["action", "=", action]], ["name"], limit=0)


def test_administrator_web_sessions_are_logged_and_can_be_disabled(admin):
	n = len(_admin_logs(admin, "Administrator Session"))
	Frappe()  # a new Administrator login
	assert len(_admin_logs(admin, "Administrator Session")) == n + 1
	bench_set_config(SITE, "twob_admin_web_access", "deny")
	try:
		restart_backend()  # production sets the key in site_config before start
		with pytest.raises(FrappeError) as e:
			Frappe()                                   # login refused
		assert e.value.status == 401
		with pytest.raises(FrappeError) as e:
			admin.get("Company", COMPANY)              # an existing Administrator session is refused too
		assert e.value.status == 401
		Frappe(user=s_user("chief"), pwd=PWD).get("Company", COMPANY)  # named users are unaffected
	finally:
		bench_set_config(SITE, "twob_admin_web_access", "allow")
		restart_backend()
	again = Frappe()
	again.get("Company", COMPANY)
	assert len(_admin_logs(again, "Administrator Session Refused")) >= 1


# --------------------------------------------------------------------------- 4. audit trail and DB access

def test_audit_trail_hash_chain_verifies(s):
	res = s["auditor"].call("twob_core.audit.verify_chain")
	assert res["ok"], res["problems"][:5]
	assert res["entries"] > 0


def test_audit_log_is_immutable_through_the_api(admin, s):
	name = admin.get_list("TwoB Approval Log", [], ["name"], limit=1)[0]["name"]
	denied(admin.update, "TwoB Approval Log", name, {"comment": "edited"})
	with pytest.raises(FrappeError):
		admin.call("frappe.client.delete", doctype="TwoB Approval Log", name=name)


def test_direct_database_access_is_written_to_the_db_audit_log():
	marker = uniq("twob_db_audit_probe").replace("-", "_")
	q = f"select '{marker}' from dual"
	run = subprocess.run(["docker", "exec", DB_CONTAINER, "sh", "-c", f'mariadb -uroot -p"$MYSQL_ROOT_PASSWORD" -e "{q}"'],
	                     capture_output=True, text=True, timeout=60)
	assert run.returncode == 0, run.stderr
	ddl = f"create table if not exists mysql.{marker} (id int); drop table mysql.{marker}"
	subprocess.run(["docker", "exec", DB_CONTAINER, "sh", "-c", f'mariadb -uroot -p"$MYSQL_ROOT_PASSWORD" -e "{ddl}"'],
	               capture_output=True, text=True, timeout=60, check=True)
	time.sleep(1)
	log = subprocess.run(["docker", "exec", DB_CONTAINER, "sh", "-c",
	                      f"grep -h {marker} /var/log/mysql/server_audit.log* || true"], capture_output=True, text=True)
	lines = log.stdout.splitlines()
	assert any("root" in ln and "create table" in ln.lower() for ln in lines), lines[-5:]
	assert any("root" in ln and "drop table" in ln.lower() for ln in lines), lines[-5:]
	plugin = subprocess.run(["docker", "exec", DB_CONTAINER, "sh", "-c",
	                         'mariadb -uroot -p"$MYSQL_ROOT_PASSWORD" -N -e "show global variables like \'server_audit_logging\'"'],
	                        capture_output=True, text=True)
	assert "ON" in plugin.stdout


# --------------------------------------------------------------------------- A5: audit of every DB user (dev rollout)

AUDIT_LOG = "/var/log/mysql/server_audit.log"  # A6: own volume


def _site_db_credentials():
	"""The application DB user of the site under test (read from the backend container, never printed)."""
	import json

	from policy_lib import BACKEND

	cfg = json.loads(subprocess.run(["docker", "exec", BACKEND, "cat", f"sites/{SITE}/site_config.json"],
	                                capture_output=True, text=True, check=True).stdout)
	return cfg["db_name"], cfg["db_password"]


def _as_app_user(sql):
	user, pwd = _site_db_credentials()
	return subprocess.run(["docker", "exec", "-e", f"MYSQL_PWD={pwd}", DB_CONTAINER, "mariadb", f"-u{user}", user,
	                       "-N", "-e", sql], capture_output=True, text=True, timeout=60)


def _as_root(sql):
	return subprocess.run(["docker", "exec", DB_CONTAINER, "sh", "-c", 'mariadb -uroot -p"$MYSQL_ROOT_PASSWORD" -N -e "$0"', sql],
	                      capture_output=True, text=True, timeout=60)


def _audit_lines(marker):
	time.sleep(1)
	out = subprocess.run(["docker", "exec", DB_CONTAINER, "sh", "-c", f'grep -h -F -- "$0" {AUDIT_LOG}* || true', marker],
	                     capture_output=True, text=True)
	return out.stdout.splitlines()


def test_application_db_user_changes_are_audited_but_selects_are_not(admin):
	user, _pwd = _site_db_credentials()
	marker = uniq("a5app").replace("-", "_")
	todo = admin.insert({"doctype": "ToDo", "description": marker})
	admin.update("ToDo", todo["name"], {"description": marker + "_upd"})
	lines = _audit_lines(marker)
	assert any(f",{user}," in ln and "INSERT INTO `tabToDo`" in ln for ln in lines), lines[-5:]
	assert any(f",{user}," in ln and "UPDATE `tabToDo`" in ln and marker + "_upd" in ln for ln in lines), lines[-5:]
	# a SELECT that names the marker (by the application user and by root) is not logged
	sel = uniq("a5select").replace("-", "_")
	assert _as_app_user(f"select '{sel}' from dual").returncode == 0
	assert _as_root(f"select '{sel}' from dual").returncode == 0
	assert _audit_lines(sel) == []


def test_application_db_user_cannot_change_evade_or_read_the_audit():
	attempts = {
		"SET GLOBAL server_audit_logging=OFF": "1227",
		"SET GLOBAL server_audit_excl_users='x'": "1227",
		"SET GLOBAL server_audit_events='CONNECT'": "1227",
		"SET SESSION sql_log_off=1": "1227",
		"UNINSTALL PLUGIN server_audit": "1142",
		"SET GLOBAL event_scheduler=ON": "1227",
		"CREATE EVENT a5_probe_event ON SCHEDULE EVERY 1 DAY DO SELECT 1": "1044",  # EVENT revoked (A5)
	}
	for sql, code in attempts.items():
		run = _as_app_user(sql)
		assert run.returncode != 0 and f"ERROR {code}" in run.stderr, (sql, run.stderr)
	read = _as_app_user(f"select load_file('{AUDIT_LOG}') is null")
	assert read.returncode == 0 and read.stdout.strip() == "1", read.stdout


def test_audit_plugin_cannot_be_uninstalled_even_by_root():
	run = _as_root("UNINSTALL PLUGIN server_audit")
	if run.returncode == 0:  # regression: put the audit back before failing
		_as_root("INSTALL SONAME 'server_audit'")
	assert run.returncode != 0 and "ERROR 1702" in run.stderr, run.stderr
	assert "FORCE_PLUS_PERMANENT" in _as_root(
		"select LOAD_OPTION from information_schema.PLUGINS where PLUGIN_NAME='SERVER_AUDIT'").stdout


def test_db_audit_configuration_monitor_reports_no_drift(s):
	res = s["auditor"].call("twob_core.db_audit.check_config")
	assert res["ok"], res["problems"]
