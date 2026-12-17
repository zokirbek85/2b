"""G54, fail closed on the server side: what cannot be decided is not a yes."""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from twob_core import live

SECRET = "secret-of-company-2"


def broken(*_args, **_kwargs):
	raise ValueError(SECRET)


class TestLiveFailClosed(IntegrationTestCase):
	def setUp(self):
		self.user = "live.closed@policy.test"
		if not frappe.db.exists("User", self.user):
			frappe.get_doc(doctype="User", email=self.user, first_name="Live", send_welcome_email=0).insert(ignore_permissions=True)
		self.asked = json.dumps([["User", self.user]])  # everybody may open the own account
		frappe.set_user(self.user)
		self.logged = []
		logger = patch.object(frappe, "logger", lambda *_a, **_k: type("L", (), {"error": staticmethod(self.logged.append)}))
		logger.start()
		self.addCleanup(logger.stop)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.flags.read_only = False

	def ask(self):
		return live.check(self.asked, json.dumps([self.user, "Administrator"]))

	def assert_closed(self, answer):
		self.assertEqual(answer["documents"], [False])
		self.assertEqual(answer["faults"], 1)
		self.assertTrue(self.logged)
		self.assertNotIn(SECRET, " ".join(self.logged))
		self.assertNotIn(self.user, " ".join(self.logged))

	def test_normal(self):
		self.assertEqual(self.ask(), {"user": self.user, "documents": [True], "users": [self.user]})

	def test_permission_check_fails(self):
		with patch.object(frappe, "has_permission", broken):
			self.assert_closed(self.ask())

	def test_company_rule_fails(self):
		with patch("twob_core.company_scope._condition", broken):
			self.assert_closed(live.check(self.asked))

	def test_company_scope_not_known(self):
		for function in ("user_companies", "visible_users"):
			with patch.object(live, function, broken):
				answer = self.ask()
				self.assert_closed(answer)
				self.assertEqual(answer["users"], [])

	def test_no_limit_must_be_a_fact(self):
		"""The list of permissions in the cache is empty, but the table has a company for this person."""
		real = frappe.db.exists
		with patch.object(frappe.db, "exists", lambda dt, *a, **k: "x" if dt == "User Permission" else real(dt, *a, **k)):
			self.assert_closed(self.ask())

	def test_state_of_the_person_not_known(self):
		with patch.object(frappe.db, "get_value", broken), self.assertRaises(ValueError):
			self.ask()  # an error of the server: the websocket service sends nothing
		with patch.object(frappe.db, "get_value", lambda *_a, **_k: None):
			self.assertEqual(self.ask(), {"user": None})

	def test_unknown_site_uses_the_checked_channel(self):
		with patch.object(frappe, "get_installed_apps", broken):
			self.assertTrue(live._has_2b())
		with patch.object(frappe, "get_installed_apps", lambda: ["frappe", "erpnext"]):
			self.assertFalse(live._has_2b())

	def test_not_ready_without_the_rule(self):
		from twob_core import readiness

		frappe.set_user("Administrator")
		with patch.object(live, "read_status", dict):
			self.assertTrue([p for p in readiness.report()["problems"] if "no signal from the websocket service" in p])

	def test_the_monitor_reports_a_state_once(self):
		frappe.set_user("Administrator")
		frappe.cache.delete_value("twob_live_reported")
		count = lambda: frappe.db.count("Error Log", {"method": live.TITLE})  # noqa: E731
		start = count()
		self.addCleanup(frappe.cache.delete_value, "twob_live_reported")
		with patch.object(live, "read_status", dict):
			self.assertTrue(live.scheduled_check())
			self.assertEqual(count(), start + 1)
			live.scheduled_check()
			self.assertEqual(count(), start + 1)
		with patch.object(live, "problems", list):
			live.scheduled_check()
		with patch.object(live, "read_status", dict):
			live.scheduled_check()
		self.assertEqual(count(), start + 2)
