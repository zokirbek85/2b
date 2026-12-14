"""A2 — chart of accounts: content of NSBU 21, validation, installation, new versions and account rules
(bench run-tests --app twob_uz). Two persons, roles, company isolation and bypass attempts over HTTP:
tests/policy/test_chart.py.
"""

import copy
import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from erpnext.accounts.doctype.account.account import merge_account, update_account_number
from twob_core.dual_control import _activate
from twob_uz.charts import COMPANY_CHART, SUBJECT, TEMPLATE, company_chart, template
from twob_uz.charts.seed import read_rows
from twob_uz.frameworks import ASSIGNMENT, RULE_VERSION
from twob_uz.frameworks.registry import VERIFIED

CO, AB = "A2 Bench Co", "A2B"
CO2, AB2 = "A2 Bench Second", "A2C"
POSTER = "a2.poster@policy.test"
RULES = {"code_length": 4, "off_balance_code_length": 3, "currency": "UZS"}


def make(doctype, **values):
	return frappe.get_doc({"doctype": doctype, **values}).insert()


def act(doc):
	doc = frappe.get_doc(doc.doctype, doc.name)
	_activate(doc, "Administrator", "test")  # the second-person rule is tested over HTTP
	return doc


def company(name, abbr, **kw):
	frappe.flags.in_setup_wizard = True  # the only way to create a whole chart without the Chief Accountant
	try:
		return make("Company", **{"company_name": name, "abbr": abbr, "default_currency": "UZS", "country": "Uzbekistan",
		                          "chart_of_accounts": "Standard", **kw})
	finally:
		frappe.flags.in_setup_wizard = False


class ChartCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		company(CO, AB)
		company(CO2, AB2)
		make("User", email=POSTER, first_name="Poster", send_welcome_email=0)
		if not frappe.db.exists("Fiscal Year", {"year_start_date": ["<=", "2027-01-01"], "year_end_date": [">=", "2027-01-01"]}):
			make("Fiscal Year", year="A2 2027", year_start_date="2027-01-01", year_end_date="2027-12-31")

	def setUp(self):
		frappe.db.savepoint("a2_test")
		# what is activated on this site must not influence the test; rolled back afterwards
		frappe.db.sql(f"update `tab{RULE_VERSION}` set active_config=null where subjects=%s", SUBJECT)
		frappe.db.sql(f"update `tab{TEMPLATE}` set active_config=null")
		# Administrator has no chart authority (D18); here it stands for the Chief Accountant
		for target in ("twob_uz.charts.company_chart.has_chart_authority", "twob_core.guards.has_chart_authority"):
			p = patch(target, return_value=True)
			p.start()
			self.addCleanup(p.stop)

	def tearDown(self):
		frappe.db.rollback(save_point="a2_test")
		frappe.clear_cache()

	def version(self, start="2025-01-01", end=None, code="TEST 21", activate=True, **kw):
		doc = make(RULE_VERSION, **{"title": "chart", "framework": "NAS", "standard_code": code, "subjects": SUBJECT, "valid_from": start,
		           "valid_to": end, "legal_act": "test act", "source_url": "https://lex.uz/test", "source_status": VERIFIED,
		           "rules": json.dumps(RULES), **kw})
		return act(doc) if activate else doc

	def template(self, version, rows=None, activate=True):
		doc = make(TEMPLATE, title="test chart", rule_version=version.name, accounts=copy.deepcopy(rows or read_rows()))
		return act(doc) if activate else doc

	def assign(self, co=CO, framework="NAS", start="2025-01-01"):
		return act(make(ASSIGNMENT, company=co, framework=framework, basis="Primary", valid_from=start))

	def chart(self, tpl, co=CO, start="2027-01-01", lang="uz", activate=True):
		doc = make(COMPANY_CHART, company=co, chart_template=tpl.name, start_date=start, account_language=lang)
		return act(doc) if activate else doc

	def ready(self, rows=None, **kw):
		"""A company with the chart installed."""
		self.v = self.version()
		self.tpl = self.template(self.v, rows)
		self.assign()
		return self.chart(self.tpl, **kw)

	def acc(self, code, co=CO, field="name"):
		return frappe.db.get_value("Account", {"company": co, "account_number": code}, field)

	def new(self, number, parent, name="Test", co=CO, **kw):
		return make("Account", company=co, account_number=number, account_name=name, parent_account=self.acc(parent, co), **kw)

	def refused(self, fn, *a, text=None, **kw):
		frappe.db.savepoint("a2_refused")
		with self.assertRaises((frappe.ValidationError, frappe.PermissionError)) as e:
			fn(*a, **kw)
		if text:
			self.assertIn(text, str(e.exception))
		frappe.db.rollback(save_point="a2_refused")

	def journal(self, debit, credit, amount=100, day="2027-01-15"):
		cc = frappe.db.get_value("Company", CO, "cost_center")
		return frappe.get_doc({"doctype": "Journal Entry", "company": CO, "posting_date": day, "accounts": [
			{"account": self.acc(debit), "debit_in_account_currency": amount, "cost_center": cc},
			{"account": self.acc(credit), "credit_in_account_currency": amount, "cost_center": cc}]}).insert()

	def post(self, *a, **kw):
		from erpnext.accounts.general_ledger import make_gl_entries

		je = self.journal(*a, **kw)
		je.docstatus = 1
		frappe.set_user(POSTER)  # Administrator never posts (D18); the approval engine is tested elsewhere
		try:
			make_gl_entries(je.build_gl_map())
		finally:
			frappe.set_user("Administrator")
		return je


