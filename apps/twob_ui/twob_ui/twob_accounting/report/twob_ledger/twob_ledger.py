"""2B ledger: the posted ledger rows the reader may read, with running balance per filter.

Read through frappe.get_list, so the 2B rights, the company scope (User Permission) and the permission
hooks of twob_core apply exactly as in the GL Entry list. It shows what is posted; it computes no
statutory figure (ОСВ, account card and шахматка are C2, not built yet).
"""

import frappe
from frappe import _
from frappe.utils import flt, get_first_day, getdate, nowdate


def execute(filters=None):
	f = frappe._dict(filters or {})
	if not f.company:
		frappe.throw(_("Select a company."))
	if f.company not in frappe.get_list("Company", pluck="name"):
		frappe.throw(_("You have no access to this company."), frappe.PermissionError)
	start = getdate(f.from_date or get_first_day(nowdate()))
	end = getdate(f.to_date or nowdate())
	conds = [["company", "=", f.company], ["is_cancelled", "=", 0], ["posting_date", "between", [start, end]]]
	for key in ("account", "voucher_type", "voucher_no", "party"):
		if f.get(key):
			conds.append([key, "=", f.get(key)])
	rows = frappe.get_list("GL Entry", filters=conds,
	                       fields=["posting_date", "voucher_type", "voucher_no", "account", "party_type", "party",
	                               "debit", "credit", "against", "remarks", "cost_center"],
	                       order_by="posting_date asc, creation asc", limit_page_length=0)
	balance = 0.0
	for r in rows:
		balance += flt(r.debit) - flt(r.credit)
		r.balance = balance if f.get("account") else None
	columns = [
		{"fieldname": "posting_date", "label": _("Posting Date"), "fieldtype": "Date", "width": 100},
		{"fieldname": "voucher_type", "label": _("Voucher Type"), "fieldtype": "Link", "options": "DocType", "width": 130},
		{"fieldname": "voucher_no", "label": _("Voucher No"), "fieldtype": "Dynamic Link", "options": "voucher_type", "width": 170},
		{"fieldname": "account", "label": _("Account"), "fieldtype": "Link", "options": "Account", "width": 200},
		{"fieldname": "debit", "label": _("Debit"), "fieldtype": "Currency", "width": 140},
		{"fieldname": "credit", "label": _("Credit"), "fieldtype": "Currency", "width": 140},
		{"fieldname": "balance", "label": _("Balance"), "fieldtype": "Currency", "width": 140},
		{"fieldname": "party", "label": _("Party"), "fieldtype": "Dynamic Link", "options": "party_type", "width": 160},
		{"fieldname": "against", "label": _("Against Account"), "fieldtype": "Data", "width": 160},
		{"fieldname": "cost_center", "label": _("Cost Center"), "fieldtype": "Link", "options": "Cost Center", "width": 120},
		{"fieldname": "remarks", "label": _("Remarks"), "fieldtype": "Data", "width": 220},
	]
	return columns, rows
