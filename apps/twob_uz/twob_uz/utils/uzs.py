"""UZS currency data and amount-in-words for uz-Latn / ru / en (validation V5).

ERPNext ships UZS with the symbol "лв" and a 1,234,567.50 format, and num2words has no Uzbek,
so Uzbek amount-in-words fall back to English. Frappe's money_in_words also title-cases words,
which breaks Uzbek apostrophes ("O'Ttiz"). 2B therefore:
  * corrects the UZS Currency record (install + patch),
  * sets the "in words" fields of financial documents with its own converter (validate hook),
  * leaves the framework untouched.
"""

import frappe
from frappe.utils import cint, flt

UZS = {
	"symbol": "so'm",
	"symbol_on_right": 1,
	"fraction": "Tiyin",
	"fraction_units": 100,
	"smallest_currency_fraction_value": 0.01,
	"number_format": "# ###,##",
}

_ONES = ["", "bir", "ikki", "uch", "to'rt", "besh", "olti", "yetti", "sakkiz", "to'qqiz"]
_TENS = ["", "o'n", "yigirma", "o'ttiz", "qirq", "ellik", "oltmish", "yetmish", "sakson", "to'qson"]
_SCALES = [(10**12, "trillion"), (10**9, "milliard"), (10**6, "million"), (10**3, "ming")]

CURRENCY_WORDS = {
	"uz": ("so'm", "tiyin"),
	"ru": ("сум", "тийин"),
	"en": ("so'm", "tiyin"),
}


def _below_thousand_uz(n: int) -> list[str]:
	words = []
	h, rest = divmod(n, 100)
	if h:
		words += [_ONES[h], "yuz"]
	t, o = divmod(rest, 10)
	if t:
		words.append(_TENS[t])
	if o:
		words.append(_ONES[o])
	return words


def number_to_words_uz(n: int) -> str:
	"""Cardinal number in Uzbek (Latin), e.g. 1234567 -> 'bir million ikki yuz o'ttiz to'rt ming ...'."""
	n = int(n)
	if n == 0:
		return "nol"
	if n < 0:
		return "minus " + number_to_words_uz(-n)
	words = []
	for value, name in _SCALES:
		if n >= value:
			q, n = divmod(n, value)
			words += [*(_below_thousand_uz(q) if q < 1000 else [number_to_words_uz(q)]), name]
	words += _below_thousand_uz(n)
	return " ".join(w for w in words if w)


def number_to_words(n: int, lang: str) -> str:
	lang = (lang or "en").split("-")[0]
	if lang == "uz":
		return number_to_words_uz(n)
	from num2words import num2words

	try:
		return num2words(int(n), lang="ru" if lang == "ru" else "en").replace("-", " ")
	except NotImplementedError:
		return num2words(int(n), lang="en").replace("-", " ")


def money_in_words_uzs(amount, lang: str | None = None) -> str:
	"""'Bir million ... so'm 50 tiyin' (uz) / 'Один миллион ... сум 50 тийин' (ru) / 'One million ... so'm 50 tiyin' (en)."""
	lang = ((lang or getattr(frappe.local, "lang", None) or "en").split("-")[0])
	lang = lang if lang in CURRENCY_WORDS else "en"
	amount = round(flt(amount), 2)
	if amount < 0:
		return ""
	main = int(amount)
	tiyin = int(round((amount - main) * 100))
	words = number_to_words(main, lang)
	cur, frac = CURRENCY_WORDS[lang]
	text = f"{words} {cur} {tiyin:02d} {frac}"
	return text[:1].upper() + text[1:]


# ---------------------------------------------------------------- hooks

IN_WORDS_FIELDS = (("in_words", "grand_total", "rounded_total", "currency"),
                   ("base_in_words", "base_grand_total", "base_rounded_total", "company_currency"))


def set_in_words(doc, method=None):
	"""Validate hook: rewrite ERPNext's 'in words' fields when the amount is in UZS."""
	meta = doc.meta
	for field, total, rounded, cur_field in IN_WORDS_FIELDS:
		if not meta.has_field(field):
			continue
		currency = doc.get(cur_field) or (frappe.get_cached_value("Company", doc.get("company"), "default_currency")
		                                  if cur_field == "company_currency" and doc.get("company") else None)
		if currency != "UZS":
			continue
		disable_rounded = cint(doc.get("disable_rounded_total"))
		value = doc.get(rounded) if (meta.has_field(rounded) and not disable_rounded and doc.get(rounded)) else doc.get(total)
		if value is None:
			continue
		doc.set(field, money_in_words_uzs(abs(flt(value))))


UZ_NUMBER_FORMAT = "# ###,##"  # Uzbek standard: space thousands, comma decimals


def apply_uzs_currency():
	if frappe.db.exists("Currency", "UZS"):
		frappe.db.set_value("Currency", "UZS", UZS)
		frappe.clear_cache(doctype="Currency")


def apply_uz_number_format():
	"""Frappe's server-side fmt_money uses the site-wide format, not the currency's. A site is one
	tenant, so Uzbek tenants get the Uzbek format site-wide."""
	country = frappe.db.get_single_value("System Settings", "country")
	if country == "Uzbekistan":
		frappe.db.set_single_value("System Settings", "number_format", UZ_NUMBER_FORMAT)
		frappe.db.set_default("number_format", UZ_NUMBER_FORMAT)
		frappe.clear_cache()


def after_install():
	apply_uzs_currency()
	apply_uz_number_format()


def after_setup_wizard(args=None):
	apply_uzs_currency()
	apply_uz_number_format()
