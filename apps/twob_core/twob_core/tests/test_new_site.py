"""G51, G49, G47: a new site and a new company are protected from the start (bench run-tests --app twob_core).

G51 a company without an active approval rule posts nothing; G49 the list of stock operations is active from the
installation and an empty list allows nothing; G47 accounts outside the 2B policy stop the installation.
"2B Second Co" is the company without rules (the HTTP tests give it one for purchase invoices).
"""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from twob_core import access, guards, policy_drift, readiness
from twob_core.approvals import engine
from twob_core.approvals.engine import SUBMIT_GOVERNED, ApprovalRequiredError
from twob_core.setup import policy
from twob_core.setup.demo import reference_rules
from twob_core.tests.test_admin_takeover import count
from twob_core.tests.test_bypass import COMPANY, _payment, _wait
from twob_core.tests.test_company_scope import make_user, retire

COMPANY2 = "2B Second Co"
ACCOUNTANT, STAFF = "g51.accountant@policy.test", "g49.staff@policy.test"
SETTINGS = "twob_core.twob_core.doctype.twob_security_settings.twob_security_settings.active_settings"


def standard_roles(user, *roles, enabled=1):
	"""An account as ERPNext's own wizard or an older installation leaves it."""
	make_user(user, ["2B Auditor"])
	frappe.db.delete("Has Role", {"parent": user})
	for r in roles:
		frappe.get_doc({"doctype": "Has Role", "parent": user, "parenttype": "User", "parentfield": "roles", "role": r}).db_insert()
	frappe.db.set_value("User", user, "enabled", enabled)
	frappe.clear_cache(user=user)
	return user


