"""G46 where an HTTP client cannot look (bench run-tests --app twob_core).

- Sweep: for every pair of accounts of the site, the rule gives the answer computed with plain SQL.
- Sub-companies, limited permissions, a company taken away, disabled accounts, administrators.
- The same inside a real worker, with the list and the background export.
- User groups, approver lists, names inside log entries, documents written by the server.
- The protection is part of the app: the hooks are there after every migrate.
"""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from twob_core import company_scope, hooks, readiness
from twob_core.company_scope import PEOPLE, TECHNICAL_ROLE, visible_users
from twob_core.overrides import people
from twob_core.tests.test_bypass import COMPANY, _wait
from twob_core.tests.test_company_scope import make_user, retire

OTHER = "2B Second Co"
A, A2, B, AB, FREE, SYS, SYS_A = (f"g46t.{k}@policy.test" for k in ("a", "a2", "b", "ab", "free", "sys", "sysa"))


def permission(user, company, **kw):
	doc = frappe.get_doc({"doctype": "User Permission", "user": user, "allow": "Company", "for_value": company, "apply_to_all_doctypes": 1, **kw})
	frappe.flags.twob_access_apply = True
	try:
		return doc.insert(ignore_permissions=True)
	finally:
		frappe.flags.twob_access_apply = False


def company(name, left, right, parent=None):
	"""A company row only; its accounts and warehouses do not matter here."""
	frappe.get_doc({"doctype": "Company", "name": name, "company_name": name, "abbr": name[-4:], "default_currency": "UZS", "country": "Uzbekistan",
	                "parent_company": parent, "lft": left, "rgt": right}).db_insert()
	return name


