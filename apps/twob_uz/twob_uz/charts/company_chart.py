"""The chart of a company: installed, or moved to a new version, when the record is activated.

Everything happens in the transaction of the activation, so a failure leaves nothing behind.
- First use: only in a company without ledger entries. ERPNext's own accounts are disabled, not deleted.
- New version: new accounts are added, dropped ones are disabled. Existing accounts and entries are not
  changed. A code that gets another meaning is refused, because old entries would change their meaning.
"""

import json
from contextlib import contextmanager

import frappe
from frappe import _
from frappe.model.rename_doc import get_link_fields
from frappe.utils import cint, getdate
from frappe.utils.nestedset import rebuild_tree

from twob_core import dual_control
from twob_core.guards import account_dependencies, has_chart_authority
from twob_uz.charts import COMPANY_CHART, SUBJECT, TEMPLATE
from twob_uz.charts.template import active_template
from twob_uz.frameworks import RULE_VERSION
from twob_uz.frameworks.registry import active_rows
from twob_uz.frameworks.resolver import rule_for

# ERPNext needs one root per type; the standard has no numbers for its sections
ROOTS = {
	"Asset": {"uz": "Aktivlar", "ru": "Активы", "en": "Assets"},
	"Liability": {"uz": "Majburiyatlar", "ru": "Обязательства", "en": "Liabilities"},
	"Equity": {"uz": "Xususiy kapital", "ru": "Собственный капитал", "en": "Equity"},
	"Income": {"uz": "Daromadlar", "ru": "Доходы", "en": "Income"},
	"Expense": {"uz": "Xarajatlar", "ru": "Расходы", "en": "Expenses"},
}
STRUCTURE = ("parent_code", "is_group", "nature", "root_type", "account_type", "foreign_currency")
EXPENSE_CLAIMS = "expense_claim_account"  # not a field of the company: the account of Frappe HR's expense claim types
TAX_TABLES = {"Sales Taxes and Charges", "Purchase Taxes and Charges", "Item Tax Template Detail"}


# --------------------------------------------------------------------------- dual-controlled record


def company_chart_config(doc) -> dict:
	return {"company": doc.company, "chart_template": doc.chart_template, "start_date": str(getdate(doc.start_date)),
	        "account_language": doc.account_language}


def active_chart(company: str) -> dict | None:
	raw = frappe.db.get_value(COMPANY_CHART, {"company": company}, "active_config")
	return json.loads(raw) if raw else None


def validate(doc):
	dual_control.on_validate(doc)
	new, before = company_chart_config(doc), doc.get_doc_before_save()
	old = json.loads(before.active_config) if before and before.active_config else None
	if not old or old == new:
		return
	if old["company"] != new["company"] or old["account_language"] != new["account_language"]:
		frappe.throw(_("{0} has been in force; its company and language can no longer change.").format(doc.name), frappe.PermissionError)
	if old["chart_template"] == new["chart_template"] or new["start_date"] <= old["start_date"]:
		frappe.throw(_("The chart in use can only be replaced by another version with a later start date."), frappe.PermissionError)


def on_update(doc):
	dual_control.on_update(doc)
	if not doc.flags.twob_activate:
		return
	before = doc.get_doc_before_save()
	people = {frappe.session.user, *((before.pending_changed_by if before else "") or "").split()}
	if not any(has_chart_authority(u) for u in people):
		frappe.throw(_("One of the two persons must have chart authority (Chief Accountant or Chief Financial Officer)."), frappe.PermissionError)
	install(company_chart_config(doc), json.loads(before.active_config) if before and before.active_config else None, doc)


def protect_delete(doc):
	if doc.active_config:
		frappe.throw(_("{0} has been in force and cannot be deleted.").format(doc.name), frappe.PermissionError)