class TestOfficialChart(ChartCase):
	"""The data file against facts read in the official text on 2026-12-14."""

	def setUp(self):
		super().setUp()
		self.rows = {r["account_code"]: r for r in read_rows()}

	def test_size_and_structure(self):
		ledger = [r for r in self.rows.values() if len(r["account_code"]) == 4]
		summary = [r for r in ledger if r["account_code"].endswith("00")]
		self.assertEqual((len(self.rows), len(ledger), len(summary), len(self.rows) - len(ledger)), (338, 322, 74, 16))  # 99 summary numbers, 25 of them reserved
		for r in ledger:
			code = r["account_code"]
			self.assertEqual(r["parent_code"], "" if code.endswith("00") else code[:2] + "00", code)
		self.assertEqual(template.check_rows(list(self.rows.values()), RULES), [])

	def test_known_accounts(self):
		for code, official, nature, root in (
			("0870", "Оператив ижарага олинган асосий воситаларга капитал қўйилмалар", "Active", "Asset"),
			("2980", "Савдо устамаси", "Contra-active", "Asset"), ("4910", "Шубҳали қарзлар бўйича резерв", "Contra-active", "Asset"),
			("6010", "Мол етказиб берувчилар ва пудратчиларга тўловлар", "Passive", "Liability"),
			("8610", "Сотиб олинган хусусий акциялар — оддий", "Contra-passive", "Equity"),
			("9010", "Тайёр маҳсулотларни сотишдан даромадлар", "Transit", "Income"),
			("9410", "Сотиш харажатлари", "Transit", "Expense"), ("001", "Оператив ижарага олинган асосий воситалар", "Off-balance", "")):
			r = self.rows[code]
			self.assertEqual((r["official_name"], r["nature"], r["root_type"]), (official, nature, root))
		# reserved numbers of the standard have no name and are not accounts
		self.assertFalse({"1200", "2200", "3000", "5300", "7400", "8000"} & set(self.rows))

	def test_every_account_has_names_in_three_languages(self):
		for r in self.rows.values():
			self.assertRegex(r["official_name"], r"^[А-ЯЎҚҒҲЁа-яўқғҳё0-9 ,()/«»—.-]+$")
			self.assertRegex(r["name_uz"], r"^[A-Za-z0-9 ,()/'.-]+$")
			self.assertRegex(r["name_ru"], r"^[А-ЯЁа-яё0-9 ,()/.-]+$")
			self.assertRegex(r["name_en"], r"^[A-Za-z0-9 ,()/'.-]+$")

	def test_the_seeded_chart_waits_for_persons_and_nothing_is_assigned(self):
		v = frappe.db.get_value(RULE_VERSION, {"framework": "NAS", "standard_code": "NSBU 21"}, ["name", "valid_from", "registration_no", "activated_by"], as_dict=True)
		self.assertEqual((str(v.valid_from), v.registration_no), ("2025-09-24", "3593"))
		self.assertNotEqual(v.activated_by, "Administrator")
		tpl = frappe.get_doc(TEMPLATE, {"rule_version": v.name})
		self.assertEqual(len(tpl.accounts), 338)
		self.assertNotEqual(tpl.activated_by, "Administrator")


