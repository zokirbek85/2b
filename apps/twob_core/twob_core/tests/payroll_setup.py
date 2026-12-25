"""Payroll master data for the local payroll tests (bench execute; dev/test sites only).

Configuration only: holiday list, payroll payable account type, salary components with accounts and
a submitted salary structure. Employees, salary structure assignments (salary changes), payroll
entries and their posting are created by the tests through the approval engine.
"""

import json

import frappe

COMPONENTS = (
	# name, abbr, type, formula, account
	("TB Basic Salary", "TBB", "Earning", "base", "Salary"),
	("TB Income Tax", "TBIT", "Deduction", "TBB * 0.12", "TB Income Tax Withheld"),
	# fixed deduction entered on a slip (not in the structure); lets tests produce a negative net pay
	("TB Salary Advance", "TBSA", "Deduction", None, "TB Employee Advances"),
)
STRUCTURE = "TB Standard Monthly"


def _account(company, abbr, name, parent_like, root_type, account_type=""):
	full = f"{name} - {abbr}"
	if not frappe.db.exists("Account", full):
		parent = frappe.db.get_value("Account", {"company": company, "is_group": 1, "account_name": parent_like}, "name")
		frappe.get_doc({"doctype": "Account", "account_name": name, "company": company, "parent_account": parent,
		                "root_type": root_type, "account_type": account_type, "is_group": 0}).insert(ignore_permissions=True)
	return full


def _named_hr_manager(company) -> str:
	"""An enabled 2B HR Manager of the company (the policy tests create hrm@policy.test before they call the fixture)."""
	managers = frappe.get_all("Has Role", filters={"role": "2B HR Manager", "parenttype": "User"}, pluck="parent")
	scoped = set(frappe.get_all("User Permission", filters={"allow": "Company", "for_value": company,
	                                                         "user": ["in", managers]}, pluck="user")) if managers else set()
	for user in sorted(scoped, key=lambda u: (u != "hrm@policy.test", u)):
		if frappe.db.get_value("User", user, "enabled"):
			return user
	frappe.throw(f"No enabled 2B HR Manager of {company}: create the named test users first (tests/policy/conftest.py)")


def ensure_payroll_masters(company="2B Test Co"):
	"""D18: Administrator may not submit business documents (Holiday List Assignment and Salary Structure are
	module HR). Called as Administrator (bench execute), the fixture therefore acts as a named 2B HR Manager of the
	company, as a person would. It never sets the install / patch / migrate flags that switch D18 off."""
	if frappe.session.user != "Administrator":
		return _ensure_payroll_masters(company)
	frappe.set_user(_named_hr_manager(company))
	try:
		return _ensure_payroll_masters(company)
	finally:
		frappe.set_user("Administrator")


def _ensure_payroll_masters(company):
	frappe.flags.twob_policy_apply = True  # configuration fixture (chart change by the console)
	abbr = frappe.db.get_value("Company", company, "abbr")
	out = {}
	hl = f"TB Holidays {company}"
	if not frappe.db.exists("Holiday List", hl):
		frappe.get_doc({"doctype": "Holiday List", "holiday_list_name": hl, "from_date": "2026-01-01",
		                "to_date": "2026-12-31", "holidays": [{"holiday_date": "2026-12-08", "description": "Constitution Day"}]}
		               ).insert(ignore_permissions=True)
	if not frappe.db.exists("Holiday List Assignment", {"applicable_for": "Company", "assigned_to": company, "docstatus": 1}):
		hla = frappe.get_doc({"doctype": "Holiday List Assignment", "applicable_for": "Company", "assigned_to": company,
		                      "holiday_list": hl, "from_date": "2026-01-01"})
		hla.insert(ignore_permissions=True)
		hla.submit()
	payable = frappe.db.get_value("Company", company, "default_payroll_payable_account") or f"Payroll Payable - {abbr}"
	frappe.db.set_value("Account", payable, "account_type", "Payable")
	frappe.db.set_value("Company", company, {"default_holiday_list": hl, "default_payroll_payable_account": payable})
	_account(company, abbr, "TB Income Tax Withheld", "Duties and Taxes", "Liability", "Tax")
	_account(company, abbr, "TB Employee Advances", "Loans and Advances (Assets)", "Asset")
	for name, sabbr, ctype, formula, acc in COMPONENTS:
		if not frappe.db.exists("Salary Component", name):
			frappe.get_doc({"doctype": "Salary Component", "salary_component": name, "salary_component_abbr": sabbr,
			                "type": ctype, "depends_on_payment_days": int(ctype == "Earning")}).insert(ignore_permissions=True)
		comp = frappe.get_doc("Salary Component", name)
		if not any(a.company == company for a in comp.accounts):
			comp.append("accounts", {"company": company, "account": f"{acc} - {abbr}"})
			comp.save(ignore_permissions=True)
	name = f"{STRUCTURE} {abbr}"
	if not frappe.db.exists("Salary Structure", name):
		ss = frappe.get_doc({
			"doctype": "Salary Structure", "name": name, "__newname": name, "company": company, "currency": "UZS",
			"payroll_frequency": "Monthly", "is_active": "Yes",
			"earnings": [{"salary_component": COMPONENTS[0][0], "abbr": COMPONENTS[0][1], "amount_based_on_formula": 1,
			              "formula": COMPONENTS[0][3]}],
			"deductions": [{"salary_component": COMPONENTS[1][0], "abbr": COMPONENTS[1][1], "amount_based_on_formula": 1,
			                "formula": COMPONENTS[1][3], "depends_on_payment_days": 0}],
		})
		ss.insert(ignore_permissions=True)
		ss.submit()
	out.update(structure=name, payable=payable, holiday_list=hl, cost_center=f"Main - {abbr}")
	frappe.flags.twob_policy_apply = False
	frappe.db.commit()
	print(json.dumps(out))
	return out