@frappe.whitelist()
def preview(name: str) -> dict:
	"""What activation of the saved draft would do. Changes nothing."""
	doc = frappe.get_doc(COMPANY_CHART, name)
	doc.check_permission("read")
	frappe.has_permission("Company", "read", doc=doc.company, throw=True)
	p = make_plan(company_chart_config(doc), json.loads(doc.active_config) if doc.active_config else None)
	return {"create": len(p["create"]), "disable": len(p["disable"]), "problems": p["problems"]}


# --------------------------------------------------------------------------- plan


def ledger_rows(chart: dict) -> dict[str, dict]:
	"""Code -> row of the accounts that exist in the ledger. ERPNext has no off-balance accounts."""
	return {r["account_code"]: r for r in chart["accounts"] if r["nature"] != "Off-balance"}


def make_plan(cfg: dict, old: dict | None) -> dict:
	"""{create: [rows], disable: [account names], problems: [messages]}"""
	plan = {"create": [], "disable": [], "problems": []}
	company, problems = cfg["company"], plan["problems"]
	template = active_template(cfg["chart_template"])
	if not template or not cint(template["enabled"]):
		problems.append(_("Chart {0} is not active.").format(cfg["chart_template"]))
		return plan
	try:
		version = rule_for(company, SUBJECT, cfg["start_date"])["name"]
	except frappe.ValidationError as e:  # no framework assigned (D4), or no chart in force on that date
		frappe.clear_last_message()
		problems.append(str(e))
		return plan
	if version != template["rule_version"]:
		problems.append(_("On {0} rule version {1} is in force for {2}, not {3}.").format(cfg["start_date"], version, company, template["rule_version"]))
		return plan
	currency = active_rows(RULE_VERSION, {"name": version})[0]["rules"]["currency"]
	if currency != frappe.db.get_value("Company", company, "default_currency"):
		problems.append(_("The chart requires company currency {0}.").format(currency))
	rows = ledger_rows(template)
	if old:
		_plan_new_version(plan, company, rows, ledger_rows(active_template(old["chart_template"])))
	else:
		_plan_first_use(plan, company, rows)
	return plan


def _plan_first_use(plan, company, rows):
	problems = plan["problems"]
	for dt in ("GL Entry", "Stock Ledger Entry", "Payment Ledger Entry"):
		if frappe.db.exists(dt, {"company": company}):
			problems.append(_("{0} already has ledger entries. Move it with opening balances instead; entries are never re-coded.").format(company))
			break
	existing = frappe.get_all("Account", filters={"company": company}, fields=["name", "account_number"], order_by="lft desc")
	clash = sorted(a.name for a in existing if a.account_number and a.account_number in rows)
	if clash:
		problems.append(_("These accounts already use a code of the chart: {0}").format(", ".join(clash[:10])))
	plan["create"] = list(rows.values())
	plan["disable"] = [a.name for a in existing]
	for where in _references(company, plan["disable"], rows):
		problems.append(_("An existing account is used in {0}. Remove the reference first.").format(where))


def _default_code(rows, key) -> str | None:
	return next((code for code, r in rows.items() if r["company_default"] == key), None)


def _automatic_references(company, rows) -> dict[str, tuple[str, str]]:
	"""Rows that ERPNext and Frappe HR create by themselves for every new company: child table ->
	(old account, code that replaces it). Anything else was chosen by a person and is not touched."""
	out = {}
	names = list({_("Expense Claims", lang=lang) for lang in ("en", "uz", "ru")})  # Frappe HR names it in the creator's language
	for dt, old, key in (
		("Mode of Payment Account", frappe.db.get_value("Company", company, "default_cash_account"), "default_cash_account"),
		("Expense Claim Account", frappe.db.get_value("Account", {"company": company, "account_name": ["in", names], "is_group": 0}), EXPENSE_CLAIMS),
	):
		code = _default_code(rows, key)
		if old and code and frappe.db.table_exists(dt):
			out[dt] = (old, code)
	return out


