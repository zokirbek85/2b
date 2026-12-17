"""G43 and G53 where an HTTP client cannot look (bench run-tests --app twob_core).

- Sweep: for every enabled user, each visible history row, log row and approval request belongs to a
  document the user may open. The answer comes from Frappe's own check of that document, not from the
  query under test.
- The same inside a real worker, with the list and the background export.
- The limits of the exception for the four technical types.
- The protection is part of the app: the hooks are there after every migrate.
"""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from twob_core import company_scope, readiness
from twob_core.approvals.engine import log_event
from twob_core.company_scope import LOG, REFERENCE, REQUEST, TECHNICAL_HISTORY, TECHNICAL_ROLE
from twob_core.tests.test_bypass import COMPANY, _payment, _wait
from twob_core.tests.test_company_scope import make_user, retire

OTHER = "2B Second Co"
VERSION = "Version"


def history(doctype, name, data="{}"):
	v = frappe.get_doc({"doctype": VERSION, "ref_doctype": doctype, "docname": name, "data": data})
	v.flags.ignore_links = True
	return v.insert(ignore_permissions=True).name


class TestChangeHistory(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.addClassCleanup(retire, "g43.sys@policy.test", "g43.syslimited@policy.test", "g43.both@policy.test")

	def setUp(self):
		frappe.set_user("Administrator")
		self.sys = make_user("g43.sys@policy.test", ["2B System Administrator"])
		self.ws = make_user("g43.free.ws@policy.test", ["2B Warehouse Staff"])
		self.chief = make_user("g43.free.chief@policy.test", ["2B Chief Accountant"])
		self.auditor = make_user("g43.free.auditor@policy.test", ["2B Auditor"])

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def visible(self, user, doctype, names):
		"""Rows among `names` seen in a list; the check of a single row must give the same answer."""
		frappe.set_user(user)
		try:
			try:
				listed = set(frappe.get_list(doctype, {"name": ["in", names]}, pluck="name", limit=0))
			except frappe.PermissionError:
				listed = set()
			single = {n for n in names if frappe.has_permission(doctype, "read", doc=n)}
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(listed, single, (user, doctype))
		return listed

	def present_name(self, row):
		"""G55: an entry keeps the name of its time; the renamings recorded after it lead to the document."""
		name, at = row.dn, row.creation
		while step := frappe.get_all(LOG, {"action": ["in", ["Renamed", "Merged"]], "reference_doctype": row.dt, "comment": name, "creation": [">", at]},
		                             ["reference_name", "creation"], order_by="creation", limit=1) if row.dt in self.renamed_types else None:
			name, at = step[0].reference_name, step[0].creation
		return name

	def test_every_visible_row_belongs_to_a_document_the_reader_may_open(self):
		self.renamed_types = set(frappe.get_all(LOG, {"action": ["in", ["Renamed", "Merged"]]}, pluck="reference_doctype"))
		pe = _payment()
		history("Payment Entry", pe.name)
		users = frappe.get_all("User", {"enabled": 1, "name": ["not in", ["Administrator", "Guest"]]}, pluck="name")
		checked, readers, unlimited = 0, dict.fromkeys(REFERENCE, 0), 0
		for user in users:
			roles = set(frappe.get_roles(user))
			free = company_scope.user_companies(user) is None
			for doctype, (dt_field, name_field) in REFERENCE.items():
				frappe.set_user(user)
				try:
					rows = frappe.get_list(doctype, fields=["name", f"{dt_field} as dt", f"{name_field} as dn", "creation"], limit=0)
				except frappe.PermissionError:
					continue
				finally:
					frappe.set_user("Administrator")
				readers[doctype] += 1
				unlimited += free
				for dt, dn in {(r.dt, self.present_name(r) if doctype == LOG else r.dn) for r in rows}:
					if doctype == VERSION and free and TECHNICAL_ROLE in roles and dt in TECHNICAL_HISTORY:
						continue
					if doctype == LOG and dt == "User" and frappe.has_permission("TwoB Access Change", "read", user=user):
						continue  # G40: access changes, limited by company in test_company_scope
					if frappe.get_meta(dt).issingle:
						ok = frappe.has_permission(dt, "read", user=user)
					else:
						ok = frappe.has_permission(dt, "read", doc=dn, user=user)
					self.assertTrue(ok, (user, doctype, dt, dn))
					checked += 1
		self.assertTrue(all(readers.values()), readers)
		self.assertGreaterEqual(unlimited, 4)
		self.assertGreater(checked, 0)
		print(f"\nG43 sweep: {len(users)} users, readers {readers} ({unlimited} without a company limit), {checked} documents checked")

	def test_an_authorised_reader_without_a_limit_misses_nothing(self):
		"""The other direction: every row of a readable payment is there."""
		rows = frappe.db.sql("""select v.name from tabVersion v join `tabPayment Entry` p on p.name = v.docname
			where v.ref_doctype = 'Payment Entry'""", pluck=True)
		rows.append(history("Payment Entry", _payment().name))
		self.assertEqual(self.visible(self.chief, VERSION, rows), set(rows))
		self.assertEqual(self.visible(self.auditor, VERSION, rows), set(rows))
		self.assertEqual(self.visible(self.sys, VERSION, rows), set())
		self.assertEqual(self.visible(self.ws, VERSION, rows), set())

	def test_a_document_closed_by_one_of_its_rows_has_no_history(self):
		"""Frappe lists a payment method with an account of another company, but does not open it."""
		reader = make_user("g43.limited.chief@policy.test", ["2B Chief Accountant"], [COMPANY])
		names = {}
		for key, companies in (("own", [COMPANY]), ("none", []), ("empty", [None]), ("both", [COMPANY, OTHER])):
			doc = frappe.get_doc({"doctype": "Mode of Payment", "mode_of_payment": f"G43 {key} {frappe.generate_hash(length=6)}", "type": "Cash",
			                      "accounts": [{"company": c, "default_account": None} for c in companies]})
			doc.flags.ignore_links = doc.flags.ignore_mandatory = doc.flags.ignore_validate = True
			names[key] = doc.insert(ignore_permissions=True).name
		# Frappe fills an empty company with the default one
		frappe.db.set_value("Mode of Payment Account", {"parent": names["empty"]}, "company", None)
		rows = {key: history("Mode of Payment", n) for key, n in names.items()}
		opened = {key for key, n in names.items() if frappe.has_permission("Mode of Payment", "read", doc=n, user=reader)}
		self.assertEqual(opened, {"own", "none", "empty"})
		self.assertEqual(self.visible(reader, VERSION, list(rows.values())), {rows["own"], rows["none"], rows["empty"]})
		self.assertEqual(self.visible(self.chief, VERSION, list(rows.values())), set(rows.values()))

	def test_the_technical_exception(self):
		rows = {dt: history(dt, f"G43 {dt}") for dt in TECHNICAL_HISTORY}
		self.assertEqual(set(rows), {"System Settings", "Workflow", "Email Account", "Custom Field"})
		names = list(rows.values())
		self.assertEqual(self.visible(self.sys, VERSION, names), set(names))
		for user in (self.chief, self.auditor, self.ws):
			self.assertEqual(self.visible(user, VERSION, names), set())
		# not for other types, also not for those that only look like it
		others = [history(dt, dt) for dt in ("Accounts Settings", "Print Settings", "HR Settings", "Workflow State", "Property Setter")
		          if frappe.db.exists("DocType", dt)]
		self.assertEqual(self.visible(self.sys, VERSION, others), set())
		# not in the approval log
		log = frappe.get_all(LOG, {"reference_doctype": ["in", list(TECHNICAL_HISTORY)]}, pluck="name", limit=5)
		self.assertEqual(self.visible(self.sys, LOG, log), set())
		# ... also not for a person who reads the log through a second role
		both = make_user("g43.both@policy.test", ["2B System Administrator", "2B Warehouse Staff"])
		entry = log_event("Config Changed", ("Workflow", "G43")).name  # rolled back; G55: entries cannot be changed for a test
		self.assertEqual(self.visible(both, LOG, [entry]), set())

	def test_settings_closed_by_a_company_limit(self):
		"""Precaution: today no settings page with a company or warehouse is open to a 2B role."""
		self.assertIs(company_scope._readable_names("TwoB Security Settings", self.auditor, None), True)
		with patch.object(company_scope, "has_frappe_permission", lambda *a, **k: False):
			self.assertIsNone(company_scope._readable_names("TwoB Security Settings", self.auditor, None))

	def test_a_sent_document_does_not_change_the_answer(self):
		own, closed = history("Payment Entry", _payment().name), history("Workflow", "G43")
		for row, sent, answer in ((own, "Workflow", True), (closed, "Payment Entry", False)):
			doc = frappe.get_doc(VERSION, row)
			doc.ref_doctype = sent
			self.assertIs(company_scope.has_permission(doc, "read", self.chief), answer)

	def test_the_exception_ends_with_the_role_and_at_a_company_limit(self):
		row = history("Workflow", "G43")
		limited = make_user("g43.syslimited@policy.test", ["2B System Administrator"], [COMPANY])
		self.assertEqual(self.visible(limited, VERSION, [row]), set())
		self.assertEqual(self.visible(self.sys, VERSION, [row]), {row})
		frappe.db.delete("Has Role", {"parent": self.sys, "role": TECHNICAL_ROLE})
		frappe.clear_cache(user=self.sys)
		self.assertEqual(self.visible(self.sys, VERSION, [row]), set())
		frappe.db.rollback()
		frappe.clear_cache(user=self.sys)

	def test_deleted_and_unknown_documents_are_hidden_without_a_limit_too(self):
		rows = [history("Payment Entry", "ACC-PAY-DELETED"), history("No Such DocType", "x"), history("Salary Slip", "x")]
		for user in (self.sys, self.chief, self.auditor, self.ws):
			self.assertEqual(self.visible(user, VERSION, rows), set())
		self.assertEqual(self.visible("Administrator", VERSION, rows), set(rows))

	def test_the_auditor_without_a_limit_keeps_the_log_about_people(self):
		rows = frappe.get_all(LOG, {"reference_doctype": "User"}, pluck="name", limit=20)
		self.assertTrue(rows)
		self.assertEqual(self.visible(self.auditor, LOG, rows), set(rows))
		self.assertEqual(self.visible(self.ws, LOG, rows), set())

	def test_approval_requests_follow_their_document(self):
		pe = _payment()
		req = frappe.get_doc({"doctype": REQUEST, "reference_doctype": "Payment Entry", "reference_name": pe.name, "purpose": "Submit",
		                      "company": COMPANY, "status": "Rejected", "amount": 8_888_888})
		req.flags.ignore_mandatory = req.flags.ignore_links = req.flags.ignore_validate = req.flags.twob_engine = True
		req.insert(ignore_permissions=True)
		other = make_user("g43.other.auditor@policy.test", ["2B Auditor"], [OTHER])
		for user, seen in ((self.ws, False), (self.sys, False), (other, False), (self.chief, True), (self.auditor, True)):
			self.assertEqual(self.visible(user, REQUEST, [req.name]), {req.name} if seen else set(), user)

	def _in_worker(self, user, method, **kw):
		frappe.set_user(user)
		job = frappe.enqueue(f"twob_core.tests.jobs.{method}", queue="short", **kw)
		frappe.set_user("Administrator")
		self.assertEqual(_wait(job), "finished", job.latest_result() and job.latest_result().exc_string)
		return job.latest_result().return_value

	def test_a_background_job_has_the_same_limit(self):
		pe = _payment()
		row = history("Payment Entry", pe.name)
		technical = history("Workflow", "G43 job")
		frappe.db.commit()  # the worker has its own connection
		flt = {"doctype": VERSION, "filters": [["Version", "name", "in", [row, technical]]]}
		self.assertEqual(self._in_worker(self.sys, "visible_rows", **flt), [technical])
		self.assertEqual(self._in_worker(self.chief, "visible_rows", **flt), [row])
		self.assertIn(row, self._in_worker(self.auditor, "export_rows", **flt))
		self.assertNotIn(technical, self._in_worker(self.auditor, "export_rows", **flt))
		frappe.set_user(self.sys)  # no export right at all
		job = frappe.enqueue("twob_core.tests.jobs.export_rows", queue="short", **flt)
		frappe.set_user("Administrator")
		self.assertEqual(_wait(job), "failed")
		self.assertIn("PermissionError", job.latest_result().exc_string)

	def test_the_protection_is_registered_for_every_type(self):
		"""Hooks come from the code of the app, not from the database: migrate and restore keep them."""
		for doctype in REFERENCE:
			self.assertIn("twob_core.company_scope.query_condition", frappe.get_hooks("permission_query_conditions")[doctype])
			self.assertIn("twob_core.company_scope.has_permission", frappe.get_hooks("has_permission")[doctype])
		self.assertEqual(set(REFERENCE), {LOG, REQUEST, VERSION})

	def test_the_final_check_notices_an_old_list_of_hooks(self):
		"""After an update without migrate Frappe works with the cached list."""
		self.assertNotIn("clear-cache", "\n".join(readiness.problems()))
		real = frappe.get_hooks

		def old_list(hook=None, *args, **kwargs):
			hooks = real(hook, *args, **kwargs)
			return {k: v for k, v in hooks.items() if k != REQUEST} if hook in ("permission_query_conditions", "has_permission") else hooks

		with patch.object(frappe, "get_hooks", old_list):
			found = [p for p in readiness.problems() if "clear-cache" in p]
		self.assertEqual(len(found), 2)
		self.assertTrue(all(REQUEST in p for p in found))

	def test_no_history_row_holds_a_password(self):
		for (data,) in frappe.db.sql("select data from tabVersion where ref_doctype in ('Email Account', 'System Settings', 'User')"):
			for field, _old, new in json.loads(data).get("changed") or []:
				if field in ("password", "smtp_password", "api_secret", "new_password", "client_secret"):
					self.assertFalse(str(new or "").strip("*"), field)
