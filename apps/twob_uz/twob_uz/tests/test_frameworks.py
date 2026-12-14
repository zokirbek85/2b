"""A1 — accounting framework registry and resolver (bench run-tests --app twob_uz).

Two-person activation over HTTP, roles and concurrency: tests/policy/test_framework_registry.py.
"""

import json
import pathlib
import re
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from twob_core.dual_control import _activate, activate, config_function
from twob_uz.frameworks import ASSIGNMENT, FRAMEWORK, RULE_VERSION, seed
from twob_uz.frameworks.registry import VERIFIED, overlaps
from twob_uz.frameworks.resolver import (FrameworkNotAssigned, RuleVersionNotFound, assignments_on, framework_chain,
                                         primary_framework, rule_for, rule_version)

APP = pathlib.Path(__file__).resolve().parents[1]


class RegistryCase(IntegrationTestCase):
	"""Own frameworks (T-NAS, T-NFRS, T-IFRS) and own companies; everything is rolled back after each test."""

	def setUp(self):
		frappe.set_user("Administrator")
		frappe.db.savepoint("a1_test")
		self.c1, self.c2 = self.company("A1 One", "A1O"), self.company("A1 Two", "A1T")
		for book in ("T-IFRS", "T-MGMT"):
			frappe.get_doc({"doctype": "Finance Book", "finance_book_name": book}).insert()
		self.framework("T-NAS")
		self.framework("T-NFRS", continues_from="T-NAS")
		self.framework("T-IFRS", requires_finance_book=1)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point="a1_test")

	def company(self, name, abbr):
		doc = frappe.get_doc({"doctype": "Company", "company_name": name, "abbr": abbr, "default_currency": "UZS", "country": "Uzbekistan"})
		doc.name = name
		doc.db_insert()  # no chart of accounts needed here
		return name

	def make(self, doctype, activated=True, **values):
		doc = frappe.get_doc({"doctype": doctype, **values}).insert()
		return self.act(doc) if activated else doc

	def act(self, doc):
		doc = frappe.get_doc(doc.doctype, doc.name)
		_activate(doc, "Administrator", "test")  # the second-person rule itself is tested over HTTP
		return doc

	def framework(self, code, **kw):
		return self.make(FRAMEWORK, framework_code=code, title=code, **kw)

	def rules(self, framework="T-NAS", code="S 1", subjects="vat", start="2025-01-01", end=None, activated=True, **kw):
		return self.make(RULE_VERSION, activated, **{"title": code, "framework": framework, "standard_code": code, "subjects": subjects,
		                 "valid_from": start, "valid_to": end, "legal_act": "test act", "source_url": "https://lex.uz/test",
		                 "source_status": VERIFIED, **kw})

	def assign(self, framework="T-NAS", start="2025-01-01", end=None, company=None, activated=True, **kw):
		return self.make(ASSIGNMENT, activated, **{"company": company or self.c1, "framework": framework, "valid_from": start, "valid_to": end, **kw})

	def refused(self, fn, *a, text=None, exc=frappe.ValidationError, **kw):
		with self.assertRaises((exc, frappe.PermissionError)) as cm:
			fn(*a, **kw)
		if text:
			self.assertIn(text, str(cm.exception))

	def change(self, doc, **values):
		doc = frappe.get_doc(doc.doctype, doc.name)
		doc.update(values)
		return doc.save()