class TestTemplate(ChartCase):
	def test_invalid_charts_are_refused(self):
		v = self.version()
		base = {r["account_code"]: r for r in read_rows()}

		def broken(code, **change):
			rows = copy.deepcopy(base)
			rows[code].update(change)
			return list(rows.values())

		for rows, text in (
			([*base.values(), copy.deepcopy(base["1010"])], "used twice"),
			(broken("1010", account_code="101"), "exactly 4 digits"), (broken("1010", account_code="10A0"), "exactly 4 digits"),
			(broken("1010", account_code="１０１０"), "exactly 4 digits"),
			(broken("1010", parent_code="1200"), "is not in the chart"), (broken("1020", parent_code="1010"), "is not a summary account"),
			(broken("1010", parent_code="4400", is_group=0, root_type="Liability", nature="Passive", account_type=""), "differs from summary"),
			(broken("1010", parent_code=""), "must itself be a group"),
			(broken("1010", root_type="Liability", account_type=""), "does not fit the nature"),
			(broken("6010", account_type="Stock"), "does not fit root type"), (broken("1010", root_type=""), "does not fit the nature"),
			(broken("5210", is_group=0), "one account per currency"), (broken("5020", company_default="round_off_account"), "cannot be a company default"),
			(broken("9410", company_default="round_off_account"), "already set by"), (broken("001", is_group=1), "only a code and names"),
			(broken("1010", name_ru="x" * 121), "1 to 120"),
		):
			self.refused(self.template, v, rows, activate=False, text=text)
		self.refused(make, TEMPLATE, title="x", rule_version=v.name, accounts=[])

	def test_rule_parameters_are_checked(self):
		for bad in ({}, {**RULES, "code_length": "4"}, {**RULES, "code_length": True}, {**RULES, "off_balance_code_length": 4},
		            {**RULES, "currency": "XXX"}, {**RULES, "extra": 1}):
			self.refused(self.version, rules=json.dumps(bad), text="Chart rule parameters")
		self.refused(self.version, subjects=f"{SUBJECT}\nfinancial-statements", text="separate rule version")
		other = act(make(RULE_VERSION, title="x", framework="NAS", standard_code="TEST x", subjects="a2-test", valid_from="1990-01-01",
		                 valid_to="1990-12-31", legal_act="x", source_url="https://lex.uz/test", source_status=VERIFIED))
		self.refused(self.template, other, activate=False, text="is not about the chart")

	def test_a_chart_needs_its_verified_rule_version(self):
		v = self.version(activate=False, source_status="Not verified")
		t = self.template(v, activate=False)  # preparing is possible
		self.refused(act, t, text="is not active")
		self.refused(act, v, text="must be verified")

	def test_one_active_chart_per_rule_version_and_history_is_locked(self):
		v = self.version()
		t = self.template(v)
		second = self.template(v, activate=False)
		self.refused(act, second, text="already has an active chart")
		t.reload()
		t.accounts[0].name_uz = "Other"
		self.refused(t.save, text="can no longer change")
		t.reload()
		t.accounts = t.accounts[:-1]
		self.refused(t.save, text="can no longer change")
		self.refused(frappe.delete_doc, TEMPLATE, t.name)

	def test_a_draft_can_be_edited_and_only_the_active_state_counts(self):
		t = self.template(self.version(), activate=False)
		t.accounts[0].name_en = "Edited"
		t.save()
		self.assertIsNone(template.active_template(t.name))
		act(t)
		self.assertIn("Edited", {r["name_en"] for r in template.active_template(t.name)["accounts"]})


