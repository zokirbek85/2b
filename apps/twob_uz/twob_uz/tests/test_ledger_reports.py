"""C2: trial balance (ОСВ), account card and correspondence sheet (шахматка).

The rows are written and reversed by ERPNext's own posting functions, so the shape of the ledger is the real
one. Real documents, approvals and roles over HTTP: tests/policy/test_ledger_reports.py.
"""

import json
import pathlib
import random
import time
from collections import defaultdict
from decimal import Decimal

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, getdate

from erpnext.accounts.general_ledger import make_gl_entries, make_reverse_gl_entries
from twob_uz.ledger import pairs, reports
from twob_uz.ledger.source import Scope

CO, AB = "C2 Bench Co", "C2B"
CO2, AB2 = "C2 Other Co", "C2O"
CHIEF = "c2.chief@bench.test"  # Administrator may not post (D18): a named Chief Accountant of this company does
NOV, DEC = ("2026-11-01", "2026-11-30"), ("2026-12-01", "2026-12-31")
D = Decimal


def make(doctype, **values):
	return frappe.get_doc({"doctype": doctype, **values}).insert()


class LedgerCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		frappe.db.set_single_value("Accounts Settings", "enable_immutable_ledger", 1)
		frappe.flags.in_setup_wizard = True  # the only way to create a whole chart without the Chief Accountant
		try:
			for name, abbr in ((CO, AB), (CO2, AB2)):
				make("Company", company_name=name, abbr=abbr, default_currency="UZS", country="Uzbekistan", chart_of_accounts="Standard")
		finally:
			frappe.flags.in_setup_wizard = False
		for code, name, parent, kind, currency in (("4010", "Customers", "Accounts Receivable", "Receivable", "UZS"),
		                                           ("6010", "Suppliers", "Accounts Payable", "Payable", "UZS"),
		                                           ("5010", "Cash desk", "Cash In Hand", "Cash", "UZS"),
		                                           ("5210", "Currency account", "Bank Accounts", "Bank", "USD"),
		                                           ("9010", "Revenue", "Direct Income", "Income Account", "UZS"),
		                                           ("9110", "Cost of sales", "Direct Expenses", "Expense Account", "UZS"),
		                                           ("9430", "Other costs", "Indirect Expenses", "Expense Account", "UZS"),
		                                           ("2810", "Goods", "Current Assets", "", "UZS"),
		                                           ("6410", "VAT payable", "Duties and Taxes", "Tax", "UZS"),
		                                           ("8330", "Capital", "Equity", "Equity", "UZS")):
			make("Account", company=CO, account_name=name, account_number=code, parent_account=cls.parent(parent), account_type=kind, account_currency=currency)
		cls.a = {r.account_number: r.name for r in frappe.get_all("Account", {"company": CO, "account_number": ["is", "set"]}, ["name", "account_number"])}
		for c in ("C2 Alfa", "C2 Beta"):
			make("Customer", customer_name=c, customer_type="Company")
			make("Supplier", supplier_name=c, supplier_group=frappe.db.get_value("Supplier Group", {"is_group": 0}))
		cls.cc = f"Main - {AB}"
		cls.unit = make("Cost Center", cost_center_name="C2 Unit", company=CO, parent_cost_center=f"{CO} - {AB}", is_group=0).name

		if not frappe.db.exists("User", CHIEF):
			# test fixture only, rolled back with the class: the same way as in twob_core/tests/test_bypass.py
			frappe.flags.twob_access_apply = True
			try:
				make("User", email=CHIEF, first_name="C2 Chief", send_welcome_email=0, user_type="System User", roles=[{"role": "2B Chief Accountant"}])
				make("User Permission", user=CHIEF, allow="Company", for_value=CO, apply_to_all_doctypes=1)
			finally:
				frappe.flags.twob_access_apply = False

	@classmethod
	def parent(cls, name):
		return frappe.db.get_value("Account", {"company": CO, "account_name": name, "is_group": 1}) or frappe.db.get_value(
			"Account", {"company": CO, "is_group": 1, "root_type": {"Direct Income": "Income", "Equity": "Equity"}.get(name, "Asset"), "parent_account": ["is", "set"]})

	def setUp(self):
		frappe.db.savepoint("c2_test")
		self.number = 0
		frappe.set_user(CHIEF)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point="c2_test")

	# ---------------------------------------------------------------- helpers

	def post(self, day, *lines, voucher=None, company=CO):
		"""lines: (account number or name, debit, credit, {extra}). Returns the document number."""
		self.number += 1
		voucher = voucher or f"C2-{self.number:04d}"
		if not frappe.db.exists("Journal Entry", voucher):  # the payment ledger checks that the document exists
			frappe.get_doc({"doctype": "Journal Entry", "name": voucher, "company": company, "posting_date": day, "docstatus": 1}).db_insert()
		sides = {True: [], False: []}
		for acc, dr, cr, *_x in lines:
			sides[bool(dr)].append(self.a.get(acc, acc))
		out = []
		for acc, dr, cr, *extra in lines:
			extra = extra[0] if extra else {}
			rate = extra.pop("rate", 1)
			out.append(frappe._dict({"doctype": "GL Entry", "company": company, "posting_date": getdate(day), "voucher_type": "Journal Entry", "voucher_no": voucher,
			           "account": self.a.get(acc, acc), "debit": dr, "credit": cr, "debit_in_account_currency": dr / rate, "credit_in_account_currency": cr / rate,
			           "account_currency": "UZS", "cost_center": self.cc if company == CO else f"Main - {AB2}", "remarks": "test", "is_opening": "No",
			           "against": ", ".join(sorted(set(sides[not dr]))), **extra}))
		make_gl_entries(out, merge_entries=False)
		return voucher

	def cancel(self, voucher, day):
		make_reverse_gl_entries(voucher_type="Journal Entry", voucher_no=voucher, posting_date=getdate(day))

	def osv(self, period, **kw):
		scope = Scope({"company": CO, "from_date": period[0], "to_date": period[1], **kw})
		accounts, parties, cancelled = reports.trial_balance(scope)
		self.scope = scope
		return {scope.accounts[n].account_number or n: tuple(v[c] for c in reports.COLUMNS) for n, v in accounts.items()}

	def check(self, period):
		"""The control sums between the three reports, for every account. Returns the trial balance."""
		out = self.osv(period)
		f = {"company": CO, "from_date": period[0], "to_date": period[1]}
		total = [sum((v[i] for v in out.values()), D(0)) for i in range(6)]
		self.assertEqual(total[0], total[1])
		self.assertEqual(total[2], total[3])
		self.assertEqual(total[4], total[5])
		cells, share, _cancelled = reports.matrix(Scope(f))
		self.assertEqual(sum((v for (d, c), v in cells.items() if d), D(0)), total[2])
		self.assertEqual(sum((v for (d, c), v in cells.items() if c), D(0)), total[3])
		for code, (od, oc, dr, cr, cd, cc) in out.items():
			account = self.a.get(code, code)
			self.assertEqual(od - oc + dr - cr, cd - cc, code)
			self.assertEqual(sum((v for (d, c), v in cells.items() if d == account), D(0)), dr, code)
			self.assertEqual(sum((v for (d, c), v in cells.items() if c == account), D(0)), cr, code)
			data = reports.account_card_report({**f, "account": account})[1]
			last = data[-1]
			signed = D(str(last["balance"])) * (1 if last["side"] == "Dr" else -1)
			self.assertEqual((D(str(last["debit"])), D(str(last["credit"])), signed), (dr, cr, cd - cc), code)
		for (d, c), v in cells.items():  # every cell opens to documents of exactly that amount
			lines = reports.correspondence_entries_report({**f, "debit_account": d, "credit_account": c})[1]
			self.assertEqual(D(str(lines[-1]["amount"])), v)
		everything = reports.correspondence_entries_report(f)[1]
		self.assertEqual(D(str(everything[-1]["amount"])) if everything else 0, total[2])
		return out

	def cells(self, period):
		code = {v: k for k, v in self.a.items()}
		return {(code.get(d), code.get(c)): v for (d, c), v in reports.matrix(Scope({"company": CO, "from_date": period[0], "to_date": period[1]}))[0].items()}