def _references(company, accounts, rows) -> list[str]:
	"""Where accounts are used, apart from the places that the installation itself repoints."""
	out = []
	if not accounts:
		return out
	automatic = _automatic_references(company, rows)
	for f in get_link_fields("Account"):
		dt, field = f["parent"], f["fieldname"]
		if f["issingle"] or dt in ("Account", "Company") or not frappe.db.table_exists(dt) or not frappe.db.has_column(dt, field):
			continue
		meta = frappe.get_meta(dt)
		for r in frappe.get_all(dt, filters={field: ["in", accounts]}, fields=["name", field, *(["parent", "parenttype"] if meta.istable else [])]):
			if dt in automatic and r[field] == automatic[dt][0]:
				continue
			if dt in TAX_TABLES and "Template" in r.parenttype and frappe.db.get_value(r.parenttype, r.parent, "disabled"):
				continue
			out.append(f"{_(r.parenttype)} {r.parent}" if meta.istable else f"{_(dt)} {r.name}")
	return sorted(set(out))


def _plan_new_version(plan, company, rows, old_rows):
	problems = plan["problems"]
	numbers = {a.account_number: a for a in frappe.get_all("Account", filters={"company": company, "account_number": ["is", "set"]},
	                                                       fields=["name", "account_number", "is_group", "disabled", "lft", "rgt"])}
	for code, r in rows.items():
		o = old_rows.get(code)
		if not o:
			if code in numbers:  # dropped by an earlier version and now back, or created by hand
				problems.append(_("{0}: the code already exists in {1}.").format(code, company))
			plan["create"].append(r)
			continue
		changed = [f for f in STRUCTURE if o[f] != r[f]]
		if changed:
			problems.append(_("{0}: {1} changed. This needs a separate migration.").format(code, ", ".join(changed)))
		if o["official_name"] != r["official_name"] and not r["wording_only"]:
			problems.append(_("{0}: the name changed from “{1}” to “{2}”. Confirm in the chart that only the wording changed; "
			                  "a code with another meaning needs a separate migration.").format(code, o["official_name"], r["official_name"]))
	for code in sorted(set(old_rows) - set(rows), reverse=True):  # accounts before their summary account
		a = numbers.get(code)
		if not a or a.disabled:
			continue
		subtree = frappe.get_all("Account", filters={"company": company, "lft": [">=", a.lft], "rgt": ["<=", a.rgt], "disabled": 0}, pluck="name")
		left = [n for n in subtree if n != a.name and frappe.db.get_value("Account", n, "account_number") not in set(old_rows) - set(rows)]
		if left:
			problems.append(_("{0} is no longer in the chart but still has accounts: {1}").format(code, ", ".join(left[:10])))
		for why in _dependencies(a.name):
			problems.append(_("{0} is no longer in the chart but cannot be disabled: {1}").format(a.name, why))
		plan["disable"].append(a.name)


def _dependencies(account) -> list[str]:
	"""Balance and settings that still need the account; its own sub-accounts are checked by the caller."""
	return [d for d in account_dependencies(account) if d != _("active child accounts")] + [
		f"{_(dt)} {n}" for dt in ("Warehouse", "Bank Account") for n in frappe.get_all(dt, filters={"account": account}, pluck="name")]


# --------------------------------------------------------------------------- installation


@contextmanager
def _installing(company):
	"""The guards of the chart of accounts let the activated installation through, for this company only."""
	fl = frappe.local.flags
	before = (fl.ignore_root_company_validation, fl.ignore_update_nsm)
	frappe.flags.twob_chart_install = company
	fl.ignore_root_company_validation = True  # a subsidiary has its own chart record
	try:
		yield
	finally:
		frappe.flags.twob_chart_install = None
		fl.ignore_root_company_validation, fl.ignore_update_nsm = before


