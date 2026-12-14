"""A5: monitor the MariaDB audit configuration from inside the application (PO decisions D21, A5 rollout).

The expected values are fixed here on purpose (no site setting can relax them). The check reads only
what the application DB user may read: global variables, the plugin table in information_schema, its
own schema privileges and the events in its own schema.

Limits (see docs/security/a5-db-audit-benchmark.md section 6): a DB superuser can change the audit
configuration and could also stop this job's alerts reaching anyone. This monitor catches drift,
mistakes and a re-granted EVENT privilege (bench new-site / restore grant ALL PRIVILEGES). Detecting a
determined superuser needs the external, off-server check of A6.
"""

import json

import frappe
from frappe import _

EXPECTED_EVENTS = frozenset({"CONNECT", "QUERY_DDL", "QUERY_DML_NO_SELECT", "QUERY_DCL"})
EXPECTED = {
	"server_audit_logging": "ON",
	"server_audit_excl_users": "",
	"server_audit_query_log_limit": "65535",
	"event_scheduler": "OFF",
	"server_audit_file_path": "/var/log/mysql/server_audit.log",  # A6: own volume, read by the shipper
	"general_log": "OFF",  # a general log would expose every statement text (and the A6 heartbeat nonce)
}
EXPECTED_LOAD_OPTION = "FORCE_PLUS_PERMANENT"
DRIFT_TITLE = "2B DB audit configuration drift"


def read_state() -> dict:
	"""What the server reports now. Separate from check() so tests can feed drifted states."""
	names = [*EXPECTED, "server_audit_events"]
	rows = frappe.db.sql(
		"show global variables where Variable_name in ({})".format(", ".join(["%s"] * len(names))), names
	)
	variables = {k: (v or "") for k, v in rows}
	plugin = frappe.db.sql(
		"select PLUGIN_STATUS, LOAD_OPTION from information_schema.PLUGINS where PLUGIN_NAME = 'SERVER_AUDIT'"
	)
	user, _sep, host = frappe.db.sql("select current_user()")[0][0].rpartition("@")
	grantee = f"'{user}'@'{host}'"
	schema = frappe.conf.db_name
	event_priv = frappe.db.sql(
		"""select count(*) from information_schema.SCHEMA_PRIVILEGES
		where GRANTEE = %s and TABLE_SCHEMA = %s and PRIVILEGE_TYPE = 'EVENT'""",
		(grantee, schema),
	)[0][0]
	events = frappe.db.sql("select EVENT_NAME from information_schema.EVENTS where EVENT_SCHEMA = %s", schema, pluck=True)
	return {
		"variables": variables,
		"plugin_status": plugin[0][0] if plugin else None,
		"plugin_load_option": plugin[0][1] if plugin else None,
		"app_user_has_event_privilege": bool(event_priv),
		"events_in_schema": list(events),
	}


def check(state: dict | None = None) -> dict:
	state = state if state is not None else read_state()
	problems = []
	if state["plugin_status"] != "ACTIVE":
		problems.append(f"server_audit plugin is not active (status {state['plugin_status']!r})")
	if state["plugin_load_option"] != EXPECTED_LOAD_OPTION:
		problems.append(f"server_audit load option is {state['plugin_load_option']!r}, expected {EXPECTED_LOAD_OPTION}")
	v = state["variables"]
	events = {e.strip().upper() for e in v.get("server_audit_events", "").split(",") if e.strip()}
	if events != EXPECTED_EVENTS:
		problems.append(f"server_audit_events is {sorted(events)}, expected {sorted(EXPECTED_EVENTS)}")
	for name, want in EXPECTED.items():
		if name not in v:
			problems.append(f"{name} is not reported by the server")
		elif str(v[name]).upper() != want.upper():
			problems.append(f"{name} is {v[name]!r}, expected {want!r}")
	if state["app_user_has_event_privilege"]:
		problems.append("the application DB user has the EVENT privilege again (EVENT DDL is not audited)")
	if state["events_in_schema"]:
		problems.append(f"MariaDB events exist in the site schema: {state['events_in_schema']}")
	return {"ok": not problems, "problems": problems, "state": state}


@frappe.whitelist()
def check_config():
	"""Current result, for auditors (same permission as the audit-trail verification)."""
	if not frappe.has_permission("TwoB Approval Log", "read"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	return check()


def scheduled_check():
	"""Hourly: a drift is written to the Error Log. Changing server_audit_events leaves no trace in the
	audit file itself (A5 benchmark section 6), so this check must run often, not only daily."""
	if frappe.conf.db_type not in (None, "mariadb"):
		return
	res = check()
	if not res["ok"]:
		frappe.log_error(title=DRIFT_TITLE, message=json.dumps(res, indent=1, default=str))
	return res
