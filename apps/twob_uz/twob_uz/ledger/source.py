"""Reading GL Entry for the C2 reports: scope, rights, balances and cancelled pairs.

Every query goes through `frappe.get_list`, so the 2B rights, the company scope (User Permission) and
the permission hooks of twob_core apply. Nothing is written and no other register is kept.

Cancellation. 2B keeps ERPNext's immutable ledger on: a cancelled document leaves its first rows as they
are and adds swapped rows on the day of cancellation, all with is_cancelled = 0. Therefore:

- first rows and their reversal both inside the period: the pair is left out of the turnover. Balances do
  not change, because the two rows add up to zero on the same account;
- reversal in a later period: the earlier period stays as it was, the reversal is turnover of its own
  period. A past period never changes. (Provisional, PO 2026-12-21; the Chief Accountant confirms.)

Rows with is_cancelled = 1 come from a ledger that was not immutable; they are a pair as well.
"""

from collections import defaultdict
from decimal import Decimal

import frappe
from frappe import _
from frappe.utils import cint, flt, get_first_day, getdate, nowdate

GL = "GL Entry"
REVERSAL = "On cancellation of "  # written by erpnext.accounts.general_ledger.make_reverse_gl_entries, not translated
ZERO = Decimal(0)
CENT = Decimal("0.01")
CHUNK = 500


def dec(value):
	return Decimal(str(flt(value, 2))).quantize(CENT)


def is_reversal(row):
	return row.remarks == REVERSAL + row.voucher_no