class TestPeopleVisibility(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.addClassCleanup(retire, SYS, SYS_A)

	def setUp(self):
		frappe.set_user("Administrator")
		for user, role, companies in ((A, "2B Accountant", [COMPANY]), (A2, "2B Sales Manager", [COMPANY]), (B, "2B Accountant", [OTHER]),
		                              (AB, "2B Accountant", [COMPANY, OTHER]), (FREE, "2B Auditor", []), (SYS, TECHNICAL_ROLE, []),
		                              (SYS_A, TECHNICAL_ROLE, [COMPANY])):
			make_user(user, [role], companies)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		for user in (A, A2, B, AB, FREE):
			frappe.clear_cache(user=user)

	def as_user(self, user, function, *args, **kw):
		frappe.set_user(user)
		try:
			return function(*args, **kw)
		finally:
			frappe.set_user("Administrator")

	def sees(self, reader, *others):
		"""Those of `others` in the list; the check of a single account must agree."""
		listed = set(self.as_user(reader, frappe.get_list, "User", {"name": ["in", others]}, pluck="name", limit=0))
		hook = {o for o in others if company_scope.has_permission(frappe.get_doc("User", o), "read", reader)}
		self.assertEqual(listed, hook, reader)
		return listed

	# ----------------------------------------------------------------------- the rule

	def test_every_pair_of_accounts_follows_the_rule(self):
		pairs = {tuple(r) for r in frappe.db.sql("""
			select x.user, y.user from `tabUser Permission` x
			join `tabUser Permission` y on y.allow = 'Company' and ifnull(y.applicable_for, '') = ''
			join tabCompany cx on cx.name = x.for_value join tabCompany cy on cy.name = y.for_value
			join tabUser u on u.name = y.user and u.enabled = 1
			where x.allow = 'Company' and ifnull(x.applicable_for, '') = ''
			and ((cx.lft <= cy.lft and cy.rgt <= cx.rgt) or (cy.lft <= cx.lft and cx.rgt <= cy.rgt))""")}
		everybody = frappe.get_all("User", {"name": ["not in", ["Administrator", "Guest"]]}, pluck="name", limit=0)
		checked = 0
		for reader in frappe.get_all("User", {"name": ["not in", ["Administrator", "Guest"]], "enabled": 1}, pluck="name", limit=0):
			if TECHNICAL_ROLE in frappe.get_roles(reader) and company_scope.user_companies(reader) is None:
				self.assertIsNone(visible_users(reader), reader)
				continue
			expected = {reader} | {y for x, y in pairs if x == reader}
			self.assertEqual(visible_users(reader), expected, reader)
			self.assertEqual(set(self.as_user(reader, frappe.get_list, "User", pluck="name", limit=0)) if frappe.has_permission("User", "select", user=reader)
			                 else expected, expected, reader)
			checked += len(everybody)
		self.assertGreater(checked, 200)
		print(f"people: {checked} pairs")

	def test_shared_and_separate_companies(self):
		everybody = (A, A2, B, AB, FREE, SYS, "Administrator")
		self.assertEqual(self.sees(A, *everybody), {A, A2, AB})
		self.assertEqual(self.sees(B, *everybody), {B, AB})
		self.assertEqual(self.sees(AB, *everybody), {A, A2, B, AB})
		self.assertEqual(self.sees(FREE, *everybody), {FREE})

	def test_administrators(self):
		self.assertIsNone(visible_users("Administrator"))
		self.assertIsNone(visible_users(SYS))
		self.assertEqual(visible_users(SYS_A) & {A, B, AB, SYS}, {A, AB})  # limited to a company: limited people
		self.assertEqual(visible_users("Guest"), {"Guest"})

	def test_a_disabled_account_and_a_lost_company_disappear_at_once(self):
		frappe.db.set_value("User", A2, "enabled", 0)
		self.assertNotIn(A2, visible_users(A))
		self.assertEqual(self.sees(A, A2, AB), {AB})
		frappe.flags.twob_access_apply = True
		try:
			for name in frappe.get_all("User Permission", {"user": AB, "for_value": COMPANY}, pluck="name"):
				frappe.delete_doc("User Permission", name, ignore_permissions=True, force=True)
		finally:
			frappe.flags.twob_access_apply = False
		self.assertNotIn(AB, visible_users(A))
		self.assertNotIn(A, visible_users(AB))
		self.assertIn(AB, visible_users(B))

	def test_sub_companies_in_both_directions(self):
		group, one, two = company("G46 Group", 90001, 90006), company("G46 One", 90002, 90003, "G46 Group"), company("G46 Two", 90004, 90005, "G46 Group")
		people_of = {u: make_user(f"g46t.{u}@policy.test", ["2B Accountant"], [c]) for u, c in (("grp", group), ("one", one), ("two", two))}
		grp, first, second = people_of["grp"], people_of["one"], people_of["two"]
		self.assertEqual(visible_users(grp), {grp, first, second})
		self.assertEqual(visible_users(first), {first, grp})
		self.assertEqual(visible_users(second), {second, grp})
		for name in frappe.get_all("User Permission", {"user": grp}, pluck="name"):
			frappe.db.set_value("User Permission", name, "hide_descendants", 1)
		self.assertEqual(visible_users(grp), {grp})
		self.assertEqual(visible_users(first), {first})

	def test_a_permission_for_one_document_type_makes_no_colleague(self):
		user = make_user("g46t.part@policy.test", ["2B Accountant"])
		permission(user, COMPANY, apply_to_all_doctypes=0, applicable_for="Sales Invoice")
		self.assertEqual(visible_users(user), {user})
		self.assertNotIn(user, visible_users(A))

	def test_changes_of_an_account_stay_with_those_who_may_open_it(self):
		"""G43 together with G46: the history of an account is not wider than the account."""
		names = company_scope._readable_names("User", make_user("g46t.adm@policy.test", ["2B Company Administrator"], [COMPANY]), {COMPANY})
		self.assertIn(A, names)
		self.assertFalse({AB, B, FREE, SYS} & set(names))  # AB also works elsewhere, see users_within

	# ----------------------------------------------------------------------- workers

	def _in_worker(self, user, method, **kw):
		job = self.as_user(user, frappe.enqueue, f"twob_core.tests.jobs.{method}", queue="short", **kw)
		self.assertEqual(_wait(job), "finished", job.latest_result() and job.latest_result().exc_string)
		return job.latest_result().return_value

	def test_a_background_job_has_the_same_limit(self):
		frappe.db.commit()  # the worker has its own connection
		flt = [["User", "name", "in", [A, A2, B, AB, FREE]]]
		self.assertEqual(set(self._in_worker(A, "visible_rows", doctype="User", filters=flt)), {A, A2, AB})
		self.assertEqual(set(self._in_worker(FREE, "visible_rows", doctype="User", filters=flt)), {FREE})
		contacts = [["Contact", "user", "in", [A, A2, B, AB, FREE]]]
		names = {u: frappe.db.get_value("Contact", {"user": u}) for u in (A, A2, B, AB, FREE)}
		self.assertTrue(all(names.values()), names)
		self.assertEqual(set(self._in_worker(B, "visible_rows", doctype="Contact", filters=contacts)), {names[B], names[AB]})
		for doctype, filters in (("User", flt), ("Contact", contacts)):  # no business role may export people at all
			job = self.as_user(A, frappe.enqueue, "twob_core.tests.jobs.export_rows", queue="short", doctype=doctype, filters=filters)
			self.assertEqual(_wait(job), "failed", doctype)
			self.assertIn("PermissionError", job.latest_result().exc_string)

	# ----------------------------------------------------------------------- functions

	def test_groups_are_offered_only_if_all_members_are_visible(self):
		for name, members in (("G46 ours", [A, AB]), ("G46 mixed", [A, B])):
			frappe.get_doc({"doctype": "User Group", "name": name, "user_group_members": [{"user": m} for m in members]}).insert(ignore_permissions=True)
		frappe.cache.delete_value("user_groups")
		self.addCleanup(frappe.cache.delete_value, "user_groups")
		offered = lambda u: {g["id"] for g in self.as_user(u, people.get_names_for_mentions, "g46 ", 20) if g.get("is_group")}  # noqa: E731
		self.assertEqual(offered(A), {"G46 ours"})
		self.assertEqual(offered(AB), {"G46 ours", "G46 mixed"})
		self.assertEqual(offered(B), set())
		say = lambda g: frappe._dict(content=f'<span class="mention" data-id="{g}" data-is-group="true">x</span>', is_new=lambda: True)  # noqa: E731
		self.as_user(A, people.guard_mentions, say("G46 ours"))
		with self.assertRaises(frappe.LinkValidationError):
			self.as_user(A, people.guard_mentions, say("G46 mixed"))
		frappe.db.set_value("User", B, "enabled", 0)  # a disabled member is not told anything and closes no group
		self.as_user(A, people.guard_mentions, say("G46 mixed"))

	def test_the_case_of_an_address_does_not_matter(self):
		"""The database finds G46T.B@... as well, so the guard has to."""
		for target in (B, B.upper(), f" {B} "):
			with self.assertRaises(frappe.LinkValidationError):
				self.as_user(A, people._refuse_hidden, [target], "User")
		self.as_user(A, people._refuse_hidden, [A2.upper()], "User")

	def test_log_entries_about_a_hidden_assignee_are_neutral(self):
		customer = frappe.get_doc({"doctype": "Customer", "customer_name": "G46 bench", "customer_type": "Company"}).insert(ignore_permissions=True)
		frappe.db.set_value("User", B, {"full_name": "Gaxbench Middle Bravo", "first_name": "Gaxbench", "last_name": "Bravo"})
		frappe.db.set_value("User", A2, {"full_name": "Gaxbench Alpha", "first_name": "Gaxbench", "last_name": "Alpha"})
		frappe.local.fullnames = {}
		self.addCleanup(setattr, frappe.local, "fullnames", {})
		for who in (B, A2):
			frappe.get_doc({"doctype": "ToDo", "allocated_to": who, "reference_type": "Customer", "reference_name": customer.name, "description": "do",
			                "assigned_by": AB}).insert(ignore_permissions=True)
		customer.add_comment("Comment", f"written text: Gaxbench Bravo, {B}")
		timeline = frappe.as_json(self.as_user(A, people.get_activity_timeline, "Customer", customer.name))
		self.assertIn("Gaxbench Alpha", timeline)
		self.assertIn("written text: Gaxbench Bravo, Another user", timeline)  # words of a person stay, an id does not
		self.assertEqual(timeline.count("Gaxbench Bravo"), 1, timeline)
		self.assertNotIn(B, timeline)
		self.assertIn("Administrator created", timeline)
		self.assertNotIn(frappe.db.get_value("User", "Administrator", "email"), timeline)
		self.assertIn(B, frappe.as_json(self.as_user(AB, people.get_activity_timeline, "Customer", customer.name)))

	def test_approvers_of_another_company_are_not_listed(self):
		if not frappe.db.exists("DocType", "Department Approver"):
			self.skipTest("Frappe HR is not installed")
		department = frappe.get_doc({"doctype": "Department", "department_name": frappe.generate_hash(length=8), "company": COMPANY,
		                             "leave_approvers": [{"approver": B}, {"approver": A2}]}).insert(ignore_permissions=True)
		hr = make_user("g46t.hr@policy.test", ["2B HR Manager"], [COMPANY])
		employee = frappe.get_doc({"doctype": "Employee", "first_name": "G46", "gender": "Female", "date_of_birth": "1990-01-01", "company": COMPANY,
		                           "date_of_joining": "2025-01-01", "status": "Active", "department": department.name}).insert(ignore_permissions=True).name
		frappe.db.set_value("Employee", employee, "leave_approver", B)
		rows = self.as_user(hr, people.get_approvers, "User", "", "name", 0, 20, {"employee": employee, "doctype": "Leave Application"})
		self.assertEqual({r[0] for r in rows}, {A2})
		details = self.as_user(hr, people.get_leave_approval_details, employee)
		self.assertIsNone(details["leave_approver"])
		self.assertIsNone(details["leave_approver_name"])
		self.assertEqual([r["name"] for r in details["department_approvers"]], [A2])
		self.assertIsNone(self.as_user(hr, people.get_leave_approver, employee))
		self.assertIsNone(self.as_user(hr, people.get_leave_approver_and_mandatory, employee)["leave_approver"])

	def test_documents_of_the_server_itself_are_not_concerned(self):
		todo = lambda **flags: frappe.get_doc({"doctype": "ToDo", "description": "x", "allocated_to": B})  # noqa: E731
		self.as_user(A, lambda: todo().insert(ignore_permissions=True))
		with self.assertRaises(frappe.LinkValidationError):
			self.as_user(A, lambda: todo().insert())

	def test_links_in_rows_are_checked(self):
		doc = frappe.get_doc({"doctype": "Project", "project_name": "G46", "users": [{"user": A2}, {"user": B}]})
		doc.set("__islocal", 1)
		with self.assertRaisesRegex(frappe.LinkValidationError, "#2"):
			doc.users[0].idx, doc.users[1].idx = 1, 2
			self.as_user(A, people.guard_links, doc)

	# ----------------------------------------------------------------------- part of the app

	def test_the_protection_is_registered(self):
		for doctype in PEOPLE:
			self.assertIn("twob_core.company_scope.query_condition", frappe.get_hooks("permission_query_conditions")[doctype])
			self.assertIn("twob_core.company_scope.has_permission", frappe.get_hooks("has_permission")[doctype])
		for original, ours in hooks.override_whitelisted_methods.items():
			self.assertEqual(frappe.override_whitelisted_method(original), ours)
			if original.startswith("hrms.") and "hrms" not in frappe.get_installed_apps():
				continue
			self.assertIn(frappe.get_attr(ours), frappe.whitelisted, ours)
			self.assertIn(frappe.get_attr(original), frappe.whitelisted, original)  # renamed in an update: the override would be dead
			if not ours.startswith("twob_core.overrides.people."):
				continue
			self.assertEqual(frappe.allowed_http_methods_for_whitelisted_func[frappe.get_attr(ours)],
			                 frappe.allowed_http_methods_for_whitelisted_func[frappe.get_attr(original)], ours)

	def test_the_final_check_notices_an_old_list_of_hooks(self):
		self.assertNotIn("clear-cache", "\n".join(readiness.problems()))
		real = frappe.get_hooks

		def old_list(hook=None, *args, **kwargs):
			found = real(hook, *args, **kwargs)
			gone = {"permission_query_conditions": "Contact", "has_permission": "User",
			        "override_whitelisted_methods": "frappe.desk.search.get_names_for_mentions"}.get(hook)
			return {k: v for k, v in found.items() if k != gone} if gone else found

		with patch.object(frappe, "get_hooks", old_list):
			found = [p for p in readiness.problems() if "clear-cache" in p]
		self.assertEqual(len(found), 3, found)
