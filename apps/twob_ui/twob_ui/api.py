"""Data of the 2B home page.

Every figure is read with the rights of the signed-in user: `frappe.get_list` applies the 2B rights,
the company scope (User Permission) and twob_core's permission hooks. Nothing here bypasses a right;
a figure the user may not read is returned as `no_permission`, never as a number. No figure is
invented: a figure without data is `no_data`.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, get_first_day, getdate, nowdate

OK, NO_PERMISSION, NO_DATA = "ok", "no_permission", "no_data"
GL = "GL Entry"


def _companies():
	return frappe.get_list("Company", fields=["name", "tax_id", "default_currency"], order_by="name asc")


def _period(from_date, to_date):
	to = getdate(to_date or nowdate())
	start = getdate(from_date) if from_date else get_first_day(to)
	if start > to:
		frappe.throw(_("The start of the period is after its end."))
	return start, to


def _accounts(company):
	"""Account -> (account_type, root_type), only accounts the user may read."""
	if not frappe.has_permission("Account", "read"):
		return None
	rows = frappe.get_list("Account", filters={"company": company, "is_group": 0},
	                       fields=["name", "account_type", "root_type"], limit_page_length=0)
	return {r.name: r for r in rows}


def _sums(company, to, start=None, cost_center=None):
	"""Debit - credit per account from the user's readable ledger rows."""
	filters = [["company", "=", company], ["is_cancelled", "=", 0], ["posting_date", "<=", to]]
	if start:
		filters.append(["posting_date", ">=", start])
	if cost_center:
		filters.append(["cost_center", "=", cost_center])
	rows = frappe.get_list(GL, filters=filters, fields=["account", {"SUM": "debit", "as": "debit"}, {"SUM": "credit", "as": "credit"}],
	                       group_by="account", limit_page_length=0)
	return {r.account: flt(r.debit) - flt(r.credit) for r in rows}


def _figure(value, has_rows, source):
	return {"status": OK if has_rows else NO_DATA, "value": value if has_rows else None, "source": source}


def _ledger_figures(company, start, to, cost_center):
	keys = ("cash", "receivables", "payables", "stock", "income", "expense", "result")
	if not frappe.has_permission(GL, "read") or (accounts := _accounts(company)) is None:
		return {k: {"status": NO_PERMISSION, "value": None, "source": None} for k in keys}

	balance = _sums(company, to)
	movement = _sums(company, to, start, cost_center)

	def by_type(sums, types):
		hit = [a for a in sums if accounts.get(a) and accounts[a].account_type in types]
		return sum(sums[a] for a in hit), bool(hit)

	def by_root(sums, root):
		hit = [a for a in sums if accounts.get(a) and accounts[a].root_type == root]
		return sum(sums[a] for a in hit), bool(hit)

	cash, c_ok = by_type(balance, {"Cash", "Bank"})
	recv, r_ok = by_type(balance, {"Receivable"})
	pay, p_ok = by_type(balance, {"Payable"})
	stock, s_ok = by_type(balance, {"Stock"})
	inc, i_ok = by_root(movement, "Income")
	exp, e_ok = by_root(movement, "Expense")
	bal_src = "GL Entry: balance at the end of the period, accounts of type {0}"
	mov_src = "GL Entry: movement in the period, {0} accounts" + (", cost center" if cost_center else "")
	return {
		"cash": _figure(cash, c_ok, bal_src.format("Cash, Bank")),
		"receivables": _figure(recv, r_ok, bal_src.format("Receivable")),
		"payables": _figure(-pay, p_ok, bal_src.format("Payable")),
		"stock": _figure(stock, s_ok, bal_src.format("Stock")),
		"income": _figure(-inc, i_ok, mov_src.format("Income")),
		"expense": _figure(exp, e_ok, mov_src.format("Expense")),
		"result": _figure(-inc - exp, i_ok or e_ok, "Income minus expense of the period"),
	}


