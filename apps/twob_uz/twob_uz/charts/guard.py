"""Accounts of a company that uses a statutory chart.

An account is either an account of the chart, unchanged, or a working account of the company whose
number continues the code of a chart account (44101 under 4410). NSBU 21, para. 4: organisations build
their working chart on the basis of the standard one.
"""

import frappe
from frappe import _
from frappe.utils import cint, cstr

from twob_uz.charts.company_chart import active_chart, ledger_rows
from twob_uz.charts.template import active_template

NAMES = ("name_uz", "name_ru", "name_en")


def _rows(company) -> dict | None:
	if frappe.flags.twob_chart_install == company:
		return None
	chart = active_chart(company)
	return ledger_rows(active_template(chart["chart_template"])) if chart else None


def _refuse(text):
	frappe.throw(text, frappe.PermissionError, title=_("Statutory chart of accounts"))


def validate_account(doc, method=None):
	rows = _rows(doc.company)
	if rows is None:
		return
	before = doc.get_doc_before_save()
	if before and cstr(before.account_number) in rows and (doc.account_number, doc.account_name) != (before.account_number, before.account_name):
		_refuse(_("{0} is an account of the statutory chart; its name, place, type and currency cannot change.").format(before.name))
	if cint(doc.disabled):
		return  # checked in full when it is enabled again
	if not doc.parent_account:
		if not before or cint(before.disabled):
			_refuse(_("The chart of {0} has no other top-level accounts.").format(doc.company))
		return
	number = cstr(doc.account_number).strip()
	parent = frappe.db.get_value("Account", doc.parent_account, ["account_number", "parent_account", "disabled"], as_dict=True)
	if not parent or parent.disabled:
		_refuse(_("Account {0}: the parent account is not in use.").format(doc.name or number))
	currency = frappe.db.get_value("Company", doc.company, "default_currency")
	if number in rows:
		_check_official(doc, before, rows[number], parent, currency)
	else:
		_check_working(doc, number, rows, parent, currency)


def _check_official(doc, before, row, parent, currency):
	code = row["account_code"]
	same_name = bool(before) or doc.account_name in {row[f] for f in NAMES}  # a later change is refused above
	same_parent = parent.account_number == row["parent_code"] if row["parent_code"] else not parent.parent_account
	divided = cint(doc.is_group) and not row["is_group"]  # a chart account may be divided into working accounts
	same_type = (doc.account_type or "") == row["account_type"] or (divided and not doc.account_type)
	if not (same_name and same_parent and same_type and doc.root_type == row["root_type"]
	        and cint(doc.is_group) >= row["is_group"] and (doc.account_currency or currency) == currency):
		_refuse(_("{0} is an account of the statutory chart; its name, place, type and currency cannot change.").format(code))


def _check_working(doc, number, rows, parent, currency):
	length = min(len(c) for c in rows)
	base = rows.get(number[:length])
	if not (number.isascii() and number.isdigit()) or len(number) <= length or not base or not base["parent_code"]:
		_refuse(_("Account number “{0}” must continue the code of a chart account, for example 44101 for 4410.").format(number))
	above = cstr(parent.account_number)
	if above not in (base["account_code"], base["parent_code"]) and not (len(above) > length and number.startswith(above) and number != above):
		_refuse(_("Account {0} belongs under {1} or {2}.").format(number, base["account_code"], base["parent_code"]))
	if base["foreign_currency"] and not cint(doc.is_group) and (doc.account_currency or currency) == currency:
		_refuse(_("{0} is for foreign currency; account {1} cannot be in {2}.").format(base["account_code"], number, currency))


def on_account_rename(doc, method=None, old=None, new=None, merge=False):
	"""Account.after_rename. ERPNext changes number and name directly in the database, without validate."""
	rows = _rows(doc.company)
	if rows is None:
		return
	if merge:
		_refuse(_("Accounts of {0} cannot be merged: posted entries would move to another account.").format(doc.company))
	number, abbr = cstr(doc.account_number), frappe.db.get_value("Company", doc.company, "abbr")
	label = f"{number} - {doc.account_name}" if number else doc.account_name
	if new != f"{label} - {abbr}":
		_refuse(_("The name of an account follows from its number and name."))
	if old.startswith(f"{label} - "):
		return  # only the abbreviation of the company changed
	if number in rows or old.split(" - ")[0] in rows:
		_refuse(_("{0} is an account of the statutory chart; its name, place, type and currency cannot change.").format(old))
	doc.flags.ignore_permissions = True
	validate_account(doc)


def protect_delete(doc, method=None):
	rows = _rows(doc.company)
	if rows and cstr(doc.account_number) in rows:
		_refuse(_("{0} is an account of the statutory chart and cannot be deleted. Disable it if it is not used.").format(doc.name))


def guard_company(doc, method=None):
	"""Company.validate: ERPNext can copy the accounts of another company. A statutory chart is never copied:
	every company gets it through its own record, with two persons and its own framework assignment."""
	if doc.is_new() and doc.get("existing_company") and active_chart(doc.existing_company):
		_refuse(_("The statutory chart of {0} cannot be copied. Create the company with a standard chart and then its company chart.").format(doc.existing_company))