class TestNewSite(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.addClassCleanup(retire, ACCOUNTANT, STAFF)
		make_user(ACCOUNTANT, ["2B Accountant"], [COMPANY2])
		make_user(STAFF, ["2B Warehouse Staff"], [COMPANY])
		frappe.db.commit()

	def setUp(self):
		frappe.set_user("Administrator")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		engine.clear_rule_cache()
		frappe.clear_cache()

	# ----------------------------------------------------------------- G51

	def test_the_list_holds_every_type_with_a_posting_rule(self):
		types = {r["document_type"] for r in reference_rules("X") if r.get("purpose", "Submit") == "Submit"}
		self.assertEqual(SUBMIT_GOVERNED, types)

	def _refused(self, doc):
		for hook in ("before_submit", "on_submit"):
			with self.assertRaises(ApprovalRequiredError) as e:
				engine.check_submit(doc, hook)
		return str(e.exception)

	def test_no_type_is_posted_without_a_rule_of_the_company(self):
		only_first = [r for r in engine._active_rules() if r.company == COMPANY]
		for rules in ([], only_first):  # no rule at all on the site; rules of another company only
			with patch.object(engine, "_active_rules", return_value=rules):
				for dt in sorted(SUBMIT_GOVERNED):
					with self.subTest(dt, rules=len(rules)):
						doc = frappe.new_doc(dt)
						doc.update({"name": "G51", "company": COMPANY2})
						self.assertIn(COMPANY2, self._refused(doc))
						doc.company = None
						self._refused(doc)

	def test_a_rule_that_is_disabled_or_for_another_purpose_opens_nothing(self):
		doc = frappe.new_doc("Purchase Invoice")
		doc.update({"name": "G51", "company": COMPANY2})
		rule = {"name": "G51", "enabled": 1, "company": COMPANY2, "document_type": "Purchase Invoice", "purpose": "Submit",
		        "min_amount": 1_000_000, "levels": []}
		with patch.object(engine, "_active_rules", return_value=[frappe._dict(rule)]):
			engine.check_submit(doc, "before_submit")  # below the limit of an active rule: posts as before
		for change in ({"enabled": 0}, {"purpose": "Cancel"}, {"company": COMPANY}, {"document_type": "Sales Invoice"}):
			with self.subTest(change), patch.object(engine, "_active_rules", return_value=[frappe._dict({**rule, **change})]):
				self._refused(doc)

	def test_a_draft_rule_opens_nothing(self):
		rule = frappe.get_doc({"doctype": "TwoB Approval Rule", "rule_name": "G51 draft", "company": COMPANY2, "enabled": 1,
		                       "document_type": "Additional Salary", "purpose": "Submit", "levels": [{"approver_role": "2B Chief Accountant"}]})
		rule.insert(ignore_permissions=True)
		engine.clear_rule_cache()
		self.assertEqual(rule.activation_status, "Pending activation")
		self.assertFalse(engine.has_posting_rule(COMPANY2, "Additional Salary"))

	def test_background_job_does_not_post_in_a_company_without_rules(self):
		cash = frappe.get_all("Account", {"company": COMPANY2, "account_type": "Cash", "is_group": 0}, pluck="name", limit=1)[0]
		pe = frappe.get_doc({"doctype": "Payment Entry", "payment_type": "Pay", "company": COMPANY2, "posting_date": "2026-12-10",
		                     "party_type": "Supplier", "party": "C3 Supplier", "paid_amount": 900_000_000, "received_amount": 900_000_000,
		                     "paid_from": cash, "reference_no": "G51", "reference_date": "2026-12-10"}).insert(ignore_permissions=True)
		frappe.set_user(ACCOUNTANT)
		job = frappe.enqueue("twob_core.tests.jobs.submit_doc", queue="short", doctype="Payment Entry", name=pe.name)
		frappe.set_user("Administrator")
		frappe.db.commit()
		self.assertEqual(_wait(job), "failed")
		self.assertIn("ApprovalRequiredError", job.latest_result().exc_string)
		frappe.db.rollback()
		self.assertEqual(frappe.db.get_value("Payment Entry", pe.name, "docstatus"), 0)
		self.assertFalse(frappe.db.exists("GL Entry", {"voucher_no": pe.name}))

	# ----------------------------------------------------------------- G49

	def _entry(self, operation, user=STAFF):
		frappe.set_user(user)
		try:
			with patch.object(guards, "_allowed_values", side_effect=lambda u, dt: {COMPANY} if dt == "Company" else {"Stores - TBT"}):
				guards.validate_stock_scope(frappe.get_doc({"doctype": "Stock Entry", "company": COMPANY, "stock_entry_type": operation}))
		finally:
			frappe.set_user("Administrator")

	def _stock_refused(self, operation):
		with self.assertRaisesRegex(frappe.PermissionError, "not permitted for your role"):
			self._entry(operation)

	def test_an_empty_list_allows_the_warehouse_nothing(self):
		manager = [["2B Warehouse Manager", "Material Issue"]]
		for role in sorted(guards.WAREHOUSE_BOUND_ROLES):
			with patch(SETTINGS, return_value={"stock_operations": []}), patch.object(frappe, "get_roles", return_value=[role]):
				for op in ("Material Issue", "Material Receipt", "Material Transfer"):
					with self.subTest(op, role=role):
						self._stock_refused(op)
		with patch(SETTINGS, return_value={"stock_operations": manager}):  # only the other role is listed
			self._stock_refused("Material Issue")

	def test_operations_are_recognised_in_every_language(self):
		for name, purpose, standard in (("G49 Списание", "Material Issue", 1), ("G49 Ko'chirish", "Material Transfer", 1),
		                                ("G49 own", "Material Transfer", 0)):
			t = frappe.new_doc("Stock Entry Type")
			t.update({"name": name, "purpose": purpose, "is_standard": standard})
			t.db_insert()
		self._entry("G49 Ko'chirish")  # allowed as Material Transfer
		self._stock_refused("G49 Списание")
		self._stock_refused("G49 own")  # an own type has to be listed by its name

	def test_write_offs_meet_their_rule_in_every_language(self):
		rules = []
		for r in reference_rules("X"):
			if r["document_type"] == "Stock Entry" and r.get("purpose", "Submit") == "Submit":
				rules.append(frappe._dict({"name": r["rule_name"], "enabled": 1, "company": COMPANY, "purpose": "Submit", "min_amount": 0, **r}))
		for rule in rules:
			rule.levels = [frappe._dict(lv) for lv in rule.levels]
		with patch.object(engine, "_active_rules", return_value=rules):
			for purpose, found in (("Material Issue", "X Stock write-off"), ("Material Receipt", "X Stock surplus"), ("Material Transfer", None)):
				doc = frappe.new_doc("Stock Entry")
				doc.update({"company": COMPANY, "stock_entry_type": "Другое имя", "purpose": purpose})
				rule = engine.find_rule(doc)
				self.assertEqual(rule.name if rule else None, found)

	def test_the_installation_activates_the_complete_list(self):
		"""As on a new site: no settings and no stock entry types yet (the Setup Wizard creates them later)."""
		frappe.db.delete("Singles", {"doctype": "TwoB Security Settings"})
		frappe.db.delete("TwoB Stock Operation")
		frappe.db.delete("Stock Entry Type")
		frappe.clear_cache()
		policy.ensure_security_settings()
		s = frappe.get_single("TwoB Security Settings")
		self.assertEqual((s.activation_status, s.pending_changed_by), ("Active", None))
		from twob_core.twob_core.doctype.twob_security_settings.twob_security_settings import active_settings

		self.assertEqual(sorted(active_settings()["stock_operations"]), sorted([r, t] for r, ts in policy.DEFAULT_STOCK_OPERATIONS.items() for t in ts))

	def test_migrate_does_not_activate_a_change_of_the_list(self):
		s = frappe.get_single("TwoB Security Settings")
		active = s.active_config
		s.append("stock_operations", {"role": "2B Warehouse Staff", "stock_entry_type": "Material Issue"})
		s.save(ignore_permissions=True)
		policy.ensure_security_settings()
		s.reload()
		self.assertEqual((s.activation_status, s.active_config), ("Pending activation", active))

	# ----------------------------------------------------------------- G47

	def test_the_installation_stops_at_accounts_outside_the_policy(self):
		user = standard_roles("g47.first@policy.test", "System Manager", "Accounts User", "Desk User")
		with self.assertRaises(frappe.PermissionError) as e:
			policy.before_install()
		self.assertIn(user, str(e.exception))
		self.assertIn("System Manager", str(e.exception))
		self.assertEqual(frappe.db.count("Has Role", {"parent": user}), 3, "the installation takes nothing away")
		self.assertNotIn("Desk User", access.accounts_outside_policy()[user])

	def test_disabled_and_2b_accounts_do_not_stop_the_installation(self):
		standard_roles("g47.off@policy.test", "System Manager", enabled=0)
		found = access.accounts_outside_policy()
		self.assertNotIn("g47.off@policy.test", found)
		self.assertNotIn(STAFF, found)
		self.assertNotIn("Administrator", found)
		with patch("twob_core.access.accounts_outside_policy", return_value={}):
			policy.before_install()

	def test_such_an_account_is_not_enabled_again(self):
		user = standard_roles("g47.off@policy.test", "System Manager", enabled=0)
		doc = frappe.get_doc("User", user)
		doc.enabled = 1
		with self.assertRaisesRegex(frappe.PermissionError, "System Manager"):
			doc.save(ignore_permissions=True)
		doc = frappe.get_doc("User", user)
		doc.first_name = "still disabled"
		doc.save(ignore_permissions=True)
		frappe.db.set_value("User", STAFF, "enabled", 0)  # an account with 2B roles is not stopped by G47 ...
		doc = frappe.get_doc("User", STAFF)
		doc.enabled = 1
		with self.assertRaisesRegex(frappe.PermissionError, "second administrator"):  # ... but by N1 (D38): not by one person
			doc.save(ignore_permissions=True)
		from twob_core import lifecycle

		lifecycle.apply_enable(STAFF)  # the path of an approved request: G47 does not stop it
		self.assertEqual(frappe.db.get_value("User", STAFF, "enabled"), 1)

	def test_the_daily_check_names_such_accounts_once(self):
		user = standard_roles("g47.first@policy.test", "System Manager")
		with patch.object(frappe.db, "commit"):
			before = count("Policy Drift", "accounts outside")
			policy_drift.check()
			policy_drift.check()
		self.assertEqual(count("Policy Drift", "accounts outside"), before + 1)
		self.assertIn(user, " ".join(policy_drift.report()["notes"]))
		self.assertTrue(frappe.db.get_value("User", user, "enabled"), "reported, not changed")

	# ----------------------------------------------------------------- last step of the installation

	def test_the_final_check_finds_what_is_missing(self):
		text = "\n".join(readiness.problems())
		self.assertIn(f"company {COMPANY2} cannot post", text)
		self.assertNotIn(f"company {COMPANY} cannot post", text)
		standard_roles("g47.first@policy.test", "System Manager")
		with patch(SETTINGS, return_value={"stock_operations": []}):
			text = "\n".join(readiness.problems())
		self.assertIn("g47.first@policy.test", text)
		self.assertIn("2B Warehouse Staff", text)

	def test_a_site_without_frappe_hr_has_no_false_differences(self):
		apps = [a for a in frappe.get_installed_apps() if a != "hrms"]
		def hr():
			return [f for f in policy_drift.findings() if f["role"] == "HR User" and f["document_type"] == "Task"]
		self.assertEqual(hr(), [])
		with patch.object(frappe, "get_installed_apps", return_value=apps):
			self.assertTrue(hr(), "the right is there but nothing explains it")
			# what ERPNext ships for this role: select only
			frappe.db.set_value("Custom DocPerm", {"parent": "Task", "role": "HR User"}, {"read": 0, "write": 0, "create": 0, "delete": 0, "select": 1})
			frappe.clear_cache(doctype="Task")
			self.assertEqual(hr(), [])

	def test_the_final_check_shows_an_administrator_only_the_own_companies(self):
		self.assertEqual(set(readiness.closed_documents({COMPANY2})), {COMPANY2})
		self.assertEqual(readiness.closed_documents(set()), {})
		for user in (ACCOUNTANT, "Guest"):
			frappe.set_user(user)
			with self.assertRaises(frappe.PermissionError):
				readiness.report()
