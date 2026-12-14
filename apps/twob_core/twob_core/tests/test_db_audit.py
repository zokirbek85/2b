"""A5: the MariaDB audit configuration monitor (twob_core.db_audit).

- The live dev configuration passes (FORCE_PLUS_PERMANENT, D21 events, no excluded users, 65535 limit,
  no EVENT privilege, no events, scheduler off).
- Every kind of drift is reported, including a silent server_audit_events change and a re-granted EVENT.
- The hourly job writes drift to the Error Log.
"""

import copy
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from twob_core import db_audit


class TestDbAuditMonitor(IntegrationTestCase):
	def test_live_configuration_passes(self):
		res = db_audit.check()
		self.assertTrue(res["ok"], res["problems"])
		self.assertEqual(res["state"]["plugin_load_option"], "FORCE_PLUS_PERMANENT")
		self.assertFalse(res["state"]["app_user_has_event_privilege"])

	def _drifted(self, **changes):
		state = copy.deepcopy(db_audit.read_state())
		for k, v in changes.items():
			if k in db_audit.EXPECTED or k == "server_audit_events":
				state["variables"][k] = v
			else:
				state[k] = v
		return db_audit.check(state)

	def test_each_drift_is_reported(self):
		cases = {
			"server_audit_logging": "OFF",
			"server_audit_events": "CONNECT",  # the change root can make without a trace in the audit file
			"server_audit_excl_users": "root",
			"server_audit_query_log_limit": "1024",
			"event_scheduler": "ON",
			"server_audit_file_path": "/tmp/elsewhere.log",  # redirect
			"general_log": "ON",
			"plugin_load_option": "ON",
			"plugin_status": None,
			"app_user_has_event_privilege": True,
			"events_in_schema": ["a5_probe"],
		}
		for key, value in cases.items():
			with self.subTest(key=key):
				res = self._drifted(**{key: value})
				self.assertFalse(res["ok"])
				self.assertEqual(len(res["problems"]), 1, res["problems"])

	def test_events_with_select_are_drift(self):
		res = self._drifted(server_audit_events="CONNECT,QUERY_DDL,QUERY_DML,QUERY_DCL")
		self.assertFalse(res["ok"])

	def test_hourly_job_logs_drift(self):
		bad = copy.deepcopy(db_audit.read_state())
		bad["variables"]["server_audit_logging"] = "OFF"
		before = frappe.db.count("Error Log", {"method": db_audit.DRIFT_TITLE})
		with patch.object(db_audit, "read_state", return_value=bad):
			res = db_audit.scheduled_check()
		self.assertFalse(res["ok"])
		self.assertEqual(frappe.db.count("Error Log", {"method": db_audit.DRIFT_TITLE}), before + 1)

	def test_hourly_job_is_registered(self):
		self.assertIn("twob_core.db_audit.scheduled_check", frappe.get_hooks("scheduler_events")["hourly"])