class Scope:
	"""Checked filters of one report run, and the ledger rows inside them."""

	def __init__(self, filters):
		f = frappe._dict(filters or {})
		if not f.company:
			frappe.throw(_("Select a company."))
		if not frappe.has_permission(GL, "read") or f.company not in frappe.get_list("Company", pluck="name", limit_page_length=0):
			frappe.throw(_("You have no access to this company."), frappe.PermissionError)
		self.f, self.company = f, f.company
		self.start = getdate(f.from_date or get_first_day(nowdate()))
		self.end = getdate(f.to_date or nowdate())
		if self.start > self.end:
			frappe.throw(_("The start of the period is after its end."))
		self.accounts = {a.name: a for a in frappe.get_list(
			"Account", filters={"company": self.company}, limit_page_length=0,
			fields=["name", "account_name", "account_number", "parent_account", "is_group", "account_type", "root_type", "account_currency"])}
		self.children = defaultdict(list)
		for a in sorted(self.accounts.values(), key=self.key):
			self.children[a.parent_account if a.parent_account in self.accounts else None].append(a.name)
		self.company_currency = frappe.get_cached_value("Company", self.company, "default_currency")
		self.currency = f.currency or self.company_currency
		self.dr, self.cr = ("debit_in_account_currency", "credit_in_account_currency") if f.currency else ("debit", "credit")

	# ---------------------------------------------------------------- accounts

	@staticmethod
	def key(account):
		"""Order of accounts: by number when the chart has numbers (BHMS), by name when it has none."""
		return (account.account_number or account.account_name or "").lower(), account.name

	def label(self, name):
		a = self.accounts.get(name)
		return (f"{a.account_number} {a.account_name}" if a.account_number else a.account_name) if a else name

	def known(self, name):
		if name not in self.accounts:
			frappe.throw(_("Account {0} does not belong to this company.").format(frappe.bold(name)))
		return self.accounts[name]

	def below(self, name):
		"""The account and everything under it."""
		out, todo = [], [name]
		while todo:
			n = todo.pop()
			out.append(n)
			todo += self.children.get(n, [])
		return out

	def leaves(self, name):
		return [n for n in self.below(name) if not self.accounts[n].is_group]

	def in_range(self, first, last):
		"""Test for an account range, both ends included; a summary account stands for all its accounts."""
		low = min(self.key(self.accounts[n])[0] for n in self.below(self.known(first).name)) if first else None
		high = max(self.key(self.accounts[n])[0] for n in self.below(self.known(last).name)) if last else None
		if first and last and low > high:
			frappe.throw(_("The first account of the range comes after the last one."))
		return lambda n: (low is None or self.key(self.accounts[n])[0] >= low) and (high is None or self.key(self.accounts[n])[0] <= high)

	# ---------------------------------------------------------------- rows

	def conditions(self, narrow=True):
		"""Filters of the reader. narrow=False: the whole company, needed to see complete documents."""
		conds = [["company", "=", self.company], ["is_cancelled", "=", 0]]
		if not narrow:
			return conds
		if self.f.party:
			conds.append(["party", "=", self.f.party])
			if self.f.party_type:
				conds.append(["party_type", "=", self.f.party_type])
		if self.f.currency:
			conds.append(["account_currency", "=", self.f.currency])
		if self.f.cost_center:
			cc = frappe.db.get_value("Cost Center", self.f.cost_center, ["lft", "rgt", "company"], as_dict=True)
			if not cc or cc.company != self.company:
				frappe.throw(_("You have no access to this cost center."), frappe.PermissionError)
			conds.append(["cost_center", "in", frappe.get_list("Cost Center", limit_page_length=0, pluck="name",
			              filters={"company": self.company, "lft": [">=", cc.lft], "rgt": ["<=", cc.rgt]}) or [""]])
		return conds

	def period(self):
		return [["posting_date", "between", [self.start, self.end]]]

	def rows(self, conds):
		out = frappe.get_list(GL, filters=conds, order_by="posting_date asc, creation asc, name asc", limit_page_length=0,
		                      fields=["name", "posting_date", "voucher_type", "voucher_no", "account", "party_type", "party", "against",
		                              "cost_center", "finance_book", "account_currency", "remarks", f"{self.dr} as debit", f"{self.cr} as credit"])
		for r in out:
			r.debit, r.credit = dec(r.debit), dec(r.credit)
		return out

	def of_vouchers(self, numbers, conds):
		numbers, out = sorted(set(numbers)), []
		for i in range(0, len(numbers), CHUNK):
			out += self.rows([*conds, ["voucher_no", "in", numbers[i:i + CHUNK]]])
		return out

	def sums(self, conds):
		"""(account, party type, party) -> [debit, credit]"""
		out = defaultdict(lambda: [ZERO, ZERO])
		for r in frappe.get_list(GL, filters=conds, group_by="account, party_type, party", limit_page_length=0,
		                         fields=["account", "party_type", "party", {"SUM": self.dr, "as": "debit"}, {"SUM": self.cr, "as": "credit"}]):
			total = out[(r.account, r.party_type or "", r.party or "")]
			total[0] += dec(r.debit)
			total[1] += dec(r.credit)
		return out

	def cancelled_pairs(self, narrow=True):
		"""Rows of the period that a reversal in the same period takes back, with those reversals."""
		conds = self.conditions(narrow) + self.period()
		reversals = [r for r in self.rows([*conds, ["remarks", "like", REVERSAL + "%"]]) if is_reversal(r)]
		if not reversals:
			return {}
		first = defaultdict(list)
		for r in self.of_vouchers([r.voucher_no for r in reversals], conds):
			if not is_reversal(r):
				first[self._identity(r, r.debit, r.credit)].append(r)
		out = {}
		for r in reversals:
			if match := first.get(self._identity(r, r.credit, r.debit)):
				o = match.pop(0)
				out[o.name], out[r.name] = o, r
		return out

	@staticmethod
	def _identity(r, debit, credit):
		return (r.voucher_type, r.voucher_no, r.account, r.party_type or "", r.party or "", r.cost_center or "",
		        r.finance_book or "", r.account_currency or "", debit, credit)

	def filtered(self):
		"""Is only a part of the ledger shown? Then debit and credit need not be equal."""
		return any(self.f.get(k) for k in ("from_account", "to_account", "account", "party", "currency", "cost_center"))


def enabled(value, default=1):
	return cint(default if value is None else value)
