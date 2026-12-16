"""G44 where an HTTP client cannot look (bench run-tests --app twob_core): every role of the site, code that
skips permissions, background jobs, and whether the drift report finds a change made in the database.
"""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from twob_core import policy_drift, policy_guard
from twob_core.policy_guard import ACTION_CHANGED, ACTION_REFUSED, REFUSED
from twob_core.setup import policy
from twob_core.tests.test_admin_takeover import LOG, count
from twob_core.tests.test_bypass import COMPANY, _payment, _wait
from twob_core.tests.test_company_scope import make_user, retire


def perm(role, doctype="Salary Slip", **kw):
	return frappe.get_doc({"doctype": "Custom DocPerm", "parent": doctype, "parenttype": "DocType", "parentfield": "permissions", "role": role,
	                       "permlevel": 0, "read": 1, "export": 0, **kw})


def raw(doctype, **values):
	"""A row written straight into the database, past every rule (what the drift report has to find)."""
	d = frappe.new_doc(doctype)
	d.update({"export": 0, **values} if doctype.endswith("DocPerm") else values)
	d.name = values.get("name") or frappe.generate_hash(length=10)
	d.db_insert()
	return d.name


class TestPolicyGuard(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.addClassCleanup(retire, "g44.a@policy.test")

	def setUp(self):
		frappe.set_user("Administrator")
		self.a = make_user("g44.a@policy.test", ["2B System Administrator"])
		frappe.db.commit()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		frappe.clear_cache()

	def refused(self, word, fn):
		n = count(ACTION_REFUSED, word)
		with self.assertRaises(frappe.PermissionError):
			fn()
		frappe.db.rollback()
		self.assertEqual(count(ACTION_REFUSED, word), n + 1, f"not in the audit trail: {word}")

	# ----------------------------------------------------------------- refusals

	def test_every_role_of_the_site_is_covered(self):
		roles = frappe.get_all("Role", pluck="name")
		self.assertTrue({"All", "Desk User", "Guest", "System Manager", "Accounts User"} <= set(roles) and len(roles) > 60)
		for role in roles:
			self.refused(f"role {role}, document type Salary Slip, level 0, given: read", lambda: perm(role).insert(ignore_permissions=True))

	def test_every_refused_document_type_has_all_three_hooks(self):
		hooks = frappe.get_doc_hooks() if hasattr(frappe, "get_doc_hooks") else frappe.get_hooks("doc_events")
		for dt in REFUSED:
			self.assertTrue(frappe.db.exists("DocType", dt), f"{dt} does not exist: renamed by an upgrade?")
			for event in ("before_validate", "on_trash", "before_rename"):
				self.assertIn("twob_core.policy_guard.guard", hooks[dt].get(event) or [], f"{dt} {event}")

	def test_code_that_skips_permissions_or_validation_is_refused(self):
		for who in ("Administrator", self.a):
			for flags in ({}, {"ignore_permissions": True}, {"ignore_permissions": True, "ignore_validate": True}):
				frappe.set_user(who)
				d = perm("Desk User")
				d.flags.update(flags)
				if flags or who == "Administrator":
					self.refused("role Desk User", d.insert)

	def test_flags_sent_by_a_client_are_worth_nothing(self):
		d = {"doctype": "Custom DocPerm", "parent": "Salary Slip", "parenttype": "DocType", "parentfield": "permissions", "role": "All", "read": 1,
		     "flags": {"ignore_permissions": 1, "twob_engine": 1, "in_migrate": 1, "twob_policy_apply": 1}}
		self.refused("role All", lambda: frappe.client.insert(json.dumps(d)))
		setter = {"doctype": "Property Setter", "doctype_or_field": "DocField", "doc_type": "ToDo", "field_name": "description", "property": "label",
		          "property_type": "Data", "value": "x", "is_system_generated": 1, "flags": {"ignore_permissions": 1}}
		self.refused("document type ToDo", lambda: frappe.client.insert(json.dumps(setter)))

	def test_background_job_is_refused(self):
		n = count(ACTION_REFUSED, "background job")
		job = frappe.enqueue("twob_core.tests.jobs.add_right", queue="short", role="Desk User")
		self.assertEqual(_wait(job), "failed")
		frappe.db.rollback()
		self.assertEqual(count(ACTION_REFUSED, "background job"), n + 1)

	def test_settings_pages_do_not_lift_limits(self):
		"""ERPNext's own function may change the look of a field and nothing else."""
		from frappe.custom.doctype.property_setter.property_setter import make_property_setter

		make_property_setter("Customer", "tax_id", "hidden", 1, "Check")
		for prop, value in (("ignore_user_permissions", 1), ("permlevel", 0), ("allow_on_submit", 1), ("fieldtype", "Data"), ("options", "User")):
			self.refused(f"property {prop}", lambda: make_property_setter("Payment Entry", "company", prop, value, "Data"))

	def test_expressions_in_custom_fields_are_plain_comparisons(self):
		for ok in ("eval:doc.s_warehouse", "eval:parent.is_internal_supplier == 1", "eval:doc.budget_against == 'X Y'", "eval:!doc.__islocal", "status"):
			self.assertTrue(policy_guard.PLAIN_EXPRESSION.match(ok), ok)
		for bad in ("eval:fetch('//x')", "eval:frappe.call({method:'x'})", "eval:doc.a==1,alert(1)", "eval:doc['a']", "eval:`${1}`", "eval:doc.a=1"):
			self.assertFalse(policy_guard.PLAIN_EXPRESSION.match(bad), bad)

	def test_the_daily_checks_cannot_be_stopped(self):
		name = frappe.db.get_value("Scheduled Job Type", {"method": "twob_core.audit.daily_verify"})
		d = frappe.get_doc("Scheduled Job Type", name)
		d.stopped = 1
		self.refused("Scheduled Job Type twob_core.audit.daily_verify", d.save)

	def test_website_code_is_locked(self):
		d = frappe.get_single("Website Settings")
		d.head_html = "<script>1</script>"
		self.refused("head_html", d.save)

	def test_html_in_a_comment_does_not_break_the_audit_chain(self):
		"""Frappe cleans the text on the way to the database; the hash is taken from the cleaned text."""
		from twob_core.approvals.engine import log_event
		from twob_core.audit import FIELDS, entry_hash

		for text in ("<script>alert(1)</script><b onclick='x()'>ok</b>", "a < b -> <i>c</i> & d", "<img src=x onerror=1>", "plain -> text", "x" * 2000):
			name = log_event("Rejected", ("User", self.a), comment=text).name
			row = frappe.db.get_value(LOG, name, [*FIELDS, "prev_hash", "entry_hash"], as_dict=True)
			self.assertEqual(entry_hash(row, row.prev_hash), row.entry_hash, text)

	# ----------------------------------------------------------------- shares

	def test_a_share_is_taken_away_and_recorded(self):
		pe = _payment()
		name = raw("DocShare", share_doctype="Payment Entry", share_name=pe.name, user=self.a, read=1)
		frappe.db.commit()
		n = count(ACTION_CHANGED, pe.name)
		frappe.set_user(self.a)  # what Administrator wrote about is not deletable by Administrator (D18 entry)
		frappe.delete_doc("DocShare", name, ignore_permissions=True, flags={"ignore_share_permission": True})
		frappe.db.commit()
		self.assertFalse(frappe.db.exists("DocShare", name))
		self.assertEqual(count(ACTION_CHANGED, pe.name), n + 1)
		self.assertIn(f"company: {COMPANY}", frappe.get_all(LOG, {"action": ACTION_CHANGED, "comment": ["like", f"%{pe.name}%"]}, pluck="comment")[0])

	def test_new_users_still_get_their_own_record(self):
		self.assertTrue(frappe.db.exists("DocShare", {"user": self.a, "share_doctype": "User", "share_name": self.a}))

	# ----------------------------------------------------------------- the policy itself

	def test_the_policy_restores_its_rights_and_names_the_difference(self):
		role, key = "2B Accountant", {"parent": "Salary Slip", "role": "2B Accountant"}
		self.assertFalse(frappe.db.exists("Custom DocPerm", key))
		raw("Custom DocPerm", **key, parenttype="DocType", parentfield="permissions", read=1)
		policy.apply_permission_policy()
		self.assertFalse(frappe.db.exists("Custom DocPerm", key))
		last = frappe.get_all(LOG, {"action": "Policy Applied"}, pluck="comment", order_by="creation desc", limit=1)[0]
		for word in (f"role {role}", "document type Salary Slip", "given: -", "removed: read", "company: all companies"):
			self.assertIn(word, last)
		n = count("Policy Applied")
		policy.apply_permission_policy()
		self.assertEqual(count("Policy Applied"), n, "nothing changed, nothing recorded")

	# ----------------------------------------------------------------- drift report

	def test_the_site_has_no_drift(self):
		self.assertEqual(policy_drift.findings(), [])

	def _found(self, *words):
		frappe.clear_cache()
		lines = [policy_drift._line(f) for f in policy_drift.findings()]
		frappe.db.rollback()
		self.assertEqual(len(lines), 1, lines)
		for w in words:
			self.assertIn(w, lines[0])

	def test_drift_finds_rights_changed_in_the_database(self):
		row = {"parenttype": "DocType", "parentfield": "permissions"}
		for role, dt in (("Guest", "Employee"), ("All", "Salary Slip"), ("Desk User", "Journal Entry"), ("2B Accountant", "Salary Slip")):
			raw("Custom DocPerm", parent=dt, role=role, read=1, **row)
			self._found(f"right: {dt}", f"role {role}", "more than reviewed: read")
		n = frappe.db.get_value("Custom DocPerm", {"parent": "Journal Entry", "role": "Auditor", "permlevel": 0})
		frappe.db.set_value("Custom DocPerm", n, "delete", 1)
		self._found("role Auditor", "more than reviewed: delete")
		n = frappe.db.get_value("Custom DocPerm", {"parent": "Journal Entry", "role": "2B Accountant"})
		frappe.db.delete("Custom DocPerm", {"name": n})
		self._found("role 2B Accountant", "less: cancel create")
		raw("DocPerm", parent="Translation", role="Guest", read=1, **row)
		self._found("right: Translation", "role Guest")

	def test_drift_finds_everything_else_that_opens_data(self):
		setter = {"doctype_or_field": "DocField", "doc_type": "Payment Entry", "field_name": "company", "property_type": "Check", "value": "1"}
		cases = [
			(("Property Setter", {**setter, "property": "ignore_user_permissions"}), ("Payment Entry", "company: ignore_user_permissions = 1")),
			(("Custom Field", {"dt": "ToDo", "fieldname": "g44x", "fieldtype": "Link", "ignore_user_permissions": 1}), ("ToDo", "g44x")),
			(("Client Script", {"dt": "ToDo", "enabled": 1}), ("Client Script",)),
			(("Server Script", {"script_type": "API"}), ("Server Script",)),
			(("Webhook", {"webhook_doctype": "Salary Slip", "enabled": 1}), ("Webhook",)),
			(("Notification", {"document_type": "Salary Slip", "enabled": 1, "is_standard": 0}), ("Notification",)),
			(("Custom Role", {"report": "Salary Register"}), ("Custom Role",)),
			(("Has Role", {"parent": "Salary Register", "parenttype": "Report", "parentfield": "roles", "role": "Desk User"}), ("Salary Register", "Desk User")),
			(("DocShare", {"share_doctype": "Company", "share_name": COMPANY, "user": self.a, "read": 1}), ("share: Company", self.a)),
			(("Report", {"report_name": "g44x", "report_type": "Query Report", "is_standard": "No", "ref_doctype": "Salary Slip"}), ("Report",)),
			(("Social Login Key", {"enable_social_login": 1}), ("Social Login Key",)),
			(("OAuth Bearer Token", {"status": "Active", "user": self.a}), ("OAuth Bearer Token",)),
			(("Email Account", {"enable_outgoing": 1, "smtp_server": "attacker.test"}), ("outgoing mail", "attacker.test")),
		]
		for (dt, values), words in cases:
			with self.subTest(dt):
				raw(dt, **values)
				self._found(*words)
		for doctype, name, field, value, words in (
			("DocField", {"parent": "Payment Entry", "fieldname": "company"}, "ignore_user_permissions", 1, ("field: Payment Entry", "company")),
			("Property Setter", {"doc_type": "Account", "property": "track_changes"}, "value", "0", None)):
			frappe.db.set_value(doctype, name, field, value)
			if words:
				self._found(*words)
			else:
				self.assertEqual(len(policy_drift.findings()), 2)  # the switched off history, and the unknown value
				frappe.db.rollback()
		frappe.db.set_single_value("LDAP Settings", "enabled", 1)
		self._found("LDAP")

	def test_drift_is_recorded_once_and_removes_nothing(self):
		n = raw("Custom DocPerm", parent="Employee", role="Guest", read=1, parenttype="DocType", parentfield="permissions")
		before = count("Policy Drift", "differences from")
		with patch.object(frappe.db, "commit"):
			policy_drift.check()
			policy_drift.check()
		self.assertEqual(count("Policy Drift", "role Guest"), 1)
		self.assertEqual(count("Policy Drift", "differences from"), before + 1)
		self.assertTrue(frappe.db.exists("Custom DocPerm", n))

	def test_who_reads_the_drift_report(self):
		frappe.set_user(self.a)
		self.assertTrue(policy_drift.report()["ok"])
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			policy_drift.report()
