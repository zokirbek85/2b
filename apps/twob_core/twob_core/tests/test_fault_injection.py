"""Fault injection (Sprint 1.3B / B2) must be inert on any site without allow_tests (production)."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from twob_core import testing


class TestFaultInjectionIsInertWithoutAllowTests(IntegrationTestCase):
	def tearDown(self):
		frappe.cache.delete_value(testing.KEY)

	def test_armed_fault_fires_on_a_test_site(self):
		frappe.cache.set_value(testing.KEY, {"payroll.before_mark_used": "*"})
		with patch.dict(frappe.local.conf, {"allow_tests": 1}):
			self.assertRaises(testing.FaultInjected, testing.maybe_fail, "payroll.before_mark_used", "X")
			testing.maybe_fail("salary_slip.before_submit", "X")  # another point: nothing

	def test_armed_fault_is_ignored_without_allow_tests(self):
		frappe.cache.set_value(testing.KEY, {"payroll.before_mark_used": "*"})
		with patch.dict(frappe.local.conf, {"allow_tests": 0}):
			testing.maybe_fail("payroll.before_mark_used", "X")  # must not raise

	def test_faults_cannot_be_armed_without_allow_tests(self):
		with patch.dict(frappe.local.conf, {"allow_tests": 0}):
			self.assertRaises(frappe.PermissionError, testing.set_fault, "payroll.before_mark_used")
			self.assertRaises(frappe.PermissionError, testing.clear_faults)
		self.assertFalse(frappe.cache.get_value(testing.KEY))