class TestInstallation(ChartCase):
	def test_no_chart_without_a_framework_assignment(self):
		"""D4: as long as no framework is assigned, no company can get the chart."""
		before = frappe.db.count("Account", {"company": CO})
		c = self.chart(self.template(self.version()), activate=False)
		self.refused(act, c, text="no primary accounting framework")
		self.assertIn("no primary accounting framework", company_chart.preview(c.name)["problems"][0])
		self.assertEqual(frappe.db.count("Account", {"company": CO}), before)

	def test_installation(self):
		other = frappe.get_all("Account", filters={"company": CO2}, fields=["name", "account_number", "disabled", "modified"], order_by="name")
		old = frappe.get_all("Account", {"company": CO}, pluck="name")
		c = self.ready()
		rows = {r["account_code"]: r for r in read_rows() if r["nature"] != "Off-balance"}
		live = {a.account_number: a for a in frappe.get_all("Account", {"company": CO, "disabled": 0, "account_number": ["is", "set"]}, ["*"])}
		self.assertEqual(set(live), set(rows))
		for code, a in live.items():
			r = rows[code]
			self.assertEqual((a.account_name, a.is_group, a.root_type, a.account_type or "", a.account_currency, a.twob_critical),
			                 (r["name_uz"], r["is_group"], r["root_type"], r["account_type"], "UZS", 1), code)
			self.assertEqual(frappe.db.get_value("Account", a.parent_account, "account_number") or "", r["parent_code"], code)
		roots = frappe.get_all("Account", {"company": CO, "disabled": 0, "parent_account": ["is", "not set"]}, pluck="account_name")
		self.assertEqual(sorted(roots), ["Aktivlar", "Daromadlar", "Majburiyatlar", "Xarajatlar", "Xususiy kapital"])
		# ERPNext's accounts are kept, disabled
		self.assertEqual(frappe.db.count("Account", {"name": ["in", old], "disabled": 1}), len(old))
		# the tree is consistent: every account lies inside its parent
		self.assertFalse(frappe.db.sql("""select a.name from tabAccount a join tabAccount p on p.name=a.parent_account
			where a.company=%s and not (a.lft > p.lft and a.rgt < p.rgt)""", CO))
		co = frappe.get_doc("Company", CO)
		self.assertEqual([frappe.db.get_value("Account", co.get(f), "account_number") for f in (
			"default_receivable_account", "default_payable_account", "default_cash_account", "default_bank_account",
			"default_advance_received_account", "default_advance_paid_account", "round_off_account")],
			["4010", "6010", "5010", "5110", "6310", "4310", "9430"])
		self.assertIsNone(co.default_income_account)  # the accountant chooses
		if frappe.db.table_exists("Expense Claim Account"):
			self.assertFalse(frappe.get_all("Expense Claim Account", {"company": CO, "default_account": ["in", old]}))
		self.assertFalse(frappe.get_all("Mode of Payment Account", {"company": CO, "default_account": ["in", old]}))
		# the other company is untouched
		self.assertEqual(frappe.get_all("Account", filters={"company": CO2}, fields=["name", "account_number", "disabled", "modified"], order_by="name"), other)
		self.assertIsNone(company_chart.active_chart(CO2))
		co.save()  # ERPNext and Frappe HR fill empty defaults on every save; nothing old may come back
		used = [co.get(f.fieldname) for f in co.meta.fields if f.fieldtype == "Link" and f.options == "Account"]
		self.assertFalse(set(filter(None, used)) & set(old))
		self.assertEqual(c.activation_status, "Active")

	def test_account_names_in_other_languages(self):
		self.ready(lang="ru")
		self.assertEqual(self.acc("5110", field="account_name"), "Расчетный счет")

	def test_refused_for_a_company_with_entries(self):
		frappe.get_doc({"doctype": "GL Entry", "company": CO, "account": f"Cash - {AB}", "posting_date": "2026-12-01", "debit": 1}).db_insert()
		self.refused(self.ready, text="already has ledger entries")

	def test_refused_when_existing_accounts_are_in_use(self):
		frappe.db.set_value("Warehouse", f"Stores - {AB}", "account", f"Stock In Hand - {AB}")
		self.refused(self.ready, text="Warehouse")

	def test_refused_when_another_version_is_in_force_on_the_start_date(self):
		old = self.version("2024-01-01", "2024-12-31", code="TEST 21 old")
		t_old = self.template(old)
		self.version("2025-01-01")
		self.assign()
		self.refused(self.chart, t_old, text="is in force for")
		self.refused(self.chart, t_old, start="2023-01-01", text="no primary accounting framework")

	def test_refused_for_another_company_currency(self):
		company("A2 Dollar Co", "A2D", default_currency="USD")
		t = self.template(self.version())
		self.assign("A2 Dollar Co")
		self.refused(self.chart, t, co="A2 Dollar Co", text="company currency UZS")

	def test_nothing_is_left_after_a_failure(self):
		before = frappe.get_all("Account", {"company": CO}, ["name", "disabled"], order_by="name")
		defaults = frappe.db.get_value("Company", CO, "default_cash_account")
		with patch("twob_uz.charts.company_chart._verify", side_effect=frappe.ValidationError("stop")):
			self.refused(self.ready, text="stop")
		self.assertEqual(frappe.get_all("Account", {"company": CO}, ["name", "disabled"], order_by="name"), before)
		self.assertEqual(frappe.db.get_value("Company", CO, "default_cash_account"), defaults)
		self.assertIsNone(frappe.flags.twob_chart_install)

	def test_chart_authority_is_needed(self):
		t = self.template(self.version())
		self.assign()
		c = self.chart(t, activate=False)
		with patch("twob_uz.charts.company_chart.has_chart_authority", return_value=False):
			self.refused(act, c, text="chart authority")

	def test_nfrs_company_uses_the_nas_chart_until_nfrs_has_its_own(self):
		t = self.template(self.version())
		self.assign(framework="NFRS", start="2027-01-01")
		self.chart(t)
		self.assertTrue(self.acc("6010"))

	def test_posting_and_closing_on_the_installed_chart(self):
		self.ready()
		self.post("5110", "8330", 1000)
		self.post("9420", "5110", 300)
		self.assertEqual(frappe.db.sql("select sum(debit)-sum(credit) from `tabGL Entry` where account=%s", self.acc("5110"))[0][0], 700)
		self.assertIn(frappe.db.get_value("Account", self.acc("9910"), "root_type"), ("Equity", "Liability"))  # Period Closing Voucher needs it
		self.refused(self.post, "5100", "8330")  # a summary account


