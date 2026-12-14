"""A version of the statutory chart of accounts, as data.

Its legal source, dates and format (code length, currency) come from the rule version it belongs to.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint

from twob_core import dual_control
from twob_uz.charts import COMPANY_CHART, SUBJECT, TEMPLATE
from twob_uz.frameworks import RULE_VERSION
from twob_uz.frameworks.registry import active_rows, check_locked_fields, subject_list

ROW_FIELDS = ("account_code", "parent_code", "is_group", "official_name", "name_uz", "name_ru", "name_en", "nature", "root_type",
              "account_type", "foreign_currency", "company_default", "wording_only")
CHECKS = {"is_group", "foreign_currency", "wording_only"}
PARAMETERS = {"code_length", "off_balance_code_length", "currency"}
MAX_NAME = 120  # an ERPNext account is named "<code> - <name> - <company abbreviation>", at most 140 characters

ROOTS_BY_NATURE = {
	"Active": {"Asset"}, "Contra-active": {"Asset"}, "Passive": {"Liability", "Equity"}, "Contra-passive": {"Liability", "Equity"},
	"Transit": {"Income", "Expense", "Equity"}, "Off-balance": {""},
}
ROOTS_BY_TYPE = {
	"Accumulated Depreciation": {"Asset"}, "Bank": {"Asset"}, "Capital Work in Progress": {"Asset"}, "Cash": {"Asset"},
	"Cost of Goods Sold": {"Expense"}, "Fixed Asset": {"Asset"}, "Income Account": {"Income"}, "Payable": {"Asset", "Liability"},
	"Receivable": {"Asset", "Liability"}, "Stock": {"Asset"}, "Tax": {"Asset", "Liability"},
}


# --------------------------------------------------------------------------- rule version of a chart


def validate_rule_version(doc, method=None):
	"""A rule version with the subject chart-of-accounts states the format of the chart."""
	subjects = subject_list(doc.subjects)
	if SUBJECT not in subjects:
		return
	if subjects != [SUBJECT]:
		frappe.throw(_("The chart of accounts is kept in a separate rule version with the single subject {0}.").format(SUBJECT))
	p = json.loads(doc.rules or "{}")
	lengths = [p.get("code_length"), p.get("off_balance_code_length")]
	if set(p) != PARAMETERS or not all(type(n) is int and 2 <= n <= 10 for n in lengths) or lengths[0] == lengths[1] \
			or not frappe.db.exists("Currency", p["currency"]):
		frappe.throw(_("Chart rule parameters must be exactly {0}.").format('{"code_length": 4, "off_balance_code_length": 3, "currency": "UZS"}'))


# --------------------------------------------------------------------------- dual-controlled record


def rows_of(doc) -> list[dict]:
	rows = [{f: cint(r.get(f)) if f in CHECKS else (r.get(f) or "") for f in ROW_FIELDS} for r in doc.accounts]
	return sorted(rows, key=lambda r: r["account_code"])


def template_config(doc) -> dict:
	return {"title": doc.title, "rule_version": doc.rule_version, "enabled": cint(doc.enabled), "accounts": rows_of(doc)}


def active_template(name: str) -> dict | None:
	"""The activated configuration, or None."""
	raw = frappe.db.get_value(TEMPLATE, name, "active_config")
	return json.loads(raw) if raw else None


def validate(doc):
	for r in doc.accounts:
		for f in ("account_code", "parent_code", "official_name", "name_uz", "name_ru", "name_en"):
			r.set(f, " ".join((r.get(f) or "").split()))
	version = frappe.db.get_value(RULE_VERSION, doc.rule_version, ["subjects", "rules"], as_dict=True)
	if not version or subject_list(version.subjects) != [SUBJECT]:
		frappe.throw(_("Rule version {0} is not about the chart of accounts.").format(doc.rule_version))
	problems = check_rows(rows_of(doc), json.loads(version.rules))
	if problems:
		more = [_("… and {0} more").format(len(problems) - 20)] if len(problems) > 20 else []
		frappe.throw("<br>".join(frappe.utils.escape_html(p) for p in problems[:20] + more), title=_("Chart of accounts is not valid"))
	dual_control.on_validate(doc)
	check_locked_fields(doc, template_config(doc), {"title", "enabled"})
	if doc.flags.twob_activate and cint(doc.enabled):
		_check_activation(doc)
	if not cint(doc.enabled):
		used = [r["name"] for r in company_charts() if r["chart_template"] == doc.name]
		if used:
			frappe.throw(_("Chart {0} is in use and cannot be disabled: {1}").format(doc.name, ", ".join(used[:10])))


def _check_activation(doc):
	# the row lock lets only one of two simultaneous activations through
	frappe.db.sql(f"select name from `tab{RULE_VERSION}` where name=%s for update", doc.rule_version)
	if not active_rows(RULE_VERSION, {"name": doc.rule_version}):
		frappe.throw(_("Rule version {0} is not active. The official text is verified and activated there first.").format(doc.rule_version))
	for r in active_rows(TEMPLATE, {"rule_version": doc.rule_version}, lock=True):
		if r["name"] != doc.name:
			frappe.throw(_("Rule version {0} already has an active chart: {1}.").format(doc.rule_version, r["name"]))


def company_charts() -> list[dict]:
	return [{"name": r.name, **json.loads(r.active_config)}
	        for r in frappe.get_all(COMPANY_CHART, filters={"active_config": ["is", "set"]}, fields=["name", "active_config"])]


def on_update(doc):
	dual_control.on_update(doc)


def protect_delete(doc):
	if doc.active_config:
		frappe.throw(_("{0} has been in force; disable it (with dual control) instead of deleting.").format(doc.name), frappe.PermissionError)


# --------------------------------------------------------------------------- the chart itself


def check_rows(rows: list[dict], rules: dict) -> list[str]:
	"""Everything wrong with a chart, as messages."""
	out, by_code, defaults = [], {}, {}
	if not rows:
		return [_("The chart has no accounts.")]
	for r in rows:
		if r["account_code"] in by_code:
			out.append(_("{0}: the code is used twice.").format(r["account_code"]))
		by_code[r["account_code"]] = r
	for r in rows:
		code, parent = r["account_code"], by_code.get(r["parent_code"])
		say = lambda text, code=code: out.append(f"{code}: {text}")  # noqa: E731
		off = r["nature"] == "Off-balance"
		want = rules["off_balance_code_length"] if off else rules["code_length"]
		if not (code.isascii() and code.isdigit()) or len(code) != want:
			say(_("the code must have exactly {0} digits.").format(want))
		for f in ("official_name", "name_uz", "name_ru", "name_en"):
			if not r[f] or (f != "official_name" and len(r[f]) > MAX_NAME):
				say(_("{0} must have 1 to {1} characters.").format(f, MAX_NAME))
		if r["root_type"] not in ROOTS_BY_NATURE.get(r["nature"], ()):
			say(_("root type {0} does not fit the nature {1}.").format(r["root_type"] or "-", r["nature"] or "-"))
		if r["account_type"] and r["root_type"] not in ROOTS_BY_TYPE.get(r["account_type"], ()):
			say(_("account type {0} does not fit root type {1}.").format(r["account_type"], r["root_type"] or "-"))
		if off:
			if r["parent_code"] or r["is_group"] or r["account_type"] or r["company_default"] or r["foreign_currency"]:
				say(_("an off-balance account has only a code and names."))
			continue
		if not r["parent_code"]:
			if not r["is_group"]:
				say(_("an account without a summary account must itself be a group."))
		elif not parent or parent["nature"] == "Off-balance":
			say(_("summary account {0} is not in the chart.").format(r["parent_code"]))
		elif not parent["is_group"] or parent["parent_code"]:
			say(_("{0} is not a summary account.").format(r["parent_code"]))  # two levels, so no circles are possible
		elif parent["root_type"] != r["root_type"]:
			say(_("root type differs from summary account {0}.").format(r["parent_code"]))
		if r["foreign_currency"] and not r["is_group"]:
			say(_("a foreign currency account must be a group with one account per currency."))
		if r["company_default"]:
			if r["is_group"]:
				say(_("a group cannot be a company default."))
			if r["company_default"] in defaults:
				say(_("{0} is already set by {1}.").format(r["company_default"], defaults[r["company_default"]]))
			defaults[r["company_default"]] = code
	return out
