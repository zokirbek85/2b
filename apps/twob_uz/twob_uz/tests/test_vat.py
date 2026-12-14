"""A3 — VAT: rate by date, company setup, templates, calculation and invoice checks (bench run-tests --app twob_uz).

Posting, returns, cancellation through approval, roles and bypass attempts: tests/policy/test_vat.py.
"""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt

from erpnext.controllers.accounts_controller import get_taxes_and_charges
from twob_core.dual_control import _activate
from twob_uz.frameworks import RULE_VERSION
from twob_uz.frameworks.registry import VERIFIED
from twob_uz.frameworks.resolver import RuleVersionNotFound
from twob_uz.vat import SETUP, guard, rules, setup
from twob_uz.vat.setup import ITEM, LABEL, PURCHASE, SALES

CO, AB = "A3 Bench Co", "A3B"


def make(doctype, **values):
	return frappe.get_doc({"doctype": doctype, **values}).insert()


def act(doc):
	doc = frappe.get_doc(doc.doctype, doc.name)
	_activate(doc, "Administrator", "test")  # the second-person rule is tested over HTTP
	return doc


class VatCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		frappe.flags.in_setup_wizard = True  # the only way to create a whole chart without the Chief Accountant
		try:
			make("Company", company_name=CO, abbr=AB, default_currency="UZS", country="Uzbekistan", chart_of_accounts="Standard")
		finally:
			frappe.flags.in_setup_wizard = False
		for i in ("A3-STD", "A3-ZERO", "A3-FREE"):
			make("Item", item_code=i, item_group="Services", stock_uom="Nos", is_stock_item=0)
		if not frappe.db.exists("Fiscal Year", {"year_start_date": ["<=", "2027-01-01"], "year_end_date": [">=", "2027-01-01"]}):
			make("Fiscal Year", year="A3 2027", year_start_date="2027-01-01", year_end_date="2027-12-31")
		cls.usd = make("Account", company=CO, account_name="Debtors USD", parent_account=f"Accounts Receivable - {AB}", account_type="Receivable",
		               account_currency="USD").name
		make("Customer", customer_name="A3 Customer", customer_type="Company")
		make("Supplier", supplier_name="A3 Supplier", supplier_group=frappe.db.get_value("Supplier Group", {"is_group": 0}))

	def setUp(self):
		frappe.db.savepoint("a3_test")
		# versions activated on this site must not influence the test; rolled back afterwards
		frappe.db.sql(f"update `tab{RULE_VERSION}` set active_config=null where subjects=%s", rules.SUBJECT)
		self.accounts = setup.create_accounts(CO)
		self.out, self.inp = self.accounts["output_account"], self.accounts["input_account"]

	def tearDown(self):
		frappe.db.rollback(save_point="a3_test")
		frappe.clear_cache()

	def rate(self, value=12, start="2023-01-01", end=None, **kw):
		doc = make(RULE_VERSION, **{"title": f"VAT {value}", "framework": "NAS", "standard_code": f"VAT {value}", "subjects": rules.SUBJECT,
		           "valid_from": start, "valid_to": end, "legal_act": "test act", "source_url": "https://lex.uz/test",
		           "source_status": VERIFIED, "rules": json.dumps({"standard_rate": value}), **kw})
		return act(doc)

	def vat(self, **kw):
		return act(make(SETUP, company=CO, **{**self.accounts, **kw}))

	def ready(self):
		self.rate()
		return self.vat()

	def tpl(self, title):
		return f"{LABEL} {title} - {AB}"

	def invoice(self, *items, template="12%", doctype="Sales Invoice", day="2026-12-10", taxes=None, insert=True, **kw):
		"""items: (item, amount, item tax template title or None)"""
		sales = doctype == "Sales Invoice"
		doc = frappe.new_doc(doctype)
		doc.update({"company": CO, "posting_date": day, "set_posting_time": 1, **({"customer": "A3 Customer", "due_date": day} if sales else
		            {"supplier": "A3 Supplier", "bill_no": frappe.generate_hash(length=8)}), **kw})
		for code, amount, t in items:
			doc.append("items", {"item_code": code, "qty": 1, "rate": amount, "item_tax_template": self.tpl(t) if t else None})
		if template:
			doc.taxes_and_charges = self.tpl(template)
			for t in get_taxes_and_charges(doc.meta.get_field("taxes_and_charges").options, doc.taxes_and_charges):  # as the Desk does
				doc.append("taxes", t)
		for t in taxes or []:
			doc.append("taxes", t)
		return doc.insert() if insert else doc

	def row(self, **kw):
		return {"charge_type": "On Net Total", "account_head": self.out, "rate": 12, "description": "VAT", **kw}

	def refused(self, fn, *a, text=None, **kw):
		with self.assertRaises((frappe.ValidationError, frappe.PermissionError)) as e:
			fn(*a, **kw)
		if text:
			self.assertIn(text, str(e.exception))