class TestNewVersion(ChartCase):
	"""The real change of 24.09.2025: account 0870 was added."""

	def setUp(self):
		super().setUp()
		self.new_rows = read_rows()
		self.old_rows = [r for r in read_rows() if r["account_code"] != "0870"]
		v1 = self.version("2025-01-01", "2025-09-23", code="TEST 21")
		self.v2 = self.version("2025-09-24", code="TEST 21 new")
		self.t1 = self.template(v1, self.old_rows)
		self.assign()
		self.c = frappe.get_doc(COMPANY_CHART, self.chart(self.t1, start="2025-01-01").name)  # without the activation flag

	def move(self, rows, start="2025-10-01"):
		t2 = self.template(self.v2, rows)
		c = frappe.get_doc(COMPANY_CHART, self.c.name)
		c.update({"chart_template": t2.name, "start_date": start})
		c.save()
		return act(c)

	def edit(self, code, **change):
		rows = copy.deepcopy(self.new_rows)
		next(r for r in rows if r["account_code"] == code).update(change)
		return rows

	def test_added_account_and_unchanged_history(self):
		self.assertIsNone(self.acc("0870"))
		self.post("5110", "8330", 500)
		gl = frappe.get_all("GL Entry", {"company": CO}, ["*"], order_by="name")
		accounts = frappe.get_all("Account", {"company": CO}, ["name", "account_name", "disabled", "modified"], order_by="name")
		self.move(self.new_rows)
		self.assertEqual(frappe.db.get_value("Account", self.acc("0870"), "parent_account"), self.acc("0800"))
		self.assertEqual(frappe.get_all("GL Entry", {"company": CO}, ["*"], order_by="name"), gl)
		after = [a for a in frappe.get_all("Account", {"company": CO}, ["name", "account_name", "disabled", "modified"], order_by="name") if a.name != self.acc("0870")]
		self.assertEqual(after, accounts)

	def test_code_with_another_meaning_is_refused(self):
		self.refused(self.move, self.edit("1110", official_name="Гудвилл"), text="separate migration")
		self.refused(self.move, self.edit("9720", nature="Transit", account_type="Income Account"), text="account_type changed")

	def test_confirmed_wording_change_keeps_the_existing_name(self):
		name = self.acc("1030")
		self.move(self.edit("1030", official_name="Ёқилғи", name_uz="Yoqilg'i", wording_only=1))
		self.assertEqual(self.acc("1030"), name)

	def test_dropped_account(self):
		rows = [r for r in self.new_rows if r["account_code"] != "5520"]
		je = self.post("5520", "8330", 50)
		self.refused(self.move, rows, text="cannot be disabled")
		self.post("8330", "5520", 50)
		self.move(rows)
		self.assertEqual(self.acc("5520", field="disabled"), 1)
		self.assertTrue(frappe.db.exists("GL Entry", {"voucher_no": je.name}))

	def test_dropped_account_with_working_accounts_is_refused(self):
		self.new("44101", "4410", account_type="Tax")
		self.refused(self.move, [r for r in self.new_rows if r["account_code"] not in ("4400", "4410")], text="still has accounts")

	def test_company_language_and_dates_are_locked(self):
		self.c.reload()
		self.c.account_language = "ru"
		self.refused(self.c.save, text="can no longer change")
		self.c.reload()
		self.c.start_date = "2025-02-01"
		self.refused(self.c.save, text="another version with a later start date")
		t2 = self.template(self.v2, self.new_rows)
		self.c.reload()
		self.c.update({"chart_template": t2.name, "start_date": "2024-12-01"})
		self.refused(self.c.save, text="another version with a later start date")
		self.refused(frappe.delete_doc, COMPANY_CHART, self.c.name)
		self.t1.reload()
		self.t1.enabled = 0
		self.refused(self.t1.save, text="is in use")


