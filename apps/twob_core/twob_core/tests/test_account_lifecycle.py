"""N1 in the bench: the state of an account changes only through the 2B lifecycle, whatever writes the User document.
Ways that the HTTP tests cannot reach: background job, data import, migrate and patches, Administrator in the console,
saving past the checks, the emergency window. Nothing here is committed (commit is patched)."""
from contextlib import contextmanager
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from twob_core.tests.test_company_scope import make_user

SYS = "2B System Administrator"
PERSON = "n1.person@policy.test"


@contextmanager
def as_job():
	frappe.local.job = frappe._dict(job_name="n1 test")
	try:
		yield
	finally:
		frappe.local.job = None


@contextmanager
def flag(name):
	setattr(frappe.flags, name, True)
	try:
		yield
	finally:
		setattr(frappe.flags, name, False)


class TestAccountLifecycle(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._commit = patch.object(frappe.db, "commit")
		self._commit.start()
		make_user(PERSON, ["2B Accountant"])

	def tearDown(self):
		self._commit.stop()
		frappe.local.flags.twob_emergency = None
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def _set(self, value, **flags):
		doc = frappe.get_doc("User", PERSON)
		doc.enabled = value
		doc.flags.update(flags)
		doc.save(ignore_permissions=True)

	def _refused(self, value, **flags):
		with self.assertRaises(frappe.PermissionError):
			self._set(value, **flags)
		self.assertEqual(frappe.db.get_value("User", PERSON, "enabled"), 1 - value)

	def test_every_direct_way_is_refused(self):
		self._refused(0)                                  # Administrator in the console (also `bench disable-user`)
		self._refused(0, ignore_validate=True)            # saving past the checks
		with as_job():
			self._refused(0)                              # background job
		with flag("in_import"):
			self._refused(0)                              # data import
		frappe.db.set_value("User", PERSON, "enabled", 0)
		frappe.clear_cache(user=PERSON)
		for way in ("in_migrate", "in_patch"):
			with flag(way):
				self._refused(1)                          # an update may not bring an account back
		self._refused(1)
		with as_job():
			self._refused(1)

	def test_other_fields_of_a_disabled_account_stay_editable(self):
		frappe.db.set_value("User", PERSON, "enabled", 0)
		doc = frappe.get_doc("User", PERSON)
		doc.phone = "+998901112233"
		doc.save(ignore_permissions=True)
		self.assertEqual(frappe.db.get_value("User", PERSON, ["enabled", "phone"]), (0, "+998901112233"))

	def test_administrator_disables_only_in_an_emergency_window(self):
		from twob_core import lifecycle

		with self.assertRaises(frappe.PermissionError):
			lifecycle.disable_account(PERSON, "no window, no named administrator")
		frappe.local.flags.twob_emergency = {"id": "EMG-N1-TEST", "actions": 0}
		lifecycle.disable_account(PERSON, "emergency: the account was taken over")
		self.assertEqual(frappe.db.get_value("User", PERSON, "enabled"), 0)
		entry = frappe.get_all("TwoB Approval Log", {"reference_name": PERSON, "action": "Account Disabled"}, ["user", "comment"],
		                       order_by="creation desc", limit=1)[0]
		self.assertEqual(entry.user, "Administrator")
		self.assertIn("EMG-N1-TEST", entry.comment)
		self.assertIn("taken over", entry.comment)

	def test_the_emergency_window_keeps_the_last_system_administrator(self):
		"""Inside a window one System Administrator may remain (the PO's rule for a site with only two); never none."""
		from twob_core import lifecycle

		a, b = make_user("n1.sys.a@policy.test", [SYS]), make_user("n1.sys.b@policy.test", [SYS])
		holders = frappe.get_all("Has Role", {"role": SYS, "parenttype": "User", "parent": ["not in", [a, b]]}, pluck="parent")
		frappe.db.set_value("User", {"name": ["in", holders or [""]]}, "enabled", 0)  # rolled back in tearDown
		frappe.local.flags.twob_emergency = {"id": "EMG-N1-TEST", "actions": 0}
		lifecycle.disable_account(a, "emergency: second administrator compromised")
		with self.assertRaises(frappe.PermissionError):
			lifecycle.disable_account(b, "emergency: the last one")
		self.assertEqual(frappe.db.get_value("User", b, "enabled"), 1)

	def test_without_a_window_two_system_administrators_remain(self):
		from twob_core import lifecycle

		a, b, c = (make_user(f"n1.sys.{x}@policy.test", [SYS]) for x in "abc")
		holders = frappe.get_all("Has Role", {"role": SYS, "parenttype": "User", "parent": ["not in", [a, b, c]]}, pluck="parent")
		frappe.db.set_value("User", {"name": ["in", holders or [""]]}, "enabled", 0)
		frappe.set_user(a)
		lifecycle.disable_account(c, "leaves the company")
		with self.assertRaises(frappe.PermissionError):
			lifecycle.disable_account(b, "would leave one")
		with self.assertRaises(frappe.PermissionError):
			lifecycle.disable_account(a, "own account, would leave one")
		frappe.set_user("Administrator")
		self.assertEqual([frappe.db.get_value("User", x, "enabled") for x in (a, b, c)], [1, 1, 0])

	def test_an_approved_enable_does_not_bring_the_roles_back(self):
		"""The engine path itself: enabled again, without business roles, recorded."""
		from twob_core import lifecycle

		frappe.db.set_value("User", PERSON, "enabled", 0)
		removed = lifecycle.apply_enable(PERSON)
		self.assertEqual(frappe.db.get_value("User", PERSON, "enabled"), 1)
		self.assertIn("2B Accountant", removed)
		roles = set(frappe.get_all("Has Role", {"parent": PERSON, "parenttype": "User"}, pluck="role"))
		self.assertFalse({r for r in roles if r.startswith("2B ")})