class TestPeriods(RegistryCase):
	def test_overlap_is_inclusive_on_both_ends(self):
		p = lambda a, b: {"valid_from": a, "valid_to": b}  # noqa: E731
		year = p("2026-01-01", "2026-12-31")
		for other, want in ((p("2027-01-01", None), False), (p("2026-12-31", None), True), (p("2025-01-01", "2025-12-31"), False),
		                    (p("2025-01-01", "2026-01-01"), True), (p("2025-01-01", None), True), (p("2026-06-01", "2026-06-01"), True)):
			self.assertEqual(overlaps(year, other), want, other)
			self.assertEqual(overlaps(other, year), want, other)

	def test_second_primary_framework_in_the_same_period_is_refused(self):
		self.assign("T-NAS", "2025-01-01", "2026-12-31")
		self.refused(self.assign, "T-NFRS", "2026-12-31", text="exactly one primary framework")
		self.refused(self.assign, "T-NFRS", "2024-01-01", text="exactly one primary framework")
		self.assign("T-NFRS", "2027-01-01")  # the next day is fine
		self.assign("T-NAS", "2025-01-01", company=self.c2)  # another company is independent

	def test_two_overlapping_drafts_cannot_both_be_activated(self):
		a, b = self.assign("T-NAS", activated=False), self.assign("T-NFRS", activated=False)
		self.act(a)
		self.refused(self.act, b, text="exactly one primary framework")

	def test_end_date_before_start_is_refused(self):
		self.refused(self.assign, start="2026-01-02", end="2026-01-01", text="Valid To")
		self.assign(start="2026-01-01", end="2026-01-01")  # one day is valid

	def test_extending_the_end_date_into_the_next_period_is_refused(self):
		a = self.assign("T-NAS", "2025-01-01", "2026-12-31")
		self.assign("T-NFRS", "2027-01-01")
		self.refused(self.change, a, valid_to="2027-01-01", text="exactly one primary framework")
		self.refused(self.change, a, valid_to=None, text="exactly one primary framework")

	def test_rule_versions_overlap_by_subject_or_standard(self):
		self.rules(code="S 1", subjects="vat\nprofit-tax", end="2026-12-31")
		self.refused(self.rules, code="S 2", subjects="profit-tax", start="2026-06-01", text="profit-tax")
		self.refused(self.rules, code="s  1", subjects="other", start="2026-06-01", text="Overlaps")
		self.rules(code="S 2", subjects="other")
		self.rules(code="S 1", subjects="vat", start="2027-01-01")
		self.rules("T-NFRS", code="S 1", subjects="vat")  # another framework is independent

	def test_disabled_record_frees_the_period_and_cannot_return_over_a_new_one(self):
		a = self.assign("T-NAS")
		a = self.act(self.change(a, enabled=0))
		self.assign("T-NFRS")
		self.refused(self.change, a, enabled=1, text="exactly one primary framework")


class TestAssignmentRules(RegistryCase):
	def test_finance_book_requirements(self):
		self.refused(self.assign, "T-IFRS", basis="Parallel", text="Finance Book is required")
		self.refused(self.assign, "T-IFRS", basis="Primary", text="Finance Book is required")
		self.refused(self.assign, "T-NAS", finance_book="T-IFRS", text="leave it empty")
		self.assign("T-IFRS", basis="Parallel", finance_book="T-IFRS")

	def test_one_finance_book_never_serves_two_frameworks(self):
		self.assign("T-IFRS", end="2025-12-31", basis="Parallel", finance_book="T-IFRS")
		self.refused(self.assign, "T-NFRS", "2026-01-01", basis="Parallel", finance_book="T-IFRS", text="already belongs")
		self.assign("T-NFRS", "2026-01-01", basis="Parallel", finance_book="T-MGMT")
		self.assign("T-IFRS", "2026-01-01", basis="Parallel", finance_book="T-IFRS")  # same framework, next period

	def test_same_framework_cannot_be_primary_and_parallel(self):
		self.assign("T-NAS")
		self.refused(self.assign, "T-NAS", basis="Parallel", finance_book="T-MGMT", text="already assigned")

	def test_default_finance_book_cannot_be_a_parallel_book(self):
		self.assign("T-IFRS", basis="Parallel", finance_book="T-IFRS")
		doc = frappe.get_doc("Company", self.c1)
		doc.default_finance_book = "T-IFRS"
		from twob_uz.frameworks.registry import guard_company_default_book

		self.refused(guard_company_default_book, doc, text="cannot be the default book")
		self.assertIn("twob_uz.frameworks.registry.guard_company_default_book", frappe.get_hooks("doc_events")["Company"]["validate"])
		frappe.db.set_value("Company", self.c2, "default_finance_book", "T-IFRS")
		self.refused(self.assign, "T-IFRS", company=self.c2, basis="Parallel", finance_book="T-IFRS", text="default book")


