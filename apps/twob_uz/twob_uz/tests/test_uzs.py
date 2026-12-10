"""V5 — UZS currency data, formatting and amount in words (runs in-bench: bench run-tests --app twob_uz)."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import fmt_money

from twob_uz.utils.uzs import UZS, money_in_words_uzs, number_to_words_uz


class TestUzbekWords(IntegrationTestCase):
	def test_cardinals(self):
		cases = {
			0: "nol", 7: "yetti", 10: "o'n", 11: "o'n bir", 40: "qirq", 99: "to'qson to'qqiz",
			100: "bir yuz", 105: "bir yuz besh", 1000: "bir ming", 2024: "ikki ming yigirma to'rt",
			1_000_000: "bir million", 1_234_567: "bir million ikki yuz o'ttiz to'rt ming besh yuz oltmish yetti",
			84_000_000: "sakson to'rt million", 1_500_000_000: "bir milliard besh yuz million",
		}
		for n, words in cases.items():
			self.assertEqual(number_to_words_uz(n), words, n)

	def test_money_in_words_three_languages(self):
		self.assertEqual(money_in_words_uzs(1234567.5, "uz"),
		                 "Bir million ikki yuz o'ttiz to'rt ming besh yuz oltmish yetti so'm 50 tiyin")
		self.assertEqual(money_in_words_uzs(1234567.5, "ru"),
		                 "Один миллион двести тридцать четыре тысячи пятьсот шестьдесят семь сум 50 тийин")
		self.assertEqual(money_in_words_uzs(134_400_000, "en"),
		                 "One hundred and thirty four million, four hundred thousand so'm 00 tiyin")


class TestUZSCurrency(IntegrationTestCase):
	def test_currency_record(self):
		c = frappe.get_doc("Currency", "UZS")
		for k, v in UZS.items():
			self.assertEqual(c.get(k), v, k)
		self.assertNotEqual(c.symbol, "лв")

	def test_fmt_money(self):
		self.assertEqual(fmt_money(1234567.5, currency="UZS"), "1 234 567,50 so'm")