class TestVatRate(VatCase):
	def test_rate_follows_the_date_inclusive_on_both_ends(self):
		self.rate(15, "2019-10-01", "2022-12-31")
		self.rate(12, "2023-01-01")
		for day, want in (("2019-10-01", 15), ("2022-12-31", 15), ("2023-01-01", 12), ("2030-01-01", 12)):
			self.assertEqual(rules.standard_rate(day), want, day)
		self.assertRaises(RuleVersionNotFound, rules.standard_rate, "2019-09-30")

	def test_a_draft_rate_is_not_in_force(self):
		make(RULE_VERSION, title="x", framework="NAS", standard_code="VAT draft", subjects=rules.SUBJECT, valid_from="2023-01-01",
		     legal_act="x", source_url="https://lex.uz/test", rules='{"standard_rate": 12}')
		self.assertRaises(RuleVersionNotFound, rules.standard_rate, "2026-01-01")

	def test_parameters_are_checked(self):
		for bad in ("{}", '{"standard_rate": 0}', '{"standard_rate": 100}', '{"standard_rate": "12"}', '{"standard_rate": true}',
		            '{"standard_rate": 12.345}', '{"standard_rate": 12, "other": 1}'):
			self.refused(self.rate, rules=bad, text="VAT rule parameters")
		self.refused(self.rate, framework="NFRS", text="separate rule version")
		self.refused(self.rate, subjects="vat-rates\nfinancial-statements", text="separate rule version")

	def test_the_seeded_rate_waits_for_a_person(self):
		row = frappe.db.get_value(RULE_VERSION, {"standard_code": "Tax Code Art. 258", "framework": "NAS"},
		                          ["rules", "valid_from", "activated_by"], as_dict=True)
		self.assertEqual((json.loads(row.rules), str(row.valid_from)), ({"standard_rate": 12}, "2023-01-01"))
		self.assertNotEqual(row.activated_by, "Administrator")