class TestAccounts(ChartCase):
	def setUp(self):
		super().setUp()
		self.ready()

	def test_working_accounts(self):
		self.new("44101", "4410", "QQS", account_type="Tax")  # under the chart account
		self.new("60101", "6000", "Xorijiy yetkazib beruvchilar", account_type="Payable", account_currency="USD")  # beside it
		g = self.new("94201", "9400", "Guruh", is_group=1)
		make("Account", company=CO, account_number="942011", account_name="Ichki", parent_account=g.name)
		self.new("52101", "5210", "USD", account_type="Bank", account_currency="USD")
		for number, parent, text in (
			("", "4410", "must continue the code"), ("99", "4410", "must continue the code"), ("4499", "4400", "must continue the code"),
			("4410A", "4410", "must continue the code"), ("12001", "4410", "must continue the code"), ("44001", "4400", "must continue the code"),
			("0011", "4400", "must continue the code"), ("60102", "4410", "belongs under"), ("64101", "6400", None)):
			if text:
				self.refused(self.new, number, parent, number or "x", text=text)
			else:
				self.new(number, parent, number)
		self.refused(self.new, "52102", "5210", "UZS", account_type="Bank", text="is for foreign currency")

	def test_chart_accounts_do_not_change(self):
		a = lambda: frappe.get_doc("Account", self.acc("6010"))  # noqa: E731
		for change in ({"account_name": "Boshqa"}, {"account_type": "Tax"}, {"parent_account": self.acc("6100")}, {"account_currency": "USD"},
		               {"account_number": ""}, {"account_number": "60109"}, {"account_number": "60109", "disabled": 1}):
			doc = a()
			doc.update(change)
			with self.subTest(change=change):
				self.refused(doc.save)
		g = frappe.get_doc("Account", self.acc("4410"))
		self.refused(g.convert_group_to_ledger, text="statutory chart")
		self.refused(frappe.delete_doc, "Account", self.acc("6010"), text="cannot be deleted")
		from erpnext.accounts.doctype.chart_of_accounts_importer.chart_of_accounts_importer import unset_existing_data

		for dt in ("Sales Taxes and Charges Template", "Purchase Taxes and Charges Template"):
			frappe.db.delete(dt, {"company": CO})  # otherwise ERPNext stops at a template, before it reaches the accounts
		self.refused(unset_existing_data, CO, text="statutory chart and cannot be deleted")  # ERPNext's importer replaces a whole chart
		self.refused(make, "Account", company=CO, account_name="Root", is_group=1, root_type="Asset", report_type="Balance Sheet",
		             text="no other top-level")
		old = frappe.get_doc("Account", f"Cash - {AB}")
		old.disabled = 0
		self.refused(old.save, text="not in use")

	def test_a_chart_account_may_be_disabled_and_enabled(self):
		doc = frappe.get_doc("Account", self.acc("1110"))
		for value in (1, 0):
			doc.disabled = value
			doc.save()
		doc.disabled = 1
		doc.save()
		doc.update({"disabled": 0, "account_type": ""})
		self.refused(doc.save)

	def test_a_chart_account_may_be_divided(self):
		doc = frappe.get_doc("Account", self.acc("9420"))
		doc.convert_ledger_to_group()
		self.new("94201", "9420", "Ofis")

	def test_renaming_paths_that_skip_validation(self):
		w = self.new("94201", "9400", "Ofis").name
		self.refused(update_account_number, self.acc("6010"), "Boshqa", "6010", text="statutory chart")
		self.refused(update_account_number, self.acc("6010"), self.acc("6010", field="account_name"), "60109", text="statutory chart")
		self.refused(update_account_number, w, "Ofis", "70001", text="must continue the code")
		self.refused(update_account_number, w, "Ofis", "60101", text="belongs under")
		self.refused(update_account_number, w, "Ofis", "", text="must continue the code")
		self.refused(frappe.rename_doc, "Account", w, "Anything", force=1, text="follows from its number")
		x = self.new("94202", "9400", "Ofis 2").name
		self.refused(merge_account, x, w, text="cannot be merged")
		self.assertEqual(update_account_number(w, "Yangi", "94203"), f"94203 - Yangi - {AB}")

	def test_the_chart_is_not_copied_to_another_company(self):
		self.refused(company, "A2 Copy Co", "A2X", create_chart_of_accounts_based_on="Existing Company", existing_company=CO, text="cannot be copied")

	def test_other_companies_keep_the_erpnext_rules(self):
		make("Account", company=CO2, account_name="Free name", parent_account=f"Indirect Expenses - {AB2}")

	def test_vat_setup_uses_accounts_of_the_chart(self):
		from twob_uz.vat import SETUP, rules

		frappe.db.sql(f"update `tab{RULE_VERSION}` set active_config=null where subjects=%s", rules.SUBJECT)
		self.version(code="TEST VAT", subjects=rules.SUBJECT, rules='{"standard_rate": 12}')
		out, inp = self.new("64101", "6410", "QQS", account_type="Tax").name, self.new("44101", "4410", "QQS", account_type="Tax").name
		self.assertTrue(act(make(SETUP, company=CO, output_account=out, input_account=inp)).active_config)
