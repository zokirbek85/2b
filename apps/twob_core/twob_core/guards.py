"""Server-side guards for the 2B permission policy (Sprint 1.1).

All guards are document hooks, so they apply equally to Desk, REST, RPC, imports,
background jobs and integrations.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt

ROLE_PREFIX = "2B "
# Roles Frappe assigns automatically; allowed alongside 2B roles.
AUTOMATIC_ROLES = {"All", "Guest", "Desk User"}

# Posted financial records: never deleted (cancelled ones stay as part of the audit trail).
FINANCIAL_DOCTYPES = {
	"Journal Entry", "Payment Entry", "Purchase Invoice", "Sales Invoice", "POS Invoice",
	"Purchase Receipt", "Delivery Note", "Stock Entry", "Stock Reconciliation", "Landed Cost Voucher",
	"Asset", "Asset Value Adjustment", "Asset Capitalization", "Asset Repair", "Period Closing Voucher",
	"Exchange Rate Revaluation", "Invoice Discounting", "Dunning", "Payroll Entry", "Salary Slip",
	"Expense Claim", "Subcontracting Receipt",
}
LEDGER_DOCTYPES = {"GL Entry", "Payment Ledger Entry", "Stock Ledger Entry"}


def _skip():
	fl = frappe.flags
	return bool(fl.in_install or fl.in_patch or fl.in_migrate)


# --------------------------------------------------------------------------- deletion

def block_posted_delete(doc, method=None):
	if _skip():
		return
	if doc.doctype in LEDGER_DOCTYPES:
		frappe.throw(_("Ledger entries cannot be deleted."), frappe.PermissionError, title=_("Not allowed"))
	if doc.doctype in FINANCIAL_DOCTYPES and cint(doc.docstatus) in (1, 2):
		frappe.throw(
			_("{0} {1} has been posted and cannot be deleted. Corrections are made by cancellation (reversal) or adjustment.").format(
				_(doc.doctype), doc.name
			),
			frappe.PermissionError,
			title=_("Not allowed"),
		)


# --------------------------------------------------------------------------- users / roles

def enforce_role_separation(doc, method=None):
	"""Least privilege: a user holding any 2B role may not also hold ERPNext/Frappe standard
	roles, so no permission is inherited from ERPNext defaults."""
	if _skip() or doc.name in ("Administrator", "Guest"):
		return
	roles = {r.role for r in doc.get("roles") or []}
	if not any(r.startswith(ROLE_PREFIX) for r in roles):
		return
	extra = sorted(r for r in roles if not r.startswith(ROLE_PREFIX) and r not in AUTOMATIC_ROLES)
	if extra:
		frappe.throw(
			_("User {0} has 2B roles and may not also hold standard roles: {1}").format(doc.name, ", ".join(extra)),
			frappe.PermissionError,
			title=_("Least privilege"),
		)


# --------------------------------------------------------------------------- chart of accounts

STRUCTURAL_FIELDS = (
	"parent_account", "is_group", "root_type", "report_type", "account_type", "account_number",
	"company", "freeze_account", "account_currency", "balance_must_be", "twob_critical",
)


def chart_authority_roles() -> set[str]:
	raw = frappe.db.get_single_value("TwoB Security Settings", "chart_authority_roles") or ""
	roles = {r.strip() for r in raw.splitlines() if r.strip()}
	return roles or {"2B Chief Accountant", "2B Chief Financial Officer", "System Manager"}


def has_chart_authority(user=None) -> bool:
	user = user or frappe.session.user
	return user == "Administrator" or bool(chart_authority_roles() & set(frappe.get_roles(user)))


def _company_default_refs(account) -> list[str]:
	fields = [
		df.fieldname
		for df in frappe.get_meta("Company").fields
		if df.fieldtype == "Link" and df.options == "Account"
	]
	row = frappe.db.get_value("Company", frappe.db.get_value("Account", account, "company"), fields, as_dict=True) or {}
	return [f for f, v in row.items() if v == account]


def account_dependencies(account) -> list[str]:
	deps = []
	bal = frappe.db.sql(
		"select coalesce(sum(debit) - sum(credit), 0) from `tabGL Entry` where account=%s and is_cancelled=0", account
	)[0][0]
	if flt(bal, 2):
		deps.append(_("non-zero balance {0}").format(flt(bal, 2)))
	refs = _company_default_refs(account)
	if refs:
		deps.append(_("company defaults: {0}").format(", ".join(refs)))
	for dt, field in (
		("Mode of Payment Account", "default_account"),
		("Party Account", "account"),
		("Party Account", "advance_account"),
		("Item Default", "income_account"),
		("Item Default", "expense_account"),
		("Asset Category Account", "fixed_asset_account"),
		("Asset Category Account", "accumulated_depreciation_account"),
		("Asset Category Account", "depreciation_expense_account"),
	):
		if frappe.db.has_column(dt, field) and frappe.db.exists(dt, {field: account}):
			deps.append(_("{0}.{1}").format(dt, field))
	if frappe.db.exists("Account", {"parent_account": account, "disabled": 0}):
		deps.append(_("active child accounts"))
	return deps


def _is_critical(doc) -> bool:
	return bool(cint(doc.get("twob_critical")) or not doc.parent_account or cint(doc.is_group) or (not doc.is_new() and _company_default_refs(doc.name)))


def validate_account(doc, method=None):
	if _skip() or frappe.flags.in_setup_wizard:
		return
	need = None
	if doc.is_new():
		if cint(doc.is_group):
			need = _("creating a group account (chart structure)")
		elif cint(doc.get("twob_critical")):
			need = _("creating a critical account")
	else:
		before = doc.get_doc_before_save()
		if before:
			changed = [f for f in STRUCTURAL_FIELDS if doc.meta.has_field(f) and str(doc.get(f) or "") != str(before.get(f) or "")]
			if changed:
				need = _("changing {0}").format(", ".join(changed))
			elif _is_critical(before) and doc.as_json() != before.as_json():
				need = _("changing a critical, root, group or company-default account")
			if not cint(before.disabled) and cint(doc.disabled):
				deps = account_dependencies(doc.name)
				if deps:
					frappe.throw(
						_("Account {0} cannot be deactivated: {1}").format(doc.name, "; ".join(deps)),
						title=_("Dependencies found"),
					)
	if need and not has_chart_authority():
		frappe.throw(
			_("Chief Accountant or Administrator authorization is required for {0}.").format(need),
			frappe.PermissionError,
			title=_("Not authorized"),
		)


def protect_account_delete(doc, method=None):
	if _skip():
		return
	if frappe.db.exists("GL Entry", {"account": doc.name}) or frappe.db.exists("Payment Ledger Entry", {"account": doc.name}):
		frappe.throw(
			_("Account {0} is used in posted transactions and cannot be deleted. Deactivate it instead.").format(doc.name),
			frappe.PermissionError,
			title=_("Not allowed"),
		)
	if _is_critical(doc) and not has_chart_authority():
		frappe.throw(_("Chief Accountant or Administrator authorization is required to delete {0}.").format(doc.name), frappe.PermissionError)


# --------------------------------------------------------------------------- stock

WAREHOUSE_FIELDS = ("set_warehouse", "set_from_warehouse", "set_target_warehouse", "from_warehouse", "to_warehouse",
                    "rejected_warehouse", "set_reserve_warehouse")
ROW_WAREHOUSE_FIELDS = ("warehouse", "s_warehouse", "t_warehouse", "target_warehouse", "from_warehouse", "rejected_warehouse")
WAREHOUSE_BOUND_ROLES = {"2B Warehouse Staff", "2B Warehouse Manager"}


def _doc_warehouses(doc) -> set[str]:
	out = {doc.get(f) for f in WAREHOUSE_FIELDS if doc.get(f)}
	for tdf in doc.meta.get_table_fields():
		for row in doc.get(tdf.fieldname) or []:
			out |= {row.get(f) for f in ROW_WAREHOUSE_FIELDS if row.get(f)}
	return out


def _allowed_values(user, doctype):
	from frappe.permissions import get_user_permissions

	return {p.get("doc") for p in get_user_permissions(user).get(doctype, [])}


def validate_stock_scope(doc, method=None):
	"""Warehouse, company and operation-type restriction for stock documents."""
	if _skip() or doc.docstatus == 2:
		return
	user = frappe.session.user
	if user == "Administrator":
		return
	roles = set(frappe.get_roles(user))

	companies = _allowed_values(user, "Company")
	if companies and doc.get("company") not in companies:
		frappe.throw(_("You are not permitted to post stock for company {0}.").format(doc.get("company")), frappe.PermissionError)

	allowed_wh = _allowed_values(user, "Warehouse")
	if roles & WAREHOUSE_BOUND_ROLES and not allowed_wh:
		frappe.throw(_("No warehouse has been assigned to you. Ask an administrator for a warehouse permission."), frappe.PermissionError)
	if allowed_wh:
		bad = sorted(w for w in _doc_warehouses(doc) if w not in allowed_wh)
		if bad:
			frappe.throw(_("You are not permitted to use warehouse(s): {0}").format(", ".join(bad)), frappe.PermissionError, title=_("Not authorized"))

	if doc.doctype == "Stock Entry":
		table = frappe.get_all("TwoB Stock Operation", filters={"parenttype": "TwoB Security Settings"}, fields=["role", "stock_entry_type"])
		restricted = {r.role for r in table}
		mine = roles & restricted
		if mine:
			allowed = {r.stock_entry_type for r in table if r.role in mine}
			if doc.stock_entry_type not in allowed:
				frappe.throw(
					_("Stock operation {0} is not permitted for your role.").format(frappe.bold(doc.stock_entry_type)),
					frappe.PermissionError,
					title=_("Not authorized"),
				)