class TestLockAndSource(RegistryCase):
	def test_activated_record_is_locked_except_end_date_and_enabled(self):
		a = self.assign("T-NAS", "2025-01-01")
		for values in ({"valid_from": "2024-01-01"}, {"framework": "T-NFRS"}, {"company": self.c2},
		               {"basis": "Parallel", "finance_book": "T-MGMT"}):
			self.refused(self.change, a, text="can no longer change", **values)
		r = self.rules(rules='{"rate": 12}')
		for values in ({"rules": '{"rate": 15}'}, {"valid_from": "2024-01-01"}, {"subjects": "vat\nother"}, {"legal_act": "x"},
		               {"standard_code": "S 9"}, {"source_status": "Not verified"}):
			self.refused(self.change, r, text="can no longer change", **values)
		self.refused(self.change, frappe.get_doc(FRAMEWORK, "T-NFRS"), continues_from=None, text="can no longer change")
		self.change(r, valid_to="2026-12-31")
		self.change(a, valid_to="2026-12-31")

	def test_draft_changes_are_not_in_force_until_activated(self):
		a = self.assign("T-NAS")
		a = self.change(a, valid_to="2026-12-31")
		self.assertEqual(a.activation_status, "Pending activation")
		self.assertEqual(primary_framework(self.c1, "2027-06-01")["framework"], "T-NAS")  # still the activated state
		self.act(a)
		self.refused(primary_framework, self.c1, "2027-06-01", exc=FrameworkNotAssigned)

	def test_unverified_source_cannot_be_activated(self):
		self.refused(self.rules, source_status="Not verified", text="must be verified")
		self.refused(self.rules, source_url="http://lex.uz/x", text="https://")

	def test_rule_parameters_must_be_a_json_object(self):
		for bad in ("{", "[1]", "12"):
			self.refused(self.rules, rules=bad, text="JSON")
		for bad in ("", "Финансы", "a b", "-x"):
			self.refused(self.rules, subjects=bad, exc=frappe.ValidationError)

	def test_framework_in_use_cannot_be_disabled_or_deleted(self):
		self.assign("T-NFRS")
		self.refused(self.change, frappe.get_doc(FRAMEWORK, "T-NFRS"), enabled=0, text="in use")
		self.refused(self.change, frappe.get_doc(FRAMEWORK, "T-NAS"), enabled=0, text="in use")  # T-NFRS continues from it
		self.refused(frappe.delete_doc, FRAMEWORK, "T-IFRS", text="has been in force")

	def test_records_cannot_be_deleted(self):
		for doc in (self.assign(), self.rules()):
			self.refused(frappe.delete_doc, doc.doctype, doc.name, text="has been in force")
		# a draft is already referenced by the audit trail, so the framework keeps it as well
		draft = self.assign(company=self.c2, activated=False)
		self.refused(frappe.delete_doc, ASSIGNMENT, draft.name, exc=frappe.LinkExistsError)

	def test_circular_continuation_is_refused(self):
		self.refused(self.framework, "T-SELF", continues_from="T-SELF", exc=frappe.ValidationError)
		a = self.make(FRAMEWORK, False, framework_code="T-A", title="A")
		self.make(FRAMEWORK, False, framework_code="T-B", title="B", continues_from="T-A")
		self.refused(self.change, a, continues_from="T-B", text="circle")

	def test_nothing_is_activated_on_a_pending_framework(self):
		self.make(FRAMEWORK, False, framework_code="T-PEND", title="pending")
		for fn in (self.rules, self.assign):
			self.refused(fn, "T-PEND", text="not active")


CHART_RULES = {"code_length": 4, "off_balance_code_length": 3, "currency": "UZS"}  # A2 checks the parameters of this subject