class TestVatSetup(VatCase):
	def test_outdated_20_percent_templates_are_disabled_for_a_new_company(self):
		for dt in (SALES, PURCHASE, ITEM):
			self.assertEqual(frappe.db.get_value(dt, {"company": CO, "title": setup.OUTDATED_TITLE}, "disabled"), 1, dt)

	def test_activation_creates_the_templates_and_repeating_changes_nothing(self):
		self.ready()
		names = {dt: sorted(frappe.get_all(dt, {"company": CO, "disabled": 0}, pluck="title")) for dt in (SALES, PURCHASE, ITEM)}
		header = sorted([f"{LABEL} 12%", f"{LABEL} 12%, narx ichida (в цене)", f"{LABEL} 0%"])
		self.assertEqual(names, {SALES: header, PURCHASE: header, ITEM: sorted([f"{LABEL} 12%", f"{LABEL} 0%", f"{LABEL} ozod (освобождено)"])})
		self.assertFalse(frappe.db.get_single_value("Accounts Settings", "add_taxes_from_item_tax_template"))
		stamp = lambda: {dt: frappe.get_all(dt, {"company": CO}, ["name", "modified"], order_by="name") for dt in (SALES, PURCHASE, ITEM)}  # noqa: E731
		before = stamp()
		setup.install(CO)
		self.assertEqual(stamp(), before)

	def test_nothing_is_created_without_a_rate_or_when_a_step_fails(self):
		count = lambda: sum(frappe.db.count(dt, {"company": CO}) for dt in (SALES, PURCHASE, ITEM))  # noqa: E731
		before, doc = count(), make(SETUP, company=CO, **self.accounts)
		frappe.db.savepoint("try")
		self.refused(act, doc, text="No VAT rate is in force")
		frappe.db.rollback(save_point="try")
		self.rate()
		real, calls = setup._insert, []

		def failing(spec, company):
			calls.append(1)
			if len(calls) == 4:
				frappe.throw("boom")
			return real(spec, company)

		frappe.db.savepoint("try")
		with patch.object(setup, "_insert", failing):
			self.refused(act, doc, text="boom")
		frappe.db.rollback(save_point="try")  # what the web request does
		self.assertEqual(count(), before)
		self.assertIsNone(setup.active_setup(CO))

	def test_a_changed_template_stops_the_installation(self):
		self.ready()
		t = frappe.get_doc(SALES, self.tpl("12%"))
		t.taxes[0].rate = 5
		t.save()
		self.refused(setup.install, CO, text="differs from the VAT rules")

	def test_a_new_rate_adds_templates_and_keeps_the_old_ones(self):
		v = self.ready_version = self.rate()
		self.vat()
		v.valid_to = "2026-12-31"
		v = v.save()
		act(v)
		self.rate(10, "2027-01-01")
		for title in ("12%", "10%"):
			for dt in (SALES, PURCHASE, ITEM):
				self.assertEqual(frappe.db.get_value(dt, self.tpl(title), "disabled"), 0, (dt, title))
		self.refused(self.invoice, ("A3-STD", 100, None), template="12%", day="2027-01-01", text="not in force")
		self.refused(self.invoice, ("A3-STD", 100, None), template="10%", day="2026-12-31", text="not in force")
		self.assertEqual(self.invoice(("A3-STD", 100, None), template="12%", day="2026-12-31").total_taxes_and_charges, 12)
		self.assertEqual(self.invoice(("A3-STD", 100, None), template="10%", day="2027-01-01").total_taxes_and_charges, 10)

	def test_disabling_and_enabling_the_setup(self):
		doc = self.ready()
		for enabled in (0, 1):
			doc = frappe.get_doc(SETUP, doc.name)
			doc.enabled = enabled
			doc.save()
			act(doc)
			for dt in (SALES, PURCHASE, ITEM):
				self.assertEqual(frappe.db.get_value(dt, self.tpl("12%"), "disabled"), 1 - enabled, dt)
			self.assertEqual(bool(setup.active_setup(CO)), bool(enabled))
			self.assertEqual(frappe.db.get_value(SALES, {"company": CO, "title": setup.OUTDATED_TITLE}, "disabled"), 1)

	def test_accounts_are_checked_and_locked(self):
		self.rate()
		old = setup.outdated_account(CO)
		self.refused(self.vat, output_account=self.inp, text="under Liability")
		self.refused(self.vat, input_account=self.out, text="under Asset")
		self.refused(self.vat, output_account=old, text="its own tax rate")
		self.refused(self.vat, output_account=f"Duties and Taxes - {AB}", text="non-group")
		other = frappe.db.get_value("Account", {"company": ["!=", CO], "account_type": "Tax", "is_group": 0})
		if other:
			self.refused(self.vat, output_account=other, text="does not belong")
		doc = self.vat()
		new = make("Account", company=CO, account_name="VAT other", parent_account=f"Duties and Taxes - {AB}", account_type="Tax")
		doc.output_account = new.name
		self.refused(doc.save, text="can no longer change")
		self.refused(frappe.delete_doc, SETUP, doc.name, text="has been in force")

	def test_renaming_an_account_keeps_the_checks(self):
		doc = self.ready()
		new = frappe.rename_doc("Account", self.out, f"6410 VAT payable - {AB}", force=True)
		cfg = setup.active_setup(CO)
		self.assertEqual(cfg["output_account"], new)
		self.refused(self.invoice, ("A3-STD", 100, None), template=None, taxes=[self.row(account_head=new, rate=20)], text="not in force")
		doc = frappe.get_doc(SETUP, doc.name).save()
		self.assertEqual(doc.activation_status, "Active")