class TestLedgerReports(LedgerCase):
	def test_an_ordinary_month(self):
		self.post("2026-11-02", ("5010", 1000, 0), ("8330", 0, 1000))
		self.post("2026-11-10", ("9430", 300.55, 0), ("5010", 0, 300.55))
		out = self.check(NOV)
		self.assertEqual(out["5010"], (0, 0, D("1000.00"), D("300.55"), D("699.45"), 0))
		self.assertEqual(out["8330"], (0, 0, 0, 1000, 0, 1000))
		self.assertEqual(self.cells(NOV), {("5010", "8330"): D(1000), ("9430", "5010"): D("300.55")})

	def test_a_period_without_entries(self):
		self.assertEqual(self.check(NOV), {})
		columns, data, _n, _c, summary = reports.trial_balance_report({"company": CO, "from_date": NOV[0], "to_date": NOV[1]})
		self.assertEqual((data, summary), ([], None))
		self.assertEqual(reports.correspondence_sheet_report({"company": CO, "from_date": NOV[0], "to_date": NOV[1]})[1], [])
		card = reports.account_card_report({"company": CO, "from_date": NOV[0], "to_date": NOV[1], "account": self.a["5010"]})[1]
		self.assertEqual([r["balance"] for r in card], [0.0, 0.0])

	def test_opening_balances_come_from_before_the_period(self):
		self.post("2026-10-31", ("5010", 1000, 0), ("8330", 0, 1000))
		self.post("2026-11-30", ("9430", 200, 0), ("5010", 0, 200))
		self.post("2026-12-01", ("9430", 50, 0), ("5010", 0, 50))
		out = self.check(DEC)
		self.assertEqual(out["5010"], (800, 0, 0, 50, 750, 0))
		self.assertEqual(out["8330"], (0, 1000, 0, 0, 0, 1000))
		self.assertEqual(self.check(NOV)["5010"], (1000, 0, 0, 200, 800, 0))

	def test_a_document_with_several_rows_is_not_divided_by_guess(self):
		self.post("2026-11-05", ("9430", 70, 0), ("9110", 30, 0), ("5010", 0, 100))  # one credit account: exact
		self.post("2026-11-06", ("9430", 60, 0), ("9110", 40, 0), ("5010", 0, 80), ("2810", 0, 20))  # two and two
		self.check(NOV)
		self.assertEqual(self.cells(NOV), {("9430", "5010"): 70, ("9110", "5010"): 30, ("9430", None): 60, ("9110", None): 40,
		                                   (None, "5010"): 80, (None, "2810"): 20})
		columns, data, _n, _c, summary = reports.correspondence_sheet_report({"company": CO, "from_date": NOV[0], "to_date": NOV[1]})
		self.assertEqual(data[-1]["total"], 200.0)  # the undetermined 100 counts once
		self.assertNotIn("total", next(r for r in data if r["is_open"]))
		self.assertIn(100.0, [c["value"] for c in summary])
		card = reports.account_card_report({"company": CO, "from_date": NOV[0], "to_date": NOV[1], "account": self.a["9430"]})[1]
		self.assertEqual([r.get("against") for r in card[1:-1]], ["5010 Cash desk", "Not determined"])

	def test_separate_operations_of_one_document_are_told_apart(self):
		"""A sales invoice of goods: revenue with VAT, and cost of sales. ERPNext links the rows in `against`."""
		customer = {"party_type": "Customer", "party": "C2 Alfa"}
		self.post("2026-11-07", ("4010", 112, 0, {**customer, "against": self.a["9010"]}), ("9010", 0, 100, {"against": "C2 Alfa"}),
		          ("6410", 0, 12, {"against": "C2 Alfa"}), ("9110", 60, 0, {"against": self.a["2810"]}), ("2810", 0, 60, {"against": self.a["9110"]}))
		self.check(NOV)
		self.assertEqual(self.cells(NOV), {("4010", "9010"): 100, ("4010", "6410"): 12, ("9110", "2810"): 60})

	def test_a_wrong_text_in_against_never_makes_a_pair(self):
		self.post("2026-11-07", ("9430", 60, 0, {"against": self.a["2810"]}), ("9110", 40, 0, {"against": self.a["5010"]}),
		          ("5010", 0, 80, {"against": "x"}), ("2810", 0, 20, {"against": ""}))  # groups would not balance: 60/20 and 40/80
		self.check(NOV)
		self.assertEqual({k for k in self.cells(NOV)}, {("9430", None), ("9110", None), (None, "5010"), (None, "2810")})

	def test_one_balanced_group_does_not_prove_the_text(self):
		"""Only when every group balances is `against` believed; otherwise nothing of the document is."""
		self.post("2026-11-07", ("9430", 100, 0, {"against": self.a["5010"]}), ("5010", 0, 100, {"against": self.a["9430"]}),
		          ("9110", 60, 0, {"against": self.a["2810"]}), ("2810", 0, 20, {"against": self.a["9110"]}),
		          ("8330", 40, 0, {"against": self.a["9010"]}), ("9010", 0, 80, {"against": self.a["8330"]}))
		self.check(NOV)
		self.assertTrue(all(None in k for k in self.cells(NOV)), self.cells(NOV))

	def test_cancelled_in_the_same_month(self):
		self.post("2026-11-02", ("5010", 1000, 0), ("8330", 0, 1000))
		v = self.post("2026-11-10", ("9430", 300, 0), ("9110", 100, 0), ("5010", 0, 400))
		self.cancel(v, "2026-11-20")
		self.assertEqual(frappe.db.count("GL Entry", {"voucher_no": v, "is_cancelled": 0}), 6)  # both halves are in the ledger
		out = self.check(NOV)
		self.assertEqual(out["5010"], (0, 0, 1000, 0, 1000, 0))
		self.assertNotIn("9430", out)
		f = {"company": CO, "from_date": NOV[0], "to_date": NOV[1], "account": self.a["5010"]}
		self.assertEqual(len(reports.account_card_report(f)[1]), 3)
		shown = reports.account_card_report({**f, "show_cancelled": 1})[1]
		self.assertEqual((len(shown), sum(r.get("is_off", 0) for r in shown), shown[-1]["credit"]), (5, 2, 0.0))

	def test_cancelled_in_the_next_month(self):
		self.post("2026-11-02", ("5010", 1000, 0), ("8330", 0, 1000))
		v = self.post("2026-11-10", ("9430", 300, 0), ("5010", 0, 300))
		november = self.check(NOV)
		self.cancel(v, "2026-12-05")
		self.assertEqual(self.check(NOV), november)  # the past month does not change
		out = self.check(DEC)
		self.assertEqual(out["9430"], (300, 0, 0, 300, 0, 0))
		self.assertEqual(out["5010"], (700, 0, 300, 0, 1000, 0))
		self.assertEqual(self.cells(DEC), {("5010", "9430"): 300})
		both = self.check((NOV[0], DEC[1]))  # over both months the pair is inside the period
		self.assertEqual(both["5010"], (0, 0, 1000, 0, 1000, 0))
		self.assertEqual(self.check(("2026-12-06", "2026-12-31"))["5010"], (1000, 0, 0, 0, 1000, 0))

	def test_only_a_part_of_a_document_reversed(self):
		"""ERPNext reverses a part when an advance is unlinked; only those rows leave the turnover."""
		v = self.post("2026-11-10", ("9430", 300, 0), ("5010", 0, 300))
		self.post("2026-11-10", ("9110", 80, 0), ("2810", 0, 80), voucher=v)
		rows = frappe.get_all("GL Entry", {"voucher_no": v, "account": ["in", [self.a["9110"], self.a["2810"]]]}, ["*"])
		make_reverse_gl_entries(rows, partial_cancel=True, posting_date=getdate("2026-11-12"))
		out = self.check(NOV)
		self.assertEqual(out, {"9430": (0, 0, 300, 0, 300, 0), "5010": (0, 0, 0, 300, 0, 300)})

	def test_a_document_posted_again_after_its_reversal(self):
		v = self.post("2026-11-10", ("9430", 300, 0), ("5010", 0, 300))
		self.cancel(v, "2026-11-10")
		self.post("2026-11-10", ("9430", 250, 0), ("5010", 0, 250), voucher=v)
		self.assertEqual(self.check(NOV)["9430"], (0, 0, 250, 0, 250, 0))

	def test_a_remark_that_looks_like_a_reversal_hides_nothing(self):
		v = "C2-FAKE"
		self.post("2026-11-10", ("9430", 300, 0, {"remarks": f"On cancellation of {v}"}), ("5010", 0, 300, {"remarks": f"On cancellation of {v}"}), voucher=v)
		self.assertEqual(self.check(NOV)["9430"], (0, 0, 300, 0, 300, 0))

	def test_a_foreign_currency_account(self):
		self.post("2026-10-31", ("5210", 1_200_000, 0, {"account_currency": "USD", "rate": 12000}), ("8330", 0, 1_200_000))
		self.post("2026-11-25", ("5210", 604_000, 0, {"account_currency": "USD", "rate": 12080}), ("9010", 0, 604_000))
		self.post("2026-11-30", ("5210", 2_000, 0, {"account_currency": "USD", "debit_in_account_currency": 0}), ("9010", 0, 2_000))  # revaluation
		self.assertEqual(self.check(NOV)["5210"], (1_200_000, 0, 606_000, 0, 1_806_000, 0))
		self.assertEqual(self.osv(NOV, currency="USD"), {"5210": (100, 0, 50, 0, 150, 0)})
		card = reports.account_card_report({"company": CO, "from_date": NOV[0], "to_date": NOV[1], "account": self.a["5210"], "currency": "USD"})
		self.assertEqual((card[1][0]["balance"], card[1][-1]["balance"], card[1][-1]["currency"]), (100.0, 150.0, "USD"))
		self.assertEqual(card[1][1]["against"], "9010 Revenue")
		summary = reports.trial_balance_report({"company": CO, "from_date": NOV[0], "to_date": NOV[1], "currency": "USD"})[4]
		self.assertEqual(summary[0]["indicator"], "Grey")  # equality is not claimed for a part of the ledger

	def test_debt_and_advance_of_counterparties(self):
		alfa, beta = ({"party_type": "Customer", "party": p} for p in ("C2 Alfa", "C2 Beta"))
		self.post("2026-10-20", ("4010", 500, 0, alfa), ("9010", 0, 500))
		self.post("2026-10-21", ("5010", 200, 0), ("4010", 0, 200, beta))  # advance of the other customer
		self.post("2026-11-03", ("5010", 700, 0), ("4010", 0, 700, alfa))  # Alfa pays 200 more than it owed
		out = self.check(NOV)
		self.assertEqual(out["4010"], (500, 200, 0, 700, 0, 400))
		self.assertEqual(self.osv(NOV, separate_parties=0)["4010"], (300, 0, 0, 700, 0, 400))
		self.assertEqual(self.osv(("2026-10-01", "2026-10-31"))["4010"], (0, 0, 500, 200, 500, 200))
		self.assertEqual(self.osv(NOV, party_type="Customer", party="C2 Alfa"), {"4010": (500, 0, 0, 700, 0, 200)})
		card = reports.account_card_report({"company": CO, "from_date": NOV[0], "to_date": NOV[1], "account": self.a["5010"]})
		self.assertEqual((card[1][1]["party"], card[1][1]["against"]), ("C2 Alfa", "4010 Customers"))  # the cash row itself has no counterparty
		data = reports.trial_balance_report({"company": CO, "from_date": NOV[0], "to_date": NOV[1], "show_parties": 1})[1]
		self.assertEqual([(r["party"], r["closing_credit"]) for r in data if r.get("is_party")], [("C2 Alfa", 200.0), ("C2 Beta", 200.0)])
		self.assertEqual(data[-1]["closing_credit"], data[-1]["closing_debit"])  # counterparty rows are not added twice

	def test_account_range_subtotals_and_business_unit(self):
		self.post("2026-11-02", ("5010", 1000, 0), ("8330", 0, 1000))
		self.post("2026-11-03", ("9430", 100, 0, {"cost_center": self.unit}), ("5010", 0, 100, {"cost_center": self.unit}))
		self.assertEqual(set(self.osv(NOV, from_account=self.a["5010"], to_account=self.a["8330"])), {"5010", "8330"})
		self.assertEqual(self.osv(NOV, cost_center=self.unit)["5010"], (0, 0, 0, 100, 0, 100))
		self.assertRaises(frappe.ValidationError, self.osv, NOV, from_account=self.a["8330"], to_account=self.a["5010"])
		data = reports.trial_balance_report({"company": CO, "from_date": NOV[0], "to_date": NOV[1]})[1]
		leaves = [r for r in data if not r.get("is_group") and not r.get("is_total")]
		roots = [r for r in data if r.get("is_group") and r["indent"] == 0]
		for c in reports.COLUMNS:
			self.assertAlmostEqual(sum(r[c] for r in leaves), data[-1][c], 2)
			self.assertAlmostEqual(sum(r[c] for r in roots), data[-1][c], 2)

	def test_other_companies_and_accounts_are_refused(self):
		self.post("2026-11-02", (f"Cash - {AB2}", 77, 0), (f"Capital Stock - {AB2}", 0, 77), company=CO2)
		self.assertEqual(self.check(NOV), {})
		f = {"company": CO, "from_date": NOV[0], "to_date": NOV[1]}
		for call, extra in ((reports.account_card_report, {"account": f"Cash - {AB2}"}), (reports.trial_balance_report, {"from_account": f"Cash - {AB2}"}),
		                    (reports.correspondence_sheet_report, {"account": f"Cash - {AB2}"}), (reports.correspondence_entries_report, {"debit_account": f"Cash - {AB2}"})):
			self.assertRaises(frappe.ValidationError, call, {**f, **extra})
		self.assertRaises(frappe.PermissionError, reports.trial_balance_report, {**f, "cost_center": f"Main - {AB2}"})
		self.assertRaises(frappe.PermissionError, reports.trial_balance_report, {**f, "company": "No Such Co"})
		self.assertRaises(frappe.ValidationError, reports.trial_balance_report, {**f, "from_date": "2026-12-31"})

	def test_the_oracle_of_the_proof_of_concept(self):
		"""The scenario of the PoC, computed there by hand and independently of any ERP (poc/common/dataset.py)."""
		oracle = json.loads((pathlib.Path(__file__).parent / "c2_oracle.json").read_text())
		used = {c for _d, c, *_r in oracle["ledger"]}
		frappe.set_user("Administrator")  # the extra accounts only; the entries are the Chief Accountant's
		for code in sorted(used - set(self.a)):
			self.a = {**self.a, code: make("Account", company=CO, account_name=f"Oracle {code}", account_number=code, parent_account=self.parent("Current Assets")).name}
		frappe.set_user(CHIEF)
		documents = defaultdict(list)
		for day, code, dr, cr, ref in oracle["ledger"]:
			extra = {"party_type": "Customer", "party": "C2 Alfa"} if code == "4010" else {"party_type": "Supplier", "party": "C2 Alfa"} if code == "6010" else {}
			if code == "5210":
				extra = {"account_currency": "USD", "rate": 12000}
			documents[(day, ref)].append((code, float(dr), float(cr), extra))
		for (day, ref), lines in documents.items():
			self.post(day, *lines, voucher=ref)
		v = self.post("2026-11-29", ("9430", 999, 0), ("5010", 0, 999))  # S11: posted by mistake and reversed, not in the oracle
		self.cancel(v, "2026-11-30")
		got = self.check(NOV)
		want = {k: v for k, v in oracle["tb"].items() if any(D(x) for x in v.values())}
		self.assertEqual(set(got), set(want))
		for code, w in want.items():
			od, oc, dr, cr, cd, cc = got[code]
			self.assertEqual((od - oc, dr, cr, cd - cc), tuple(D(w[k]) for k in ("opening", "dr", "cr", "closing")), code)

	def test_random_ledgers_always_agree(self):
		rng = random.Random(20261221)
		codes = ["5010", "9430", "9110", "2810", "6410", "8330", "9010"]
		for _i in range(40):
			n, m = rng.randint(1, 3), rng.randint(1, 3)
			amounts = [rng.randint(1, 10**9) for _j in range(n)]
			total, credit = sum(amounts), []
			for j in range(m - 1):
				credit.append(rng.randint(1, max(1, (total - sum(credit)) // (m - j) - 1)) if total - sum(credit) > m else 1)
			credit.append(total - sum(credit))
			if min(credit) <= 0:
				continue
			chosen = rng.sample(codes, n + m)
			day = add_days("2026-10-15", rng.randint(0, 75))
			v = self.post(day, *[(c, a / 100, 0) for c, a in zip(chosen, amounts, strict=False)], *[(c, 0, a / 100) for c, a in zip(chosen[n:], credit, strict=True)])
			if rng.random() < 0.4:
				self.cancel(v, add_days(day, rng.randint(0, 40)))
		for period in (NOV, DEC, (NOV[0], DEC[1]), ("2026-11-10", "2026-12-10")):
			self.check(period)

	def test_a_large_ledger(self):
		"""100,000 rows in one month: every report stays usable."""
		fields = ["name", "creation", "modified", "owner", "modified_by", "docstatus", "company", "posting_date", "voucher_type", "voucher_no", "account", "debit",
		          "credit", "debit_in_account_currency", "credit_in_account_currency", "account_currency", "is_cancelled", "is_opening", "against", "remarks", "cost_center"]
		now, rows = frappe.utils.now(), []
		pairs_ = [("9430", "5010"), ("9110", "2810"), ("5010", "9010"), ("2810", "8330")]
		for i in range(50_000):
			d, c = (self.a[x] for x in pairs_[i % 4])
			amount, day = (i % 997 + 1) * 1000.25, f"2026-11-{i % 30 + 1:02d}"
			for side, acc, other in ((0, d, c), (1, c, d)):
				dr, cr = (0, amount) if side else (amount, 0)
				rows.append((f"c2big{i:06d}{side}", now, now, "Administrator", "Administrator", 1, CO, day, "Journal Entry", f"C2BIG-{i:06d}", acc, dr, cr, dr, cr,
				             "UZS", 0, "No", other, "big", self.cc))
		frappe.db.bulk_insert("GL Entry", fields, rows)
		f, spent = {"company": CO, "from_date": NOV[0], "to_date": NOV[1]}, {}
		for name, call, extra in (("trial balance", reports.trial_balance_report, {}), ("account card", reports.account_card_report, {"account": self.a["9430"]}),
		                          ("correspondence sheet", reports.correspondence_sheet_report, {})):
			at = time.monotonic()
			data = call({**f, **extra})[1]
			spent[name] = round(time.monotonic() - at, 2)
			self.assertTrue(data)
		print(f"C2, 100,000 ledger rows in the month, seconds: {spent}")
		self.assertLess(spent["trial balance"], 5)
		self.assertLess(max(spent.values()), 30)
		cells = self.cells(NOV)
		self.assertEqual(sum(cells.values(), D(0)), sum((v[2] for v in self.osv(NOV).values()), D(0)))
