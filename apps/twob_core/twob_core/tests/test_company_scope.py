"""G40-G42 where an HTTP client cannot look (bench run-tests --app twob_core).

- Sweep: for every enabled user with a company limit, no visible audit row belongs to a document of
  another company. The expected answer is computed with plain SQL, not with the code under test.
- The same limits hold inside a real worker (list and background export).
- List and single-row checks agree; deleted and unknown documents are hidden (fail closed).
"""

import frappe
from frappe.tests import IntegrationTestCase

from twob_core import company_scope
from twob_core.access import approve_access_change, request_access_change
from twob_core.company_scope import ACCESS, LOG, REFERENCE
from twob_core.setup.policy import reviewed_code
from twob_core.tests.test_bypass import CHIEF, COMPANY, _payment, _user, _wait

OTHER = "2B Second Co"


def make_user(email, roles, companies=()):
	"""Test fixture: the guard is passed the same way the engine applies an approved change."""
	frappe.flags.twob_access_apply = True
	try:
		if not frappe.db.exists("User", email):
			frappe.get_doc({"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0,
			                "user_type": "System User", "roles": [{"role": r} for r in roles]}).insert(ignore_permissions=True)
		else:
			frappe.db.set_value("User", email, "enabled", 1)  # see retire()
		for c in companies:
			if not frappe.db.exists("User Permission", {"user": email, "allow": "Company", "for_value": c}):
				frappe.get_doc({"doctype": "User Permission", "user": email, "allow": "Company", "for_value": c,
				                "apply_to_all_doctypes": 1}).insert(ignore_permissions=True)
	finally:
		frappe.flags.twob_access_apply = False
	return email


def retire(*emails):
	"""Disable test administrators after a class. `bootstrap_admin` refuses a further administrator when
	two enabled ones exist (G45), so leftovers would stop the setup of the HTTP tests on a new site."""
	frappe.set_user("Administrator")
	frappe.db.rollback()
	frappe.db.set_value("User", {"name": ["in", emails]}, "enabled", 0)
	frappe.db.commit()
	for e in emails:
		frappe.clear_cache(user=e)


def limited_users():
	return [u for u in frappe.get_all("User", {"enabled": 1, "name": ["not in", ["Administrator", "Guest"]]}, pluck="name")
	        if company_scope.user_companies(u) is not None]


def foreign_rows(audit_doctype, companies):
	"""Audit rows about documents whose `company` is another one (plain SQL)."""
	dt_field, name_field = REFERENCE[audit_doctype]
	out = set()
	for (dt,) in frappe.db.sql(f"select distinct `{dt_field}` from `tab{audit_doctype}`"):
		if not frappe.db.exists("DocType", dt) or frappe.get_meta(dt).issingle or not frappe.db.has_column(dt, "company"):
			continue
		out |= {r[0] for r in frappe.db.sql(
			f"""select a.name from `tab{audit_doctype}` a join `tab{dt}` d on d.name = a.`{name_field}`
			where a.`{dt_field}` = %s and ifnull(d.company, '') != '' and d.company not in %s""", (dt, tuple(companies)))}
	return out