class TestVatCalculation(VatCase):
	def setUp(self):
		super().setUp()
		self.ready()

	def totals(self, doc):
		return flt(doc.net_total, 2), flt(doc.total_taxes_and_charges, 2), flt(doc.grand_total, 2)

	def test_exclusive_and_inclusive_prices(self):
		self.assertEqual(self.totals(self.invoice(("A3-STD", 1_000_000, None))), (1_000_000, 120_000, 1_120_000))
		inclusive = "12%, narx ichida (в цене)"
		self.assertEqual(self.totals(self.invoice(("A3-STD", 1_120_000, None), template=inclusive)), (1_000_000, 120_000, 1_120_000))
		self.assertEqual(self.totals(self.invoice(("A3-STD", 100, None), template=inclusive)), (89.29, 10.71, 100))
		for dt in ("Purchase Invoice",):
			self.assertEqual(self.totals(self.invoice(("A3-STD", 1_000_000, None), doctype=dt)), (1_000_000, 120_000, 1_120_000))
			self.assertEqual(self.totals(self.invoice(("A3-STD", 1_120_000, None), doctype=dt, template=inclusive)), (1_000_000, 120_000, 1_120_000))

	def test_mixed_standard_zero_and_exempt_items(self):
		lines = (("A3-STD", 1000, "12%"), ("A3-ZERO", 500, "0%"), ("A3-FREE", 300, "ozod (освобождено)"))
		for dt in ("Sales Invoice", "Purchase Invoice"):
			doc = self.invoice(*lines, doctype=dt)
			self.assertEqual(self.totals(doc), (1800, 120, 1920))
			self.assertEqual(len(doc.taxes), 1)  # the other side's VAT account is not pulled in by the item templates
		doc = self.invoice(("A3-STD", 1120, "12%"), ("A3-FREE", 300, "ozod (освобождено)"), template="12%, narx ichida (в цене)")
		self.assertEqual(self.totals(doc), (1300, 120, 1420))
		self.assertEqual(self.totals(self.invoice(("A3-STD", 1000, None), template="0%")), (1000, 0, 1000))

	def test_discount_reduces_the_base(self):
		self.assertEqual(self.totals(self.invoice(("A3-STD", 1000, None), apply_discount_on="Net Total", discount_amount=100)), (900, 108, 1008))
		self.assertEqual(self.totals(self.invoice(("A3-STD", 1000, None), apply_discount_on="Grand Total", discount_amount=112)), (900, 108, 1008))

	def test_foreign_currency(self):
		doc = self.invoice(("A3-STD", 100.55, None), currency="USD", conversion_rate=12_345.67, debit_to=self.usd)
		self.assertEqual(flt(doc.total_taxes_and_charges, 2), 12.07)
		self.assertEqual(flt(doc.base_total_taxes_and_charges, 2), flt(12.07 * 12_345.67, 2))

	def test_rounding_per_document_and_per_row(self):
		"""Documents the present behaviour; which one is right for 2B is a PO decision (see the A3 document)."""
		lines = (("A3-STD", 10.04, None),) * 3
		for per_row, want in ((0, 3.61), (1, 3.60)):
			with self.change_settings("Accounts Settings", {"round_row_wise_tax": per_row}):
				self.assertEqual(flt(self.invoice(*lines).total_taxes_and_charges, 2), want)

	def test_large_and_smallest_amounts(self):
		self.assertEqual(self.totals(self.invoice(("A3-STD", 876_543_210_987.65, None)))[1], 105_185_185_318.52)
		self.assertEqual(self.totals(self.invoice(("A3-STD", 0.01, None)))[1], 0)