def _approvals(company):
	from twob_core.approvals.engine import get_my_pending_approvals

	mine = [r for r in get_my_pending_approvals() if r["company"] == company]
	limit = getdate(add_days(nowdate(), -3))
	# the page shows the oldest six; the counts are of the whole queue
	late = [r for r in mine if r.get("requested_on") and getdate(r["requested_on"]) < limit]
	return {"count": len(mine), "late": len(late), "items": mine[:6]}


def _recent(company):
	if not frappe.has_permission(GL, "read"):
		return {"status": NO_PERMISSION, "items": []}
	rows = frappe.get_list(GL, filters={"company": company, "is_cancelled": 0},
	                       fields=["voucher_type", "voucher_no", {"MAX": "posting_date", "as": "posting_date"},
	                               {"SUM": "debit", "as": "amount"}, {"MAX": "creation", "as": "created"}],
	                       group_by="voucher_type, voucher_no", order_by="created desc", limit_page_length=8)
	return {"status": OK if rows else NO_DATA, "items": rows}


def _overdue(doctype, company):
	if not frappe.has_permission(doctype, "read"):
		return None
	rows = frappe.get_list(doctype, filters={"company": company, "docstatus": 1, "outstanding_amount": [">", 0],
	                                         "due_date": ["<", nowdate()]},
	                       fields=[{"COUNT": "name", "as": "n"}, {"SUM": "outstanding_amount", "as": "amount"}])
	return rows[0] if rows and cint(rows[0].n) else None


def _alerts(company, approvals):
	from twob_core.approvals.engine import has_posting_rule

	out = []
	for doctype, label in (("Purchase Invoice", "purchase invoices"), ("Payment Entry", "payments")):
		if frappe.has_permission(doctype, "create") and not has_posting_rule(company, doctype):
			out.append({"level": "high", "text": "No active approval rule for {0}: they cannot be posted in this company.",
			            "args": [label]})
	for doctype, label, route in (("Purchase Invoice", "Overdue supplier invoices", "purchase-invoice"),
	                              ("Sales Invoice", "Overdue customer invoices", "sales-invoice")):
		if hit := _overdue(doctype, company):
			out.append({"level": "medium", "text": label + ": {0}", "args": [cint(hit.n)], "amount": flt(hit.amount),
			            "route": route})
	if approvals["late"]:
		out.append({"level": "medium", "text": "Approvals waiting for you longer than 3 days: {0}", "args": [approvals["late"]]})
	return out


@frappe.whitelist()
def home(company: str | None = None, from_date: str | None = None, to_date: str | None = None,
         cost_center: str | None = None):
	companies = _companies()
	if not companies:
		return {"companies": [], "company": None}
	names = [c.name for c in companies]
	if company and company not in names:
		frappe.throw(_("You have no access to this company."), frappe.PermissionError)
	company = company or frappe.defaults.get_user_default("Company")
	if company not in names:
		company = names[0]
	this = next(c for c in companies if c.name == company)
	start, to = _period(from_date, to_date)

	cost_centers = []
	if frappe.has_permission("Cost Center", "read"):
		cost_centers = frappe.get_list("Cost Center", filters={"company": company, "is_group": 0}, pluck="name",
		                               order_by="name asc", limit_page_length=0)
	if cost_center and cost_center not in cost_centers:
		frappe.throw(_("You have no access to this cost center."), frappe.PermissionError)

	approvals = _approvals(company)
	return {
		"companies": [c.name for c in companies],
		"company": company,
		"tax_id": this.tax_id,
		"currency": this.default_currency,
		"cost_centers": cost_centers,
		"cost_center": cost_center,
		"from_date": str(start),
		"to_date": str(to),
		"figures": _ledger_figures(company, start, to, cost_center),
		"approvals": approvals,
		"recent": _recent(company),
		"alerts": _alerts(company, approvals),
	}
