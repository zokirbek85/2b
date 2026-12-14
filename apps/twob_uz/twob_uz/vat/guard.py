"""Checks of VAT on sales and purchase invoices (validate, so also on submit and amend).

Only companies with an active VAT setup are checked. Posted documents are never re-validated: a new
rate does not touch them. ERPNext calculates the amounts; this module decides only which rate is lawful.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, flt, formatdate

from twob_uz.vat.rules import standard_rate
from twob_uz.vat.setup import active_setup, outdated_account

EXEMPT = "N/A"  # ERPNext's mark for "tax does not apply to this item"
LINK = {"Sales Invoice": "sales_invoice_item", "Purchase Invoice": "purchase_invoice_item"}


def vat_date(doc):
	"""The date that decides the rate. Sale: the invoice date. Purchase: the supplier's invoice date when
	given. A correction (return, debit note) belongs to the original turnover, so it uses the original's date."""
	original = _original(doc)
	if original:
		return vat_date(original)
	return (doc.get("bill_date") if doc.doctype == "Purchase Invoice" else None) or doc.posting_date


def _original(doc):
	if (cint(doc.get("is_return")) or cint(doc.get("is_debit_note"))) and doc.get("return_against") and doc.return_against != doc.name:
		return frappe.get_doc(doc.doctype, doc.return_against)


def _vat_row(doc, account):
	rows = [t for t in doc.get("taxes") or [] if t.account_head == account]
	if len(rows) > 1:
		frappe.throw(_("VAT account {0} is used in more than one tax row.").format(account))
	return rows[0] if rows else None


def _item_rate(item, account, row):
	"""12.0, 0.0, "N/A", or None when the document has no VAT row."""
	if not row:
		return None
	value = json.loads(item.get("item_tax_rate") or "{}").get(account, row.rate)
	return EXEMPT if value == EXEMPT else flt(value, 6)


def validate_invoice(doc, method=None):
	cfg = active_setup(doc.company)
	if not cfg:
		return
	own, other = cfg["output_account"], cfg["input_account"]
	if doc.doctype == "Purchase Invoice":
		own, other = other, own
	heads = {t.account_head for t in doc.get("taxes") or []}
	if other in heads:
		frappe.throw(_("{0} is the VAT account of the other side: sales use the output account, purchases the input account.").format(other))
	old = outdated_account(doc.company)
	if old and old in heads and old != own:
		frappe.throw(_("{0} is ERPNext's outdated 20% VAT account. Use {1}.").format(old, own))

	row = _vat_row(doc, own)
	original = _original(doc)
	if original:
		_check_against_original(doc, original, own, row)
	if not row:
		_check_not_omitted(doc, own)
		return
	_check_row(row)
	day = vat_date(doc)
	rate = standard_rate(day)
	for value, where in [(flt(row.rate, 6), _("tax row {0}").format(row.idx)),
	                     *((_item_rate(i, own, row), _("item row {0}").format(i.idx)) for i in doc.items)]:
		if value not in (rate, 0.0, EXEMPT):
			frappe.throw(_("VAT {0}% ({1}) is not in force on {2}. Allowed: {3}%, 0% or exempt.").format(
				f"{value:g}", where, formatdate(day), f"{rate:g}"), title=_("Wrong VAT rate"))


def _check_row(row):
	if row.charge_type not in ("On Net Total", "On Previous Row Total"):
		frappe.throw(_("VAT is calculated from the price; a fixed VAT amount is not allowed (tax row {0}).").format(row.idx))
	if cint(row.get("dont_recompute_tax")):
		frappe.throw(_("The VAT amount cannot be entered by hand (tax row {0}).").format(row.idx))
	if row.parenttype == "Purchase Invoice" and (row.category != "Total" or row.add_deduct_tax != "Add"):
		frappe.throw(_("Input VAT is added to the total and is not part of the item cost (tax row {0}).").format(row.idx))


def _check_not_omitted(doc, account):
	"""A taxable item, or a VAT template whose rows were not copied (the Desk copies them, an API caller
	may not), would post an invoice without VAT."""
	header = doc.get("taxes_and_charges")
	if header:
		rows = frappe.get_all(doc.meta.get_field("taxes").options, filters={"parent": header, "account_head": account}, pluck="rate")
		if any(flt(r) for r in rows):
			frappe.throw(_("Template {0} is selected, but the document has no VAT row.").format(header))
	for item in doc.items:
		if not item.get("item_tax_template"):
			continue
		rate = frappe.db.get_value("Item Tax Template Detail", {"parent": item.item_tax_template, "tax_type": account}, "tax_rate")
		if flt(rate):
			frappe.throw(_("Item row {0} has the tax template {1}, but the document has no VAT row. Select a VAT template.").format(
				item.idx, item.item_tax_template))


def _check_against_original(doc, original, account, row):
	"""A correction carries the VAT of what it corrects."""
	first = _vat_row(original, account)
	rates = {i.name: _item_rate(i, account, first) for i in original.items}
	for item in doc.items:
		linked = item.get(LINK[doc.doctype])
		allowed = {rates[linked]} if linked in rates else set(rates.values())
		if _item_rate(item, account, row) not in allowed:
			frappe.throw(_("Item row {0}: VAT differs from the corrected invoice {1}.").format(item.idx, original.name), title=_("Wrong VAT rate"))