class TestVatGuard(VatCase):
	def setUp(self):
		super().setUp()
		self.ready()

	def test_wrong_rates_and_accounts_are_refused(self):
		item = ("A3-STD", 1000, None)
		for rate in (20, 15, 12.5, 1):
			self.refused(self.invoice, item, template=None, taxes=[self.row(rate=rate)], text="not in force")
		self.refused(self.invoice, item, template=None, taxes=[self.row(account_head=self.inp)], text="other side")
		self.refused(self.invoice, item, template=None, doctype="Purchase Invoice", taxes=[self.row()], text="other side")
		self.refused(self.invoice, item, template=None, taxes=[self.row(account_head=setup.outdated_account(CO), rate=20)], text="outdated")
		self.refused(self.invoice, item, template=None, taxes=[self.row(), self.row()], text="more than one")

	def test_amounts_cannot_be_entered_by_hand(self):
		item = ("A3-STD", 1000, None)
		self.refused(self.invoice, item, template=None, taxes=[self.row(charge_type="Actual", tax_amount=1)], text="fixed VAT amount")
		self.refused(self.invoice, item, template=None, taxes=[self.row(dont_recompute_tax=1, tax_amount=1)], text="by hand")
		doc = self.invoice(item, template=None, taxes=[self.row(tax_amount=1, base_tax_amount=1, total=1)])
		self.assertEqual(doc.total_taxes_and_charges, 120)
		stock = make("Item", item_code="A3-STOCK", item_group="Products", stock_uom="Nos", is_stock_item=1).name
		for kw in ({"category": "Valuation and Total"}, {"category": "Valuation"}, {"add_deduct_tax": "Deduct"}):
			row = self.row(account_head=self.inp, **{"category": "Total", "add_deduct_tax": "Add", **kw})
			self.refused(self.invoice, (stock, 1000, None), template=None, doctype="Purchase Invoice", taxes=[row], text="Input VAT",
			             set_warehouse=f"Stores - {AB}")

	def test_a_forged_item_rate_is_rebuilt(self):
		doc = self.invoice(("A3-STD", 1000, None), insert=False)
		doc.items[0].item_tax_rate = json.dumps({self.out: 0})
		self.assertEqual(doc.insert().total_taxes_and_charges, 120)

	def test_a_taxable_item_without_a_vat_row_is_refused(self):
		self.refused(self.invoice, ("A3-STD", 1000, "12%"), template=None, text="no VAT row")
		doc = self.invoice(("A3-STD", 1000, None), insert=False)
		doc.taxes = []
		self.refused(doc.insert, text="is selected, but")
		self.assertEqual(self.invoice(("A3-FREE", 1000, "ozod (освобождено)"), template=None).total_taxes_and_charges, 0)

	def test_purchase_uses_the_suppliers_invoice_date(self):
		frappe.db.sql(f"update `tab{RULE_VERSION}` set active_config=null where subjects=%s", rules.SUBJECT)
		self.rate(15, "2019-10-01", "2025-12-31")
		self.rate(12, "2026-01-01")
		kw = {"doctype": "Purchase Invoice", "day": "2026-01-10"}
		self.assertEqual(self.invoice(("A3-STD", 100, None), template="15%", bill_date="2025-12-31", **kw).total_taxes_and_charges, 15)
		self.refused(self.invoice, ("A3-STD", 100, None), template="12%", bill_date="2025-12-31", **kw, text="not in force")
		self.refused(self.invoice, ("A3-STD", 100, None), template="15%", **kw, text="not in force")

	def test_a_correction_after_a_rate_change_uses_the_original_rate(self):
		from erpnext.accounts.doctype.purchase_invoice.purchase_invoice import make_debit_note
		from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return

		frappe.db.sql(f"update `tab{RULE_VERSION}` set active_config=null where subjects=%s", rules.SUBJECT)
		self.rate(15, "2019-10-01", "2026-12-10")
		self.rate(12, "2026-12-11")
		for dt, make_return, account in (("Sales Invoice", make_sales_return, self.out), ("Purchase Invoice", make_debit_note, self.inp)):
			first = self.invoice(("A3-STD", 100, None), template="15%", doctype=dt)
			# posting needs a real user and is tested over HTTP; here only the date logic matters
			frappe.db.set_value(dt, first.name, "docstatus", 1)
			frappe.db.set_value(first.items[0].doctype, first.items[0].name, "docstatus", 1)

			def note(rate=15, make_return=make_return, name=first.name):
				doc = make_return(name)
				doc.update({"posting_date": "2026-12-14", "set_posting_time": 1})
				doc.taxes[0].rate = rate
				return doc

			doc = note().insert()
			self.assertEqual((doc.taxes[0].account_head, doc.total_taxes_and_charges), (account, -15))
			self.refused(note(12).insert, text="VAT differs from the corrected invoice")

	def test_no_rate_for_the_date_is_an_error_not_a_guess(self):
		doc = self.invoice(("A3-STD", 1000, None), insert=False)
		frappe.db.sql(f"update `tab{RULE_VERSION}` set active_config=null where subjects=%s", rules.SUBJECT)
		self.assertRaises(RuleVersionNotFound, doc.insert)

	def test_a_company_without_setup_is_not_checked(self):
		doc = frappe.get_doc(SETUP, CO)
		doc.enabled = 0
		doc.save()
		act(doc)
		with patch.object(guard, "standard_rate", side_effect=AssertionError("must not be called")):
			self.assertEqual(self.invoice(("A3-STD", 1000, None), template=None, taxes=[self.row(rate=7)]).total_taxes_and_charges, 70)
