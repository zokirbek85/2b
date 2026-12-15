"""Fixtures for the Sprint 1.1 approval & permission policy tests (API level, dev site).

Every test user holds only 2B roles (no ERPNext standard role), plus User Permissions for its
company and, for stock users, its warehouses. Data is created idempotently as Administrator.
Reference approval rules come from twob_core.setup.demo (configuration data, editable in Desk).
"""
import pytest

from frappe_client import SITE, Frappe
from policy_lib import (ABBR, ABBR2, BOOTSTRAP_ADMINS, COMPANY, COMPANY2, COMPANY3, DOMAIN, PWD, USERS,  # noqa: F401
                        access_change, activate, bench_execute, ensure, ensure_rule, one, own_password)


@pytest.fixture(scope="session")
def admin():
	return Frappe()


@pytest.fixture(scope="session")
def setup(admin):
	"""Master data + reference rules for both companies; returns a dict of names."""
	assert admin.get("System Settings", "System Settings").get("setup_complete"), "run tests/c3 first or complete setup"
	# C3 module's PI workflow must not be active while policy tests run
	for wf in admin.get_list("Workflow", [["document_type", "=", "Purchase Invoice"], ["is_active", "=", 1]]):
		admin.update("Workflow", wf["name"], {"is_active": 0})
	if not admin.exists("Company", [["name", "=", COMPANY2]]):
		admin.insert({"doctype": "Company", "company_name": COMPANY2, "abbr": ABBR2, "default_currency": "UZS",
		              "country": "Uzbekistan", "create_chart_of_accounts_based_on": "Standard Template",
		              "chart_of_accounts": "Standard"})
	if not admin.exists("Company", [["name", "=", COMPANY3]]):
		bench_execute(SITE, "twob_uz.tests.chart_company.reset")
	ensure(admin, "Supplier Group", [["name", "=", "Local"]], {"supplier_group_name": "Local"})
	ensure(admin, "Supplier", [["name", "=", "C3 Supplier"]], {"supplier_name": "C3 Supplier", "supplier_group": "Local"})
	ensure(admin, "Customer", [["name", "=", "P Customer"]], {"customer_name": "P Customer", "customer_type": "Company"})
	ensure(admin, "Item", [["name", "=", "C3-SERVICE"]], {"item_code": "C3-SERVICE", "item_name": "C3 service",
	       "item_group": "Services", "stock_uom": "Nos", "is_stock_item": 0})
	ensure(admin, "Item", [["name", "=", "P-STOCK"]], {"item_code": "P-STOCK", "item_name": "Policy stock item",
	       "item_group": "Products", "stock_uom": "Nos", "is_stock_item": 1, "valuation_rate": 10000})
	ensure(admin, "Cost Center", [["name", "=", f"Unit B - {ABBR}"]], {"cost_center_name": "Unit B", "company": COMPANY,
	       "parent_cost_center": f"{COMPANY} - {ABBR}", "is_group": 0})
	acc = lambda flt: one(admin, "Account", [["company", "=", COMPANY], ["is_group", "=", 0], *flt])  # noqa: E731
	names = {
		"cash": acc([["account_type", "=", "Cash"]]),
		"expense": acc([["root_type", "=", "Expense"], ["account_type", "=", ""]]),
		"fixed_asset": acc([["account_type", "=", "Fixed Asset"]]),
		"acc_dep": acc([["account_type", "=", "Accumulated Depreciation"]]),
		"dep_exp": acc([["account_type", "=", "Depreciation"]]),
		"cc": f"Main - {ABBR}", "cc_b": f"Unit B - {ABBR}",
		"stores": f"Stores - {ABBR}", "wip": f"Work In Progress - {ABBR}", "fg": f"Finished Goods - {ABBR}",
	}
	names["cash2"] = one(admin, "Account", [["company", "=", COMPANY2], ["is_group", "=", 0], ["account_type", "=", "Cash"]])
	ensure(admin, "Asset Category", [["name", "=", "P Equipment"]], {"asset_category_name": "P Equipment",
	       "accounts": [{"company_name": COMPANY, "fixed_asset_account": names["fixed_asset"],
	                     "accumulated_depreciation_account": names["acc_dep"], "depreciation_expense_account": names["dep_exp"]}]})
	ensure(admin, "Item", [["name", "=", "P-ASSET"]], {"item_code": "P-ASSET", "item_name": "Policy asset", "item_group": "Products",
	       "stock_uom": "Nos", "is_stock_item": 0, "is_fixed_asset": 1, "asset_category": "P Equipment"})
	ensure(admin, "Location", [["name", "=", "HQ"]], {"location_name": "HQ"})
	# reference rules (configuration) for company 1, a different policy for company 2
	assert admin.exists("TwoB Approval Rule", [["name", "=", f"{ABBR} PE pay"]]), (
		"install reference rules first: bench --site dev.localhost execute twob_core.setup.demo.install_reference_rules "
		"--kwargs \"{'company': '2B Test Co'}\"")
	return names


