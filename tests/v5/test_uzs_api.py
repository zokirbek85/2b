"""V5 end-to-end: amount in words stored on a real document, per user language (uz / ru / en)."""
import pytest
from conftest import PWD, Frappe
from policy_lib import create_from_console

EXPECTED = {
	"uz": "Bir million ikki yuz o'ttiz to'rt ming besh yuz oltmish yetti so'm 50 tiyin",
	"ru": "Один миллион двести тридцать четыре тысячи пятьсот шестьдесят семь сум 50 тийин",
	"en": "One million, two hundred and thirty four thousand, five hundred and sixty seven so'm 50 tiyin",
}


@pytest.mark.parametrize("lang", ["uz", "ru", "en"])
def test_in_words_per_language(admin, company, users, lang):
	email = f"words-{lang}@c3.test"
	if not admin.exists("User", [["name", "=", email]]):
		create_from_console(email, f"Words {lang}", ["Accounts User"])  # see G41
		admin.update("User", email, {"language": lang})
	s = Frappe(user=email, pwd=PWD)
	pi = s.insert({"doctype": "Purchase Invoice", "company": company, "supplier": "C3 Supplier",
	               "posting_date": "2026-12-10", "set_posting_time": 1, "disable_rounded_total": 1,
	               "items": [{"item_code": "C3-SERVICE", "qty": 1, "rate": 1234567.5}]})
	assert pi["grand_total"] == 1234567.5
	assert pi["in_words"] == EXPECTED[lang]
	assert pi["base_in_words"] == EXPECTED[lang]


def test_currency_symbol_not_lev(admin):
	c = admin.get("Currency", "UZS")
	assert c["symbol"] == "so'm" and c["symbol_on_right"] == 1 and c["number_format"] == "# ###,##"
