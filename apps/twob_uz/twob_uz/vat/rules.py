"""The VAT rate by date. No rate is written in code: it comes from an activated rule version (A1).

VAT is tax law and is the same under every accounting framework, so it is kept in one place: rule
versions of framework NAS with the subject `vat-rates`. A company needs no framework assignment (D4).
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, flt

from twob_uz.frameworks import RULE_VERSION
from twob_uz.frameworks.registry import active_rows, subject_list
from twob_uz.frameworks.resolver import rule_version

FRAMEWORK = "NAS"
SUBJECT = "vat-rates"


def is_vat_version(doc) -> bool:
	return SUBJECT in subject_list(doc.subjects)


def validate_rule_version(doc, method=None):
	"""Rule version: parameters of a VAT version are complete and unambiguous."""
	if not is_vat_version(doc):
		return
	if doc.framework != FRAMEWORK or subject_list(doc.subjects) != [SUBJECT]:
		frappe.throw(_("VAT rates are kept in a separate rule version of framework {0} with the single subject {1}.").format(FRAMEWORK, SUBJECT))
	rules = json.loads(doc.rules or "{}")
	rate = rules.get("standard_rate")
	if set(rules) != {"standard_rate"} or isinstance(rate, bool) or not isinstance(rate, int | float) or not 0 < rate < 100 or flt(rate, 2) != rate:
		frappe.throw(_('VAT rule parameters must be exactly {0}, with a percentage above 0 and below 100.').format('{"standard_rate": 12}'))


def on_rule_version_update(doc, method=None):
	"""A newly activated rate gets its templates in every company with VAT, in the same transaction."""
	if doc.flags.twob_activate and is_vat_version(doc) and cint(doc.enabled):
		from twob_uz.vat.setup import install_all

		install_all()


def standard_rate(on_date) -> float:
	"""The standard rate in force on a date; an error when no activated version covers it."""
	return flt(rule_version(FRAMEWORK, SUBJECT, on_date)["rules"]["standard_rate"])


def known_rates() -> list[float]:
	"""Standard rates of all activated versions: past ones stay usable for corrections."""
	return sorted({flt(r["rules"]["standard_rate"]) for r in active_rows(RULE_VERSION, {"framework": FRAMEWORK}) if SUBJECT in r["subjects"]})