class TestResolver(RegistryCase):
	def setUp(self):
		super().setUp()
		self.nas1 = self.rules("T-NAS", "NSBU 1", "financial-statements\naccounting-policy", "2025-01-01", "2026-12-31")
		self.nas21 = self.rules("T-NAS", "NSBU 21", "chart-of-accounts", "2025-01-01", rules=json.dumps(CHART_RULES))
		self.nfrs1 = self.rules("T-NFRS", "NSFO 1", "financial-statements", "2027-01-01")
		self.nfrs2 = self.rules("T-NFRS", "NSFO 2", "accounting-policy", "2027-01-01")
		self.assign("T-NAS", "2025-01-01", "2026-12-31")
		self.assign("T-NFRS", "2027-01-01")
		self.assign("T-IFRS", "2026-01-01", basis="Parallel", finance_book="T-IFRS")

	def test_transition_from_nas_to_nfrs_on_the_exact_day(self):
		for day, framework, version in (("2026-12-31", "T-NAS", self.nas1), ("2027-01-01", "T-NFRS", self.nfrs1)):
			self.assertEqual(primary_framework(self.c1, day)["framework"], framework)
			self.assertEqual(rule_for(self.c1, "financial-statements", day)["name"], version.name)

	def test_subject_not_yet_replaced_continues_under_nas(self):
		v = rule_for(self.c1, "chart-of-accounts", "2027-06-30")
		self.assertEqual((v["name"], v["framework"], v["rules"]), (self.nas21.name, "T-NAS", CHART_RULES))
		self.assertEqual(framework_chain("T-NFRS"), ["T-NFRS", "T-NAS"])

	def test_later_nfrs_version_takes_over_one_subject_only(self):
		new = self.rules("T-NFRS", "NSFO 21", "chart-of-accounts", "2028-01-01", rules=json.dumps(CHART_RULES))
		self.assertEqual(rule_for(self.c1, "chart-of-accounts", "2027-12-31")["name"], self.nas21.name)
		self.assertEqual(rule_for(self.c1, "chart-of-accounts", "2028-01-01")["name"], new.name)

	def test_parallel_framework_has_its_own_book_and_no_nas_fallback(self):
		a = assignments_on(self.c1, "2026-06-01")
		self.assertEqual([(r["framework"], r["finance_book"]) for r in a["parallel"]], [("T-IFRS", "T-IFRS")])
		self.assertIsNone(a["primary"]["finance_book"])
		self.refused(rule_for, self.c1, "chart-of-accounts", "2026-06-01", framework="T-IFRS", exc=RuleVersionNotFound)
		self.refused(rule_for, self.c1, "chart-of-accounts", "2025-06-01", framework="T-IFRS", exc=FrameworkNotAssigned)
		self.refused(rule_for, self.c1, "chart-of-accounts", "2026-06-01", framework="T-NFRS", exc=FrameworkNotAssigned)

	def test_it_never_guesses(self):
		self.refused(primary_framework, self.c1, "2024-12-31", exc=FrameworkNotAssigned)
		self.refused(primary_framework, self.c2, "2026-06-01", exc=FrameworkNotAssigned)
		self.refused(rule_for, self.c1, "vat", "2026-06-01", exc=RuleVersionNotFound)
		for empty in (None, ""):
			self.refused(primary_framework, self.c1, empty, text="date is required")

	def test_two_records_in_force_through_direct_sql_are_refused_not_chosen(self):
		extra = self.assign("T-NAS", company=self.c2)
		cfg = json.loads(extra.active_config)
		frappe.db.sql(f"update `tab{ASSIGNMENT}` set company=%s, active_config=%s where name=%s",
		              (self.c1, json.dumps({**cfg, "company": self.c1}), extra.name))
		self.refused(primary_framework, self.c1, "2026-06-01", text="more than one record")


