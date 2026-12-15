"""G45 where an HTTP client cannot look (bench run-tests --app twob_core): background jobs, the server
console, emergency recovery, bootstrap, the e-mailed login link and code that skips permissions.
"""

from unittest.mock import patch

import frappe
from frappe.model.rename_doc import rename_doc
from frappe.tests import IntegrationTestCase
from frappe.utils.password import check_password, update_password

from twob_core import access, credentials, emergency
from twob_core.tests.test_bypass import COMPANY, _wait
from twob_core.tests.test_company_scope import make_user, retire

LOG = "TwoB Approval Log"
EVIL, OWN = "Attacker-Knows-This-9!", "Own-Choice-77!"


def knows(user, pwd):
	try:
		return bool(check_password(user, pwd))
	except frappe.AuthenticationError:
		return False


def logged(user, action):
	return frappe.db.count(LOG, {"reference_doctype": "User", "reference_name": user, "action": action})


class TestCredentials(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.addClassCleanup(retire, *(f"cred.{x}@policy.test" for x in "abc"))

	def setUp(self):
		frappe.set_user("Administrator")
		self.a = make_user("cred.a@policy.test", ["2B System Administrator"])
		self.b = make_user("cred.b@policy.test", ["2B System Administrator"])
		self.biz = make_user("cred.biz@policy.test", ["2B Chief Accountant"], [COMPANY])
		update_password(self.b, OWN)
		update_password(self.biz, OWN)
		frappe.db.commit()
		for u in (self.a, self.b, self.biz):
			frappe.clear_cache(user=u)  # a test that rolled back role changes may have left them cached

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.local.flags.twob_emergency = None
		frappe.db.rollback()

	def _refused(self, user, fn):
		"""Refused, and the refusal stays in the audit trail after the rollback."""
		n = logged(user, credentials.ACTION_REFUSED)
		with self.assertRaises(frappe.PermissionError):
			fn()
		frappe.db.rollback()
		self.assertEqual(logged(user, credentials.ACTION_REFUSED), n + 1)

	def _set(self, user, **flags):
		doc = frappe.get_doc("User", user)
		doc.new_password = EVIL
		doc.flags.update(flags)
		doc.save()

	def test_code_that_skips_permissions_or_validation_is_refused(self):
		for who in (self.a, "Administrator"):
			for target in (self.b, self.biz):
				for flags in ({}, {"ignore_permissions": True}, {"ignore_permissions": True, "ignore_validate": True}):
					frappe.set_user(who)
					self._refused(target, lambda: self._set(target, **flags))
					self.assertTrue(knows(target, OWN) and not knows(target, EVIL))

	def test_background_job_is_refused(self):
		for who in (self.a, "Administrator"):
			frappe.set_user(who)
			n = logged(self.b, credentials.ACTION_REFUSED)
			job = frappe.enqueue("twob_core.tests.jobs.set_password_of", queue="short", user=self.b, password=EVIL)
			self.assertEqual(_wait(job), "failed")
			self.assertIn("PermissionError", job.latest_result().exc_string)
			frappe.db.rollback()
			self.assertEqual(logged(self.b, credentials.ACTION_REFUSED), n + 1)
			self.assertTrue(knows(self.b, OWN) and not knows(self.b, EVIL))

	def test_requester_cannot_approve_in_a_background_job(self):
		frappe.set_user(self.a)
		name = access.request_access_change(user=self.biz, reason="t", add_roles=["2B Director"])["name"]
		frappe.db.commit()
		job = frappe.enqueue("twob_core.tests.jobs.approve_change", queue="short", name=name)
		self.assertEqual(_wait(job), "failed")
		frappe.db.rollback()
		self.assertEqual(frappe.db.get_value("TwoB Access Change", name, "status"), "Pending")
		frappe.set_user(self.b)
		access.reject_access_change(name, "test only")
		frappe.db.commit()

	def test_rename_and_merge_are_refused_everywhere(self):
		for kw in ({"new": "cred.x@policy.test"}, {"new": self.a, "merge": True}):
			self._refused(self.b, lambda: rename_doc("User", self.b, force=True, ignore_permissions=True, **kw))

	def test_emailed_login_link_is_refused_for_administrators(self):
		login = frappe._dict(user=self.b)
		with patch.object(frappe.local, "request", frappe._dict(path="/api/method/frappe.www.login.login_via_key"), create=True):
			self._refused(self.b, lambda: credentials.on_login(login))
			credentials.on_login(frappe._dict(user=self.biz))  # a business user may
		with patch.object(frappe.local, "request", frappe._dict(path="/api/method/login"), create=True):
			credentials.on_login(login)

	def test_reset_link_is_never_handed_to_someone_else(self):
		self._refused(self.b, lambda: frappe.get_doc("User", self.b)._reset_password(send_email=True))
		self._refused(self.biz, lambda: frappe.get_doc("User", self.biz)._reset_password())

	# ----------------------------------------------------------------- console

	def _mail(self):
		sent = []
		return sent, patch.object(credentials, "mail_is_configured", return_value=True), patch.object(
			credentials, "send_link", side_effect=sent.append)

	def test_bootstrap_stops_when_two_system_administrators_exist(self):
		n = logged("Administrator", "Access Change Refused")
		with self.assertRaises(frappe.PermissionError):
			access.bootstrap_admin(self.biz)
		self.assertNotIn("2B System Administrator", frappe.get_roles(self.biz))
		self.assertEqual(logged("Administrator", "Access Change Refused"), n + 1)

	def test_bootstrap_password_only_on_a_test_site(self):
		with patch.object(credentials, "other_system_administrators", return_value=0), patch.dict(frappe.conf, {"allow_tests": 0}):
			with self.assertRaises(frappe.PermissionError):
				access.bootstrap_admin("cred.new@policy.test", password=EVIL)
		self.assertFalse(frappe.db.exists("User", "cred.new@policy.test"))

	def test_emergency_recovery(self):
		make_user("cred.c@policy.test", ["2B System Administrator"])  # with a: two others than b
		with self.assertRaises(frappe.PermissionError):
			emergency.recover_account(self.b)  # no window
		emergency.start("Test Operator", "administrator lost the password, nobody left", "TEST-G45")
		n = logged(self.b, credentials.ACTION_REFUSED)
		with self.assertRaises(frappe.PermissionError):
			emergency.recover_account(self.b)  # two others can do it the normal way
		self.assertEqual(logged(self.b, credentials.ACTION_REFUSED), n + 1)
		self.assertTrue(knows(self.b, OWN))
		with patch.object(credentials, "other_system_administrators", return_value=1):
			with patch.object(credentials, "mail_is_configured", return_value=False), self.assertRaises(frappe.ValidationError):
				emergency.recover_account(self.b)
			self.assertTrue(knows(self.b, OWN))
			sent, mail, link = self._mail()
			actions = logged(self.b, "Emergency Action")
			with mail, link:
				self.assertIsNone(emergency.recover_account(self.b))  # nothing for the operator
		self.assertEqual(sent, [self.b])
		self.assertFalse(knows(self.b, OWN))
		self.assertEqual(logged(self.b, "Emergency Action"), actions + 1)
		self._refused(self.b, lambda: self._set(self.b))  # the window does not open the normal guard
		emergency.finish("test finished")

	def test_emergency_recovery_not_from_web_or_job(self):
		emergency.start("Test Operator", "administrator lost the password, nobody left", "TEST-G45")
		for attr in ("request", "job"):
			with patch.object(frappe.local, attr, frappe._dict(path="/"), create=True), self.assertRaises(frappe.PermissionError):
				emergency.recover_account(self.b)
		emergency.finish("test finished")

	def test_recovery_rights_are_checked_again_when_approved(self):
		"""The requester lost the administrator role in between."""
		frappe.set_user(self.a)
		name = access.request_account_recovery(self.b, "lost")["name"]
		frappe.db.delete("Has Role", {"parent": self.a, "role": "2B System Administrator"})
		frappe.clear_cache(user=self.a)
		c = make_user("cred.c@policy.test", ["2B System Administrator"])
		frappe.set_user(c)
		sent, mail, link = self._mail()
		with mail, link, self.assertRaises(frappe.PermissionError):
			access.approve_access_change(name)
		self.assertFalse(sent)
		self.assertTrue(knows(self.b, OWN))
