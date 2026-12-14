"""D18: Administrator never performs business actions; emergency access is recorded, never a bypass.

Runs in-process as Administrator with no web request and no job, i.e. the server-console context.
Web/REST and background-job paths are covered here (worker) and in tests/policy/test_admin_policy.py.
"""

import json

import frappe
from frappe.tests import IntegrationTestCase

from twob_core import admin_policy, emergency
from twob_core.admin_policy import AdminBusinessActionError
from twob_core.tests.test_bypass import CHIEF, _payment, _user, _wait

LOG = "TwoB Approval Log"


def _logs(action, name=None):
	f = {"action": action} | ({"reference_name": name} if name else {})
	return frappe.get_all(LOG, filters=f, fields=["name", "comment", "user", "reference_doctype"], order_by="creation")


class TestAdministratorBusinessBan(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		_user()
		frappe.db.commit()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.local.flags.twob_emergency = None

	def test_hooks_are_registered_for_every_doctype(self):
		hooks = frappe.get_hooks("doc_events")["*"]
		for event in ("before_submit", "before_cancel", "before_update_after_submit"):
			self.assertIn("twob_core.admin_policy.block_admin_business_action", hooks[event], event)
		self.assertEqual(hooks["before_submit"][0], "twob_core.admin_policy.block_admin_business_action")

	def test_every_business_document_type_is_refused(self):
		"""All submittable document types of the business modules (and governed / deletion types)."""
		types = frappe.get_all("DocType", filters={"is_submittable": 1, "istable": 0}, pluck="name")
		business = [t for t in types if admin_policy.is_business_doctype(t)]
		self.assertGreaterEqual(len(business), 120, len(business))
		for t in ("Journal Entry", "Payment Entry", "Sales Invoice", "Purchase Invoice", "Stock Entry", "Asset",
		          "Payroll Entry", "Salary Slip", "Salary Structure", "Purchase Order", "Sales Order", "Work Order",
		          "Expense Claim", "Transaction Deletion Record", "Period Closing Voucher", "Budget"):
			self.assertIn(t, business)
		for t in business:
			doc = frappe.new_doc(t)
			doc.name = f"probe-{t}"
			for event in admin_policy.ACTIONS:
				with self.assertRaises(AdminBusinessActionError, msg=f"{t} {event}"):
					admin_policy.block_admin_business_action(doc, event)
		# discard the refusal entries queued by the probes (they are not real attempts)
		frappe.db.after_rollback.reset()
		frappe.db.after_commit.reset()
		# a named user is not affected by this guard (their rights and approvals apply as usual)
		frappe.set_user(CHIEF)
		admin_policy.block_admin_business_action(frappe.new_doc("Journal Entry"), "before_submit")

	def test_technical_scheduler_documents_are_not_business(self):
		for t in admin_policy.TECHNICAL_DOCTYPES:
			if frappe.db.exists("DocType", t):
				self.assertFalse(admin_policy.is_business_doctype(t), t)
				admin_policy.block_admin_business_action(frappe.new_doc(t), "before_submit")
		for t in ("Note", "ToDo", "System Settings"):
			self.assertFalse(admin_policy.is_business_doctype(t))

	def test_real_submit_cancel_and_change_are_refused_in_process(self):
		pe = _payment("Receive")  # no approval rule applies to customer receipts
		with self.assertRaises(AdminBusinessActionError):
			frappe.get_doc("Payment Entry", pe.name).submit()
		self.assertEqual(frappe.db.get_value("Payment Entry", pe.name, "docstatus"), 0)
		self.assertFalse(frappe.db.exists("GL Entry", {"voucher_no": pe.name}))
		# posted by a named user, then Administrator tries to cancel / change it
		frappe.set_user(CHIEF)
		frappe.get_doc("Payment Entry", pe.name).submit()
		frappe.set_user("Administrator")
		with self.assertRaises(AdminBusinessActionError):
			frappe.get_doc("Payment Entry", pe.name).cancel()
		doc = frappe.get_doc("Payment Entry", pe.name)
		doc.party_name = "changed by Administrator"  # an allow-on-submit field
		with self.assertRaises(AdminBusinessActionError):
			doc.save()
		self.assertEqual(frappe.db.get_value("Payment Entry", pe.name, "docstatus"), 1)

	def test_refusal_is_recorded_after_rollback(self):
		pe = _payment("Receive")
		frappe.db.commit()
		with self.assertRaises(AdminBusinessActionError):
			frappe.get_doc("Payment Entry", pe.name).submit()
		frappe.db.rollback()
		rows = _logs("Administrator Action Refused", pe.name)
		self.assertEqual(len(rows), 1)
		self.assertIn("submit refused (console)", rows[0].comment)

	def test_background_job_as_administrator_is_refused(self):
		pe = _payment("Receive")
		frappe.db.commit()
		job = frappe.enqueue("twob_core.tests.jobs.submit_doc", queue="short", doctype="Payment Entry", name=pe.name)
		frappe.db.commit()
		self.assertEqual(_wait(job), "failed")
		result = job.latest_result()
		self.assertIn("AdminBusinessActionError", (result.exc_string if result else job.exc_info) or "")
		frappe.db.rollback()
		self.assertEqual(frappe.db.get_value("Payment Entry", pe.name, "docstatus"), 0)
		self.assertTrue(any("background job" in r.comment for r in _logs("Administrator Action Refused", pe.name)))

	def test_named_user_job_still_posts(self):
		"""Positive control: the same job as a named user posts the ungoverned receipt."""
		pe = _payment("Receive")
		frappe.db.commit()
		frappe.set_user(CHIEF)
		job = frappe.enqueue("twob_core.tests.jobs.submit_doc", queue="short", doctype="Payment Entry", name=pe.name)
		frappe.set_user("Administrator")
		frappe.db.commit()
		self.assertEqual(_wait(job), "finished")
		frappe.db.rollback()
		self.assertEqual(frappe.db.get_value("Payment Entry", pe.name, "docstatus"), 1)

	def test_system_posting_routines_are_exempt(self):
		"""A system routine recognised by the engine (here: exchange gain/loss booking) is not refused by
		D18; the engine checks the approval behind it. The routine is simulated by its module and name."""
		je = frappe.new_doc("Journal Entry")
		scope = {"__name__": "erpnext.accounts.utils", "block": admin_policy.block_admin_business_action, "je": je}
		exec("def create_gain_loss_journal():\n\tblock(je, 'before_submit')\n", scope)  # noqa: S102
		scope["create_gain_loss_journal"]()  # does not raise
		with self.assertRaises(AdminBusinessActionError):
			admin_policy.block_admin_business_action(je, "before_submit")

	def test_administrator_has_no_chart_of_accounts_authority(self):
		from twob_core.guards import chart_authority_roles, has_chart_authority

		self.assertFalse(has_chart_authority("Administrator"))
		self.assertNotIn("System Manager", chart_authority_roles())
		parent = frappe.get_all("Account", {"company": "2B Test Co", "is_group": 1, "root_type": "Expense"}, pluck="name",
		                        limit=1)[0]
		acc = frappe.get_doc({"doctype": "Account", "account_name": f"D18 group {frappe.generate_hash(length=5)}",
		                      "company": "2B Test Co", "parent_account": parent, "is_group": 1})
		with self.assertRaises(frappe.PermissionError):
			acc.insert()


class TestEmergencyAccess(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		_user()
		frappe.db.commit()

	def tearDown(self):
		frappe.local.flags.twob_emergency = None
		frappe.local.request = None
		frappe.local.job = None

	def test_window_needs_operator_reason_and_ticket(self):
		for kw in ({"operator": "", "reason": "x" * 30, "ticket": "INC-1"},
		           {"operator": "Ops", "reason": "too short", "ticket": "INC-1"},
		           {"operator": "Ops", "reason": "x" * 30, "ticket": ""}):
			self.assertRaises(frappe.ValidationError, emergency.start, **kw)
		self.assertIsNone(emergency.current())

	def test_window_is_console_only(self):
		frappe.local.request = object()
		self.assertRaises(frappe.PermissionError, emergency.start, "Ops", "x" * 30, "INC-2")
		frappe.local.request = None
		frappe.local.job = frappe._dict(name="x")
		self.assertRaises(frappe.PermissionError, emergency.start, "Ops", "x" * 30, "INC-2")
		frappe.local.job = None
		frappe.set_user(CHIEF)
		self.assertRaises(frappe.PermissionError, emergency.start, "Ops", "x" * 30, "INC-2")
		frappe.set_user("Administrator")

	def test_window_records_everything_and_bypasses_nothing(self):
		w = emergency.start(operator="D18 test operator", reason="repair a broken print setting (test)", ticket="INC-D18")
		started = [r for r in _logs("Emergency Access Started") if w["id"] in (r.comment or "")]
		self.assertEqual(len(started), 1)  # committed on its own
		self.assertRaises(frappe.ValidationError, emergency.start, "Ops", "x" * 30, "INC-3")  # one window
		note = frappe.get_doc({"doctype": "Note", "title": f"D18 {w['id']}", "content": "technical fix"}).insert()
		acts = [r for r in _logs("Emergency Action", note.name) if w["id"] in r.comment]
		self.assertEqual(len(acts), 1)
		# no business bypass inside the window
		pe = _payment("Receive")
		with self.assertRaises(AdminBusinessActionError):
			frappe.get_doc("Payment Entry", pe.name).submit()
		from twob_core.approvals.engine import assert_can_act

		self.assertRaises(frappe.PermissionError, assert_can_act, frappe._dict(name="x"), "Administrator")
		self.assertIn(w["id"], emergency.open_windows())
		self.assertRaises(frappe.ValidationError, emergency.finish, "")
		emergency.finish("print setting repaired")
		self.assertNotIn(w["id"], emergency.open_windows())
		fin = [json.loads(r.comment) for r in _logs("Emergency Access Finished") if w["id"] in (r.comment or "")]
		self.assertEqual(len(fin), 1)
		self.assertGreaterEqual(fin[0]["actions"], 2)  # the note and the payment draft
		self.assertTrue(frappe.call("twob_core.audit.verify_chain")["ok"])

	def test_outside_a_window_administrator_writes_are_recorded(self):
		note = frappe.get_doc({"doctype": "Note", "title": f"D18 plain {frappe.generate_hash(length=6)}"}).insert()
		rows = _logs("Administrator Action", note.name)
		self.assertEqual(len(rows), 1)
		self.assertIn("(console)", rows[0].comment)
