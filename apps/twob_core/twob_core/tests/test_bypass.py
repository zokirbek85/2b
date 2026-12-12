"""Approval bypass attempts from server-side code paths (bench run-tests --app twob_core).

Covers entry points an HTTP client cannot reach: direct Document.submit() in Python as a privileged
user, ignore_permissions, Administrator (as the scheduler runs), and real background jobs executed
by the RQ worker container. Requires the reference rules on the test company
(twob_core.setup.demo.install_reference_rules).
"""

import time

import frappe
from frappe.tests import IntegrationTestCase

from twob_core.admin_policy import AdminBusinessActionError
from twob_core.approvals import engine
from twob_core.approvals.engine import ApprovalRequiredError

COMPANY = "2B Test Co"
CHIEF = "bench.chief@policy.test"


def _user():
	if not frappe.db.exists("User", CHIEF):
		# test fixture only: the access-change guard is bypassed the same way the engine applies an
		# approved access change (a fresh test site has no two administrators yet)
		frappe.flags.twob_access_apply = True
		u = frappe.get_doc({"doctype": "User", "email": CHIEF, "first_name": "bench chief", "send_welcome_email": 0,
		                    "user_type": "System User", "roles": [{"role": "2B Chief Accountant"}]})
		u.insert(ignore_permissions=True)
		frappe.get_doc({"doctype": "User Permission", "user": CHIEF, "allow": "Company", "for_value": COMPANY,
		                "apply_to_all_doctypes": 1}).insert(ignore_permissions=True)
		frappe.flags.twob_access_apply = False
	return CHIEF


def _payment(ptype="Pay"):
	cash = frappe.get_all("Account", {"company": COMPANY, "account_type": "Cash", "is_group": 0}, pluck="name", limit=1)[0]
	party = {"party_type": "Supplier", "party": "C3 Supplier"} if ptype == "Pay" else {"party_type": "Customer", "party": "P Customer"}
	pe = frappe.get_doc({"doctype": "Payment Entry", "payment_type": ptype, "company": COMPANY, "posting_date": "2026-12-10",
	                     **party, "paid_amount": 1_000_000, "received_amount": 1_000_000,
	                     ("paid_from" if ptype == "Pay" else "paid_to"): cash,
	                     "reference_no": frappe.generate_hash(length=8), "reference_date": "2026-12-10"})
	pe.insert(ignore_permissions=True)
	return pe


def _wait(job, timeout=90):
	end = time.time() + timeout
	while time.time() < end:
		st = job.get_status(refresh=True)
		if st in ("finished", "failed", "stopped", "canceled"):
			return st
		time.sleep(0.5)
	return "timeout"


class TestServerSideBypass(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		assert frappe.db.exists("TwoB Approval Rule", "TBT PE pay"), "install reference rules first"
		_user()
		frappe.db.commit()

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_direct_python_submit_by_privileged_user_is_blocked(self):
		pe = _payment()
		frappe.set_user(CHIEF)
		self.assertTrue(frappe.has_permission("Payment Entry", "submit"))
		with self.assertRaises(ApprovalRequiredError):
			frappe.get_doc("Payment Entry", pe.name).submit()

	def test_ignore_permissions_and_administrator_do_not_bypass(self):
		pe = _payment()
		doc = frappe.get_doc("Payment Entry", pe.name)
		doc.flags.ignore_permissions = True
		with self.assertRaises(AdminBusinessActionError):  # D18: refused before the approval check
			doc.submit()
		# defence in depth: the approval engine refuses it on its own as well
		with self.assertRaises(ApprovalRequiredError):
			engine.check_submit(frappe.get_doc("Payment Entry", pe.name), "before_submit")
		self.assertEqual(frappe.db.get_value("Payment Entry", pe.name, "docstatus"), 0)
		self.assertFalse(frappe.db.exists("GL Entry", {"voucher_no": pe.name}))

	def _run_in_worker(self, user, pe_name):
		frappe.set_user(user)
		job = frappe.enqueue("twob_core.tests.jobs.submit_doc", queue="short", doctype="Payment Entry", name=pe_name)
		frappe.set_user("Administrator")
		frappe.db.commit()
		return _wait(job), job

	def test_background_job_cannot_post_governed_document(self):
		# Administrator = scheduler / system jobs: refused by D18 before the approval check
		for user, exc in ((CHIEF, "ApprovalRequiredError"), ("Administrator", "AdminBusinessActionError")):
			pe = _payment()
			frappe.db.commit()
			status, job = self._run_in_worker(user, pe.name)
			self.assertEqual(status, "failed", user)
			result = job.latest_result()
			self.assertIn(exc, (result.exc_string if result else job.exc_info) or "", user)
			frappe.db.rollback()
			self.assertEqual(frappe.db.get_value("Payment Entry", pe.name, "docstatus"), 0, user)
			self.assertFalse(frappe.db.exists("GL Entry", {"voucher_no": pe.name}))

	def test_background_job_positive_control(self):
		pe = _payment("Receive")  # no rule governs customer receipts
		frappe.db.commit()
		self.assertEqual(self._run_in_worker(CHIEF, pe.name)[0], "finished")
		frappe.db.rollback()
		self.assertEqual(frappe.db.get_value("Payment Entry", pe.name, "docstatus"), 1)
