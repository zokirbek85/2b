"""Sprint 1.2 security controls that an HTTP client cannot exercise (bench run-tests --app twob_core).

- Administrator cannot approve, also not from a real background job executed by the RQ worker.
- Administrator cannot activate configuration or decide access changes.
- The audit trail cannot be edited or deleted through the application, and direct SQL tampering
  (update or delete) is detected by the hash-chain verification.
"""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime

from twob_core.access import approve_access_change
from twob_core.tests.test_audit_immutability import database_administrator
from twob_core.approvals.engine import approve, log_event, request_approval
from twob_core.audit import verify_chain
from twob_core.dual_control import activate
from twob_core.tests.test_bypass import CHIEF, _payment, _user, _wait

LOG = "TwoB Approval Log"


def _pending_request():
	pe = _payment()
	frappe.set_user(CHIEF)
	r = request_approval("Payment Entry", pe.name)
	frappe.set_user("Administrator")
	return pe, r["request"]


class TestAdministratorCannotApprove(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		_user()
		frappe.db.commit()

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_administrator_cannot_approve_in_process(self):
		pe, req = _pending_request()
		with self.assertRaises(frappe.PermissionError):
			approve(req)
		self.assertEqual(frappe.db.get_value("TwoB Approval Request", req, "status"), "Pending")
		self.assertEqual(frappe.db.get_value("Payment Entry", pe.name, "docstatus"), 0)

	def test_administrator_cannot_approve_from_background_job(self):
		pe, req = _pending_request()
		frappe.db.commit()
		job = frappe.enqueue("twob_core.tests.jobs.approve_request", queue="short", request=req)
		frappe.db.commit()
		self.assertEqual(_wait(job), "failed")
		result = job.latest_result()
		self.assertIn("PermissionError", (result.exc_string if result else job.exc_info) or "")
		frappe.db.rollback()
		self.assertEqual(frappe.db.get_value("TwoB Approval Request", req, "status"), "Pending")
		self.assertEqual(frappe.db.get_value("Payment Entry", pe.name, "docstatus"), 0)

	def test_administrator_cannot_activate_configuration(self):
		rule = frappe.get_all("TwoB Approval Rule", pluck="name", limit=1)[0]
		with self.assertRaises(frappe.PermissionError):
			activate("TwoB Approval Rule", rule)
		with self.assertRaises(frappe.PermissionError):
			activate("TwoB Security Settings", "TwoB Security Settings")

	def test_administrator_cannot_decide_access_changes(self):
		name = frappe.get_all("TwoB Access Change", pluck="name", limit=1)
		if not name:
			self.skipTest("no access change on this site yet (run tests/policy first)")
		with self.assertRaises(frappe.PermissionError):
			approve_access_change(name[0])


class TestAuditTrailTamperEvidence(IntegrationTestCase):
	def tearDown(self):
		frappe.db.rollback()

	def test_chain_is_intact(self):
		res = verify_chain()
		self.assertTrue(res["ok"], res["problems"][:5])
		self.assertGreater(res["entries"], 0)

	def test_log_cannot_be_edited_or_deleted_through_the_application(self):
		name = frappe.get_all(LOG, pluck="name", limit=1, order_by="creation desc")[0]
		doc = frappe.get_doc(LOG, name)
		doc.comment = "edited"
		with self.assertRaises((frappe.ValidationError, frappe.PermissionError)):
			doc.save(ignore_permissions=True)
		with self.assertRaises((frappe.ValidationError, frappe.PermissionError)):
			frappe.delete_doc(LOG, name, ignore_permissions=True, force=True)
		self.assertTrue(frappe.db.exists(LOG, name))

	def test_chain_order_does_not_depend_on_the_clock(self):
		"""Two refusals at the same moment (the later one gets the lock first) and a clock that goes back
		(time zone changed by the setup wizard) must not look like tampering."""
		before = {p["entry"] for p in verify_chain()["problems"]}
		now = now_datetime()
		names = []
		for clock in (now, add_to_date(now, seconds=-1), add_to_date(now, minutes=-30), add_to_date(now, minutes=-29), now):
			with patch("frappe.model.document.now", return_value=str(clock)):
				names.append(log_event("Access Change Refused", ("User", "Administrator"), comment="clock test").name)
		self.assertFalse({p["entry"] for p in verify_chain()["problems"]} - before)
		order = frappe.get_all(LOG, {"name": ["in", names]}, pluck="name", order_by="creation asc")
		self.assertEqual(order, names)

	def test_direct_sql_update_is_detected(self):
		names = frappe.get_all(LOG, pluck="name", order_by="creation asc", limit=3)
		with database_administrator():  # G55: without removing the triggers it is refused
			frappe.db.sql(f"update `tab{LOG}` set comment='tampered' where name=%s", names[1])
			res = verify_chain()
		self.assertFalse(res["ok"])
		self.assertIn({"entry": names[1], "problem": "entry content changed after it was written"}, res["problems"])

	def test_direct_sql_delete_is_detected(self):
		names = frappe.get_all(LOG, pluck="name", order_by="creation asc", limit=3)
		with database_administrator():
			frappe.db.sql(f"delete from `tab{LOG}` where name=%s", names[1])
			res = verify_chain()
		self.assertFalse(res["ok"])
		self.assertIn(names[2], [p["entry"] for p in res["problems"]])