@pytest.fixture(scope="session", autouse=True)
def rules(setup, s):
	"""Test-specific rules, created by the company administrator and activated by a second person."""
	for spec in (
		{"rule_name": "TB2 PI", "company": COMPANY2, "document_type": "Purchase Invoice", "min_amount": 1_000_000,
		 "levels": [{"approver_role": "2B Director"}]},
		{"rule_name": "TBT PI unit B", "company": COMPANY, "document_type": "Purchase Invoice", "cost_center": setup["cc_b"],
		 "min_amount": 1_000_000, "levels": [{"approver_role": "2B Director"}]},
		{"rule_name": "TBT PI manual post", "company": COMPANY, "document_type": "Purchase Invoice", "priority": 50,
		 "min_amount": 0, "condition": "doc.bill_no and doc.bill_no.startswith('MANUAL')", "submit_on_final_approval": 0,
		 "levels": [{"approver_role": "2B Chief Accountant"}]},
	):
		creator = s["coadmin"] if spec["company"] == COMPANY else s["sysadmin2"]
		ensure_rule(creator, s["sysadmin"], spec)
	return True


@pytest.fixture(scope="session")
def users(admin, setup):
	"""Bootstrap two administrators from the console; grant everything else by dual authorization."""
	for key in BOOTSTRAP_ADMINS:
		bench_execute(SITE, "twob_core.access.bootstrap_admin", email=f"{key}@{DOMAIN}", first_name=key, password=PWD)
	sa1, sa2 = Frappe(user=f"sysadmin@{DOMAIN}", pwd=PWD), Frappe(user=f"sysadmin2@{DOMAIN}", pwd=PWD)
	# New site: the limits per stock operation wait for the activation by a second person (G49).
	settings = admin.get("TwoB Security Settings", "TwoB Security Settings")
	if settings["activation_status"] != "Active" and settings["pending_changed_by"] == settings["activated_by"] == "Administrator":
		activate(sa1, "TwoB Security Settings", "TwoB Security Settings")
	out = {}
	for key, (roles, perms) in USERS.items():
		email = f"{key}@{DOMAIN}"
		out[key] = email
		if key in BOOTSTRAP_ADMINS:
			continue
		if not sa1.exists("User", [["name", "=", email]]):
			sa1.insert({"doctype": "User", "email": email, "first_name": key, "send_welcome_email": 0,
			            "new_password": PWD, "user_type": "System User"})
		have = {r["role"] for r in admin.get("User", email)["roles"]}
		have_perms = {(p["allow"], p["for_value"]) for p in admin.get_list("User Permission", [["user", "=", email]],
		                                                                    ["allow", "for_value"], limit=0)}
		add_roles = [r for r in roles if r not in have]
		add_perms = [{"allow": a, "for_value": v} for a, vs in perms.items() for v in vs if (a, v) not in have_perms]
		if add_roles or add_perms:
			access_change(sa1, sa2, email, reason="test user setup", add_roles=add_roles, add_permissions=add_perms)
			if add_roles and not have - {"Desk User", "All", "Guest"}:
				own_password(email)  # the password of the creator ends with the first role (G45)
	return out


@pytest.fixture(scope="session")
def s(users):
	"""Logged-in sessions by user key."""
	cache = {}

	class Sessions(dict):
		def __missing__(self, key):
			cache[key] = Frappe(user=users[key], pwd=PWD)
			self[key] = cache[key]
			return cache[key]

	return Sessions()


