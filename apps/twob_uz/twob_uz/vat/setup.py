"""VAT setup of a company: its two VAT accounts and the ERPNext templates built on them.

The setup is dual-controlled. Activation creates the templates in the same transaction, so a failure
leaves neither. Existing templates and documents are never changed; a new rate means new templates.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, flt

from twob_core import dual_control
from twob_uz.vat import SETUP
from twob_uz.vat.rules import known_rates

COUNTRY = "Uzbekistan"
SALES, PURCHASE, ITEM = "Sales Taxes and Charges Template", "Purchase Taxes and Charges Template", "Item Tax Template"
LABEL = "QQS (НДС)"  # names of master records; both local names, not translated

# what ERPNext creates for every new company in Uzbekistan; the rate has not been 20 % since 2019
OUTDATED_TITLE, OUTDATED_ACCOUNT, OUTDATED_RATE = "Uzbekistan Tax", "VAT", 20.0


# --------------------------------------------------------------------------- dual-controlled record


def setup_config(doc) -> dict:
	return {"company": doc.company, "enabled": cint(doc.enabled), "output_account": doc.output_account, "input_account": doc.input_account}


def active_setup(company: str) -> dict | None:
	"""The activated and enabled setup of a company, or None."""
	raw = frappe.db.get_value(SETUP, {"company": company}, "active_config")
	cfg = json.loads(raw) if raw else None
	return cfg if cfg and cint(cfg["enabled"]) else None


def validate(doc):
	if frappe.get_cached_value("Company", doc.company, "country") != COUNTRY:
		frappe.throw(_("VAT setup is for companies in Uzbekistan."))
	_check_account(doc, "output_account", "Liability")
	_check_account(doc, "input_account", "Asset")
	dual_control.on_validate(doc)
	before = doc.get_doc_before_save()
	if before and before.active_config:
		old, new = json.loads(before.active_config), setup_config(doc)
		if any(old[k] != new[k] for k in ("company", "output_account", "input_account")):
			frappe.throw(_("{0} has been in force; its VAT accounts can no longer change.").format(doc.name), frappe.PermissionError)


def _check_account(doc, field, root_type):
	account, label = doc.get(field), _(doc.meta.get_label(field))
	row = frappe.db.get_value("Account", account, ["company", "is_group", "account_type", "root_type", "disabled", "tax_rate", "account_currency"], as_dict=True)
	if not row or row.company != doc.company:
		frappe.throw(_("{0}: account {1} does not belong to {2}.").format(label, account, doc.company))
	if row.is_group or row.disabled or row.account_type != "Tax" or row.root_type != root_type:
		frappe.throw(_("{0}: {1} must be an active, non-group account of type Tax under {2}.").format(label, account, _(root_type)))
	if flt(row.tax_rate):  # ERPNext would use it in place of a 0 % row
		frappe.throw(_("{0}: account {1} has its own tax rate; the rate comes only from the rule version.").format(label, account))
	if row.account_currency != frappe.get_cached_value("Company", doc.company, "default_currency"):
		frappe.throw(_("{0}: account {1} must be in the company currency.").format(label, account))


def on_update(doc):
	dual_control.on_update(doc)
	if not doc.flags.twob_activate:
		return
	if cint(doc.enabled):
		install(doc.company)
	_set_templates_disabled(doc, not cint(doc.enabled))


def protect_delete(doc):
	if doc.active_config:
		frappe.throw(_("{0} has been in force; disable it (with dual control) instead of deleting.").format(doc.name), frappe.PermissionError)


def on_account_rename(doc, method=None, old=None, new=None, merge=False):
	"""Account.after_rename: the same account under a new name; keep the configuration in force pointing to it."""
	for r in frappe.get_all(SETUP, filters={"active_config": ["is", "set"]}, fields=["name", "active_config"]):
		cfg = json.loads(r.active_config)
		fields = [f for f in ("output_account", "input_account") if cfg[f] == old]
		if not fields:
			continue
		if merge:
			frappe.throw(_("Account {0} is a VAT account of {1} and cannot be merged.").format(old, cfg["company"]))
		cfg.update(dict.fromkeys(fields, new))
		frappe.db.set_value(SETUP, r.name, "active_config", dual_control._dump(cfg), update_modified=False)


# --------------------------------------------------------------------------- templates


def templates(cfg: dict, rates: list[float]) -> list[dict]:
	"""Every template a company needs, as data."""
	out = []
	for rate in rates:
		name = f"{LABEL} {rate:g}%"
		for dt, account in ((SALES, cfg["output_account"]), (PURCHASE, cfg["input_account"])):
			out.append({"doctype": dt, "title": name, "rows": [(account, rate, 0)]})
			out.append({"doctype": dt, "title": f"{name}, narx ichida (в цене)", "rows": [(account, rate, 1)]})
		out.append(_item_template(cfg, name, rate, 0))
	for dt, account in ((SALES, cfg["output_account"]), (PURCHASE, cfg["input_account"])):
		out.append({"doctype": dt, "title": f"{LABEL} 0%", "rows": [(account, 0.0, 0)]})
	out.append(_item_template(cfg, f"{LABEL} 0%", 0.0, 0))
	out.append(_item_template(cfg, f"{LABEL} ozod (освобождено)", 0.0, 1))
	return out


def _item_template(cfg, title, rate, not_applicable):
	return {"doctype": ITEM, "title": title, "rows": [(cfg[f], rate, not_applicable) for f in ("output_account", "input_account")]}


def _rows(doc) -> list[tuple]:
	if doc.doctype == ITEM:
		return [(r.tax_type, flt(r.tax_rate), cint(r.not_applicable)) for r in doc.taxes]
	return [(r.account_head, flt(r.rate), cint(r.included_in_print_rate)) for r in doc.taxes if r.charge_type == "On Net Total"]


def install(company: str):
	"""Create the missing templates. Safe to repeat; a template somebody changed stops the installation."""
	cfg = active_setup(company)
	if not cfg:
		frappe.throw(_("VAT setup of {0} is not active.").format(company))
	rates = known_rates()
	if not rates:
		frappe.throw(_("No VAT rate is in force. Activate the VAT rule version first."))
	for spec in templates(cfg, rates):
		name = frappe.db.get_value(spec["doctype"], {"title": spec["title"], "company": company})
		if not name:
			name = _insert(spec, company)
		doc = frappe.get_doc(spec["doctype"], name)
		if _rows(doc) != spec["rows"] or len(doc.taxes) != len(spec["rows"]):
			frappe.throw(_("{0} {1} differs from the VAT rules; rename or correct it first.").format(_(spec["doctype"]), name))
	disable_outdated_templates(company)
	# The item templates name both VAT accounts. With this ERPNext option on, each of them would be added
	# to an invoice, i.e. input VAT on a sale. The invoice takes its VAT row from the invoice template instead.
	frappe.db.set_single_value("Accounts Settings", "add_taxes_from_item_tax_template", 0)


def install_all():
	for company in frappe.get_all(SETUP, filters={"active_config": ["is", "set"]}, pluck="company"):
		if active_setup(company):
			install(company)


def _insert(spec, company):
	doc = frappe.new_doc(spec["doctype"])
	doc.update({"title": spec["title"], "company": company})
	for account, rate, flag in spec["rows"]:
		if spec["doctype"] == ITEM:
			doc.append("taxes", {"tax_type": account, "tax_rate": rate, "not_applicable": flag})
			continue
		row = {"charge_type": "On Net Total", "account_head": account, "rate": rate, "description": f"{LABEL} {rate:g}%",
		       "included_in_print_rate": flag, "cost_center": frappe.get_cached_value("Company", company, "cost_center")}
		if spec["doctype"] == PURCHASE:
			row.update({"category": "Total", "add_deduct_tax": "Add"})
		doc.append("taxes", row)
	return doc.insert(ignore_permissions=True).name  # authorised by the activation


def _set_templates_disabled(doc, disabled):
	accounts = [doc.output_account, doc.input_account]
	for dt, child, field in ((SALES, "Sales Taxes and Charges", "account_head"), (PURCHASE, "Purchase Taxes and Charges", "account_head"),
	                         (ITEM, "Item Tax Template Detail", "tax_type")):
		used = frappe.get_all(child, filters={"parenttype": dt, field: ["in", accounts]}, pluck="parent", distinct=True)
		for name in frappe.get_all(dt, filters={"name": ["in", used or [""]], "company": doc.company, "title": ["like", f"{LABEL} %"],
		                                        "disabled": cint(not disabled)}, pluck="name"):
			t = frappe.get_doc(dt, name)
			t.disabled = cint(disabled)
			if disabled and dt != ITEM:
				t.is_default = 0
			t.save(ignore_permissions=True)


# --------------------------------------------------------------------------- ERPNext's outdated 20 % defaults


def disable_outdated_templates(company: str):
	"""ERPNext creates 20 % templates for a new company in Uzbekistan. They are disabled, not deleted."""
	for dt in (SALES, PURCHASE, ITEM):
		for name in frappe.get_all(dt, filters={"company": company, "title": OUTDATED_TITLE, "disabled": 0}, pluck="name"):
			doc = frappe.get_doc(dt, name)
			if {r[1] for r in _rows(doc)} != {OUTDATED_RATE}:
				continue  # somebody made it their own
			doc.disabled = 1
			if dt != ITEM:
				doc.is_default = 0
			doc.save(ignore_permissions=True)


def outdated_account(company: str) -> str | None:
	return frappe.db.get_value("Account", {"company": company, "account_name": OUTDATED_ACCOUNT, "tax_rate": OUTDATED_RATE, "is_group": 0})


def on_company_update(doc, method=None):
	if doc.country == COUNTRY:
		disable_outdated_templates(doc.name)


# --------------------------------------------------------------------------- accounts


@frappe.whitelist(methods=["POST"])
def create_accounts(company: str) -> dict:
	"""Create the two VAT accounts with the caller's own rights on the chart of accounts. The NAS chart (A2)
	brings its own accounts; then they are only selected in the setup."""
	frappe.has_permission(SETUP, "create", throw=True)
	frappe.has_permission("Company", "read", doc=company, throw=True)
	out = {}
	for field, name, group in (("output_account", "VAT payable", {"root_type": "Liability", "account_type": "Tax"}),
	                           ("input_account", "VAT recoverable", {"root_type": "Asset", "account_name": "Tax Assets"})):
		out[field] = frappe.db.get_value("Account", {"company": company, "account_name": name, "is_group": 0})
		if out[field]:
			continue
		parents = frappe.get_all("Account", filters={"company": company, "is_group": 1, "disabled": 0, **group}, pluck="name")
		if len(parents) != 1:
			frappe.throw(_("The group for account {0} is not clear in this chart. Create the account by hand and select it.").format(name))
		out[field] = frappe.get_doc({"doctype": "Account", "company": company, "account_name": name, "parent_account": parents[0],
		                             "account_type": "Tax"}).insert().name
	return out