class TestDualControlIntegration(RegistryCase):
	def test_administrator_cannot_activate(self):
		self.refused(activate, ASSIGNMENT, self.assign(activated=False).name, exc=frappe.PermissionError)

	def test_only_registered_document_types_are_dual_controlled(self):
		for dt in (FRAMEWORK, RULE_VERSION, ASSIGNMENT, "TwoB Approval Rule", "TwoB Security Settings"):
			self.assertTrue(callable(config_function(dt)), dt)
		for dt in ("User", "Company", "Journal Entry", ""):
			self.assertIsNone(config_function(dt), dt)

	def test_failure_while_logging_the_activation_leaves_the_draft_pending(self):
		draft = self.assign(activated=False)
		frappe.db.savepoint("a1_request")  # a web request rolls back as a whole; HTTP variant in tests/policy
		with patch("twob_core.approvals.engine.log_event", side_effect=RuntimeError("injected")):
			with self.assertRaises(RuntimeError):
				self.act(draft)
		frappe.db.rollback(save_point="a1_request")
		row = frappe.db.get_value(ASSIGNMENT, draft.name, ["activation_status", "active_config"])
		self.assertEqual(row, ("Pending activation", None))
		self.refused(primary_framework, self.c1, "2026-06-01", exc=FrameworkNotAssigned)


class TestSeedAndTranslations(IntegrationTestCase):
	def test_seed_is_idempotent_and_rule_versions_wait_for_a_person(self):
		count = lambda: [frappe.db.count(dt) for dt in (FRAMEWORK, RULE_VERSION, ASSIGNMENT, "Finance Book")]  # noqa: E731
		before = count()
		seed.seed()
		self.assertEqual(count(), before)
		for code in ("NAS", "NFRS", "IFRS"):
			self.assertEqual(frappe.db.get_value(FRAMEWORK, code, "activation_status"), "Active")
		for spec in seed.RULE_VERSIONS:
			row = frappe.db.get_value(RULE_VERSION, {"standard_code": spec["standard_code"], "framework": spec["framework"]},
			                          ["activated_by", "activation_status", "owner"], as_dict=True)
			self.assertTrue(row, spec["standard_code"])
			self.assertNotEqual(row.activated_by, "Administrator")  # never activated by the installer

	def test_seeded_rule_versions_cannot_be_activated_before_the_official_text_is_checked(self):
		self.assertFalse([s for s in seed.RULE_VERSIONS if s.get("source_status")])
		for spec in seed.RULE_VERSIONS:
			flt = {"standard_code": spec["standard_code"], "framework": spec["framework"], "source_status": "Not verified"}
			for name in frappe.get_all(RULE_VERSION, flt, pluck="name"):
				with self.assertRaises(frappe.ValidationError) as e:
					_activate(frappe.get_doc(RULE_VERSION, name), "Administrator", "test")
				self.assertIn("must be verified", str(e.exception))

	def test_every_label_and_message_is_translated(self):
		texts = set()
		for dt in (FRAMEWORK, RULE_VERSION, ASSIGNMENT, "TwoB VAT Setup"):
			texts.add(dt)
			for df in frappe.get_meta(dt).fields:
				texts |= {t for t in (df.label, df.description) if t}
				if df.fieldtype == "Select":
					texts |= set(df.options.split("\n"))
		for f in [*(APP / "frameworks").glob("*.py"), *(APP / "vat").glob("*.py"), *APP.glob("twob_uzbekistan/doctype/*/*.js")]:
			texts |= set(re.findall(r'_\("((?:[^"\\]|\\.)*)"[,)]', f.read_text())) | set(re.findall(r"_\('((?:[^'\\]|\\.)*)'\)", f.read_text()))
		texts = {t.replace('"', '\\"') for t in texts}  # as written in a .po file
		for lang in ("uz", "ru"):
			po = (APP / "locale" / f"{lang}.po").read_text()
			entries = dict(re.findall(r'^msgid "(.+)"\nmsgstr "(.*)"$', po, re.M))
			missing = sorted(t for t in texts if not entries.get(t))
			self.assertFalse(missing, f"{lang}: {missing}")
			for t in texts:  # placeholders must survive translation
				self.assertEqual(sorted(re.findall(r"\{\d\}", t)), sorted(re.findall(r"\{\d\}", entries[t])), (lang, t))