class TestCompanyScope(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		_user()
		frappe.db.commit()

	def setUp(self):
		frappe.set_user("Administrator")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def _visible(self, user, doctype):
		frappe.set_user(user)
		try:
			return set(frappe.get_list(doctype, pluck="name", limit=0))
		except frappe.PermissionError:
			return None  # no read right on the list at all
		finally:
			frappe.set_user("Administrator")

	def test_no_user_sees_an_audit_row_of_another_company(self):
		users = limited_users()
		self.assertGreaterEqual(len(users), 1)
		cache, readers = {}, {LOG: 0, "Version": 0}
		for user in users:
			companies = frozenset(company_scope.user_companies(user))
			for dt in readers:
				visible = self._visible(user, dt)
				if visible is None:
					continue
				readers[dt] += 1
				if (dt, companies) not in cache:
					cache[dt, companies] = foreign_rows(dt, companies)
				self.assertFalse(visible & cache[dt, companies], (user, dt))
		self.assertGreaterEqual(readers[LOG], 1)
		print(f"\nG40 sweep: {len(users)} limited users, readers {readers}, "
		      f"foreign rows checked {sorted({(k[0], sorted(k[1])[0], len(v)) for k, v in cache.items()})}")

	def test_own_rows_stay_visible_and_list_agrees_with_single_row_check(self):
		pe = _payment()
		frappe.set_user(CHIEF)
		from twob_core.approvals.engine import request_approval

		request_approval("Payment Entry", pe.name)
		rows = frappe.get_list(LOG, {"reference_name": pe.name}, pluck="name")
		self.assertTrue(rows)
		self.assertTrue(frappe.get_doc(LOG, rows[0]).has_permission("read"))
		frappe.set_user("Administrator")
		stranger = make_user("scope.other@policy.test", ["2B Chief Accountant"], [OTHER])
		frappe.set_user(stranger)
		self.assertEqual(frappe.get_list(LOG, {"reference_name": pe.name}, pluck="name"), [])
		self.assertFalse(frappe.get_doc(LOG, rows[0]).has_permission("read"))

	def test_rows_about_deleted_and_unknown_documents_are_hidden(self):
		rows = []
		for dt, name in (("Payment Entry", "ACC-PAY-DELETED"), ("No Such DocType", "x"), (None, None)):
			v = frappe.get_doc({"doctype": "Version", "ref_doctype": dt, "docname": name, "data": "{}"})
			v.flags.ignore_links = v.flags.ignore_mandatory = True
			v.insert(ignore_permissions=True)
			rows.append(v.name)
		self.assertEqual(len(frappe.get_list("Version", {"name": ["in", rows]}, pluck="name")), 3)  # Administrator
		frappe.set_user(CHIEF)
		self.assertEqual(frappe.get_list("Version", {"name": ["in", rows]}, pluck="name"), [])
		for r in rows:
			self.assertFalse(frappe.has_permission("Version", "read", doc=r))

	def test_a_sent_document_does_not_change_the_answer(self):
		"""has_permission reads the reference from the database, not from what the caller passes."""
		pe = _payment()
		v = frappe.get_doc({"doctype": "Version", "ref_doctype": "Payment Entry", "docname": pe.name, "data": "{}"}).insert(ignore_permissions=True)
		own = frappe.get_doc({"doctype": "Version", "ref_doctype": "Company", "docname": OTHER, "data": "{}"}).insert(ignore_permissions=True)
		stranger = make_user("scope.other@policy.test", ["2B Chief Accountant"], [OTHER])
		frappe.set_user(stranger)
		forged = frappe.get_doc("Version", v.name)
		forged.ref_doctype, forged.docname = "Company", OTHER
		self.assertFalse(company_scope.has_permission(forged, "read", stranger))
		self.assertTrue(company_scope.has_permission(frappe.get_doc("Version", own.name), "read", stranger))

	def test_company_names_with_special_characters(self):
		for name in ("100% Paxta", "O'zbek \"Test\""):
			user = make_user(f"scope.{frappe.generate_hash(length=6)}@policy.test", ["2B Auditor"], [COMPANY])
			frappe.flags.twob_access_apply = True
			frappe.db.sql("update `tabUser Permission` set for_value=%s where user=%s", (name, user))
			frappe.flags.twob_access_apply = False
			frappe.clear_cache(user=user)
			frappe.cache.hdel("user_permissions", user)
			self.assertEqual(company_scope.user_companies(user), {name})
			for dt in (LOG, "Version", ACCESS, "User Permission"):
				self._visible(user, dt)  # the query is valid SQL
				frappe.set_user(user)
				from frappe.desk.reportview import build_match_conditions
				self.assertIsInstance(build_match_conditions(dt), str)
				frappe.set_user("Administrator")

	def _in_worker(self, user, method, **kw):
		frappe.set_user(user)
		job = frappe.enqueue(f"twob_core.tests.jobs.{method}", queue="short", **kw)
		frappe.set_user("Administrator")
		self.assertEqual(_wait(job), "finished", job.latest_result() and job.latest_result().exc_string)
		return job.latest_result().return_value

	def test_worker_list_and_background_export_keep_the_limit(self):
		auditors = {c: make_user(e, ["2B Auditor"], [c]) for c, e in
		            ((COMPANY, "scope.aud1@policy.test"), (OTHER, "scope.aud2@policy.test"))}
		pe = _payment()
		v = frappe.get_doc({"doctype": "Version", "ref_doctype": "Payment Entry", "docname": pe.name, "data": "{}"}).insert(ignore_permissions=True)
		frappe.db.commit()  # the worker has its own connection
		flt = {"doctype": "Version", "filters": [["Version", "docname", "=", pe.name]]}
		self.assertIn(v.name, self._in_worker(auditors[COMPANY], "visible_rows", **flt))
		self.assertEqual(self._in_worker(auditors[OTHER], "visible_rows", **flt), [])
		self.assertIn(v.name, self._in_worker(auditors[COMPANY], "export_rows", **flt))
		self.assertNotIn(v.name, self._in_worker(auditors[OTHER], "export_rows", **flt))


class TestAccessChangeLimits(IntegrationTestCase):
	"""G41 / G42 in process: no request object, no HTTP method check."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.addClassCleanup(retire, "scope.sys@policy.test")

	def setUp(self):
		self.co = make_user("scope.co@policy.test", ["2B Company Administrator"], [COMPANY])
		self.other = make_user("scope.other@policy.test", ["2B Chief Accountant"], [OTHER])
		self.own = make_user("scope.own@policy.test", ["2B Accountant"], [COMPANY])
		self.sys = make_user("scope.sys@policy.test", ["2B System Administrator"])

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def _refused(self, who, user, **kw):
		frappe.set_user(who)
		with self.assertRaises(frappe.PermissionError):
			request_access_change(user=user, reason="t", **kw)
		frappe.set_user("Administrator")

	def test_company_administrator_stays_inside_the_company(self):
		self._refused(self.co, self.other, add_roles=["2B Director"])
		frappe.set_user(self.co)
		self.assertTrue(request_access_change(user=self.own, reason="t", add_roles=["2B Sales Manager"])["name"])

	def test_company_administrator_without_a_company_handles_nobody(self):
		free = make_user("scope.free@policy.test", ["2B Company Administrator"])
		self._refused(free, self.own, add_roles=["2B Sales Manager"])

	def test_old_request_with_a_standard_role_or_other_spelling_is_not_applied(self):
		"""Requests written before this rule are checked when they are decided."""
		plain = make_user("scope.plain@policy.test", [])
		for role in ("Accounts Manager", "accounts manager", "2B system administrator"):
			doc = frappe.get_doc({"doctype": ACCESS, "user": plain, "status": "Pending", "reason": "old",
			                      "requested_by": self.co, "requested_on": frappe.utils.now_datetime(), "add_roles": role,
			                      "add_permissions": frappe.as_json([{"allow": "Company", "for_value": COMPANY}]),
			                      "remove_permissions": "[]"})
			doc.flags.twob_engine = True
			doc.insert(ignore_permissions=True)
			frappe.set_user(self.sys)
			with self.assertRaises(frappe.PermissionError):
				approve_access_change(doc.name)
			frappe.set_user("Administrator")
			self.assertFalse(frappe.db.exists("Has Role", {"parent": plain, "role": role}))

	def test_background_job_has_the_same_limit(self):
		frappe.db.commit()
		frappe.set_user(self.co)
		job = frappe.enqueue("twob_core.tests.jobs.request_change", queue="short", user=self.other, add_roles=["2B Director"])
		frappe.set_user("Administrator")
		self.assertEqual(_wait(job), "failed")
		self.assertIn("PermissionError", job.latest_result().exc_string)

	def test_role_profile_does_not_bring_roles(self):
		values = {"doctype": "Role Profile", "role_profile": f"G41 {frappe.generate_hash(length=6)}", "roles": [{"role": "Accounts Manager"}]}
		with self.assertRaises(frappe.PermissionError):  # G44: not even the profile can be made on the site
			frappe.get_doc(values).insert(ignore_permissions=True)
		with reviewed_code():  # a profile that came with an app still brings no role
			profile = frappe.get_doc(values).insert(ignore_permissions=True)
		user = frappe.get_doc("User", self.own)
		with self.assertRaises(frappe.PermissionError):
			user.update({"role_profiles": [{"role_profile": profile.name}], "role_profile_name": profile.name})
			user.save(ignore_permissions=True)