def install(cfg: dict, old: dict | None, doc):
	company = cfg["company"]
	frappe.db.sql("select name from `tabCompany` where name=%s for update", company)
	plan = make_plan(cfg, old)
	if plan["problems"]:
		frappe.throw("<br>".join(frappe.utils.escape_html(p) for p in plan["problems"][:20]), title=_("The chart cannot be installed"))
	rows = ledger_rows(active_template(cfg["chart_template"]))
	with _installing(company):
		_create(company, plan["create"], cfg["account_language"], first=not old)
		if not old:
			_repoint_defaults(company, rows)
		for name in plan["disable"]:
			_disable(name)
	_verify(company, rows)
	doc.add_comment("Info", _("Accounts created: {0}. Accounts disabled: {1}.").format(len(plan["create"]), len(plan["disable"])))


def _insert(**values) -> str:
	a = frappe.get_doc({"doctype": "Account", **values})
	a.flags.ignore_permissions = True  # authorised by the activation
	a.flags.ignore_mandatory = not a.parent_account
	return a.insert().name


def _create(company, rows, language, first):
	currency = frappe.db.get_value("Company", company, "default_currency")
	frappe.local.flags.ignore_update_nsm = True
	if first:
		roots = {t: _insert(company=company, account_name=names[language], is_group=1, root_type=t,
		                    report_type="Balance Sheet" if t in ("Asset", "Liability", "Equity") else "Profit and Loss")
		         for t, names in ROOTS.items()}
	else:
		roots = {r.root_type: r.name for r in frappe.get_all("Account", fields=["name", "root_type"], filters={
			"company": company, "parent_account": ["is", "not set"], "disabled": 0})}
	names = {a.account_number: a.name for a in frappe.get_all("Account", filters={"company": company, "account_number": ["is", "set"], "disabled": 0},
	                                                          fields=["name", "account_number"])}
	for r in sorted(rows, key=lambda r: (bool(r["parent_code"]), r["account_code"])):
		names[r["account_code"]] = _insert(
			company=company, account_number=r["account_code"], account_name=r[f"name_{language}"], is_group=r["is_group"],
			parent_account=names[r["parent_code"]] if r["parent_code"] else roots[r["root_type"]], root_type=r["root_type"],
			account_type=r["account_type"], account_currency=currency, twob_critical=1)
	rebuild_tree("Account")
	frappe.local.flags.ignore_update_nsm = False


def _repoint_defaults(company, rows):
	"""Company defaults come from the chart. Those the chart does not name are cleared: the accountant chooses."""
	account = lambda code: frappe.db.get_value("Account", {"company": company, "account_number": code}) if code else None  # noqa: E731
	for dt, (old, code) in _automatic_references(company, rows).items():
		frappe.db.set_value(dt, {"company": company, "default_account": old}, "default_account", account(code))
	doc = frappe.get_doc("Company", company)
	for df in doc.meta.fields:
		if df.fieldtype == "Link" and df.options == "Account":
			doc.set(df.fieldname, account(_default_code(rows, df.fieldname)))
	doc.flags.ignore_permissions = True
	doc.save()


def _disable(name):
	a = frappe.get_doc("Account", name)
	if a.disabled:
		return
	if not a.parent_account:
		# ERPNext refuses every change of a root; only the flag is set, so that the tree hides it
		a.db_set("disabled", 1)
		a.add_comment("Info", _("Disabled: replaced by the statutory chart of accounts."))
		return
	a.disabled = 1
	a.flags.ignore_permissions = True
	a.save()


def _verify(company, rows):
	found = {a.account_number: a for a in frappe.get_all("Account", fields=["account_number", "root_type", "company"], filters={
		"company": company, "disabled": 0, "account_number": ["in", list(rows)]})}
	wrong = sorted(c for c, r in rows.items() if c not in found or found[c].root_type != r["root_type"])
	if wrong:
		frappe.throw(_("The installed accounts do not match the chart: {0}").format(", ".join(wrong[:20])))
