"""Fixtures for C3 (approval invariant and permission matrix) API tests on the 2B dev site.

Creates, idempotently: a test company with ERPNext's standard chart, a supplier and a service item,
users per role, and a 3-step approval workflow on Purchase Invoice. Role permissions are left at
ERPNext defaults on purpose (Accounts User keeps Submit), so the tests prove that the twob_core
guard, not a permission tweak, enforces the approval invariant.
"""
import sys
import pathlib

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent / "lib"))
from frappe_client import Frappe, FrappeError  # noqa: E402

COMPANY, ABBR = "2B Test Co", "TBT"
PWD = "Test-Only-Pass1!"  # local dev test users only
USERS = {
	"accountant": ["Accounts User"],
	"chief": ["Accounts Manager", "Accounts User"],
	"chief2": ["Accounts Manager", "Accounts User"],
	"auditor": ["Auditor"],
	"storekeeper": ["Stock User"],
	"integration": ["Accounts User"],
}
WORKFLOW = "2B PI Approval (test)"


def ensure(f, doctype, filters, doc):
	if not f.exists(doctype, filters):
		f.insert({"doctype": doctype, **doc})


@pytest.fixture(scope="session")
def admin():
	return Frappe()


@pytest.fixture(scope="session")
def company(admin):
	if not admin.get("System Settings", "System Settings").get("setup_complete"):
		admin.call("frappe.desk.page.setup_wizard.setup_wizard.setup_complete", args={
			"language": "English", "country": "Uzbekistan", "timezone": "Asia/Tashkent", "currency": "UZS",
			"full_name": "2B Dev Admin", "email": "dev.admin@example.com", "password": "unused-local",
			"company_name": COMPANY, "company_abbr": ABBR, "chart_of_accounts": "Standard",
			"fy_start_date": "2026-01-01", "fy_end_date": "2026-12-31"})
	ensure(admin, "Supplier Group", [["name", "=", "Local"]], {"supplier_group_name": "Local"})
	ensure(admin, "Supplier", [["name", "=", "C3 Supplier"]], {"supplier_name": "C3 Supplier", "supplier_group": "Local"})
	ensure(admin, "Customer", [["name", "=", "P Customer"]], {"customer_name": "P Customer", "customer_type": "Company"})
	ensure(admin, "Item", [["name", "=", "C3-SERVICE"]], {"item_code": "C3-SERVICE", "item_name": "C3 service",
	       "item_group": "Services", "stock_uom": "Nos", "is_stock_item": 0})
	return COMPANY


@pytest.fixture(scope="session")
def users(admin, company):
	out = {}
	for u, roles in USERS.items():
		email = f"{u}@c3.test"
		if not admin.exists("User", [["name", "=", email]]):
			base = {"doctype": "User", "email": email, "first_name": u.title(), "send_welcome_email": 0,
			        "new_password": PWD, "user_type": "System User"}
			try:  # ERPNext without 2B (vanilla control site): roles are assigned directly
				admin.insert({**base, "roles": [{"role": r} for r in roles]})
			except FrappeError as e:
				# 2B site: role assignments need a dual-authorized access change (Sprint 1.2)
				if "access change" not in e.message:
					raise
				_grant_by_access_change(admin, base, roles)
		out[u] = email
	return out


def _grant_by_access_change(admin, base, roles):
	from frappe_client import SITE
	from policy_lib import BOOTSTRAP_ADMINS, DOMAIN, access_change, bench_execute

	for key in BOOTSTRAP_ADMINS:
		bench_execute(SITE, "twob_core.access.bootstrap_admin", email=f"{key}@{DOMAIN}", first_name=key, password=PWD)
	sa1, sa2 = (Frappe(user=f"{k}@{DOMAIN}", pwd=PWD) for k in BOOTSTRAP_ADMINS)
	sa1.insert(base)
	access_change(sa1, sa2, base["email"], reason="C3 test user (standard ERPNext roles, non-2B user)", add_roles=roles)


@pytest.fixture(scope="module")
def workflow(admin, users):
	for st, style in [("Draft", ""), ("Pending Approval", "Warning"), ("Approved", "Success"), ("Rejected", "Danger")]:
		ensure(admin, "Workflow State", [["name", "=", st]], {"workflow_state_name": st, "style": style})
	for a in ("Submit for Approval", "Approve", "Reject"):
		ensure(admin, "Workflow Action Master", [["name", "=", a]], {"workflow_action_name": a})
	ensure(admin, "Workflow", [["name", "=", WORKFLOW]], {
		"workflow_name": WORKFLOW, "document_type": "Purchase Invoice", "is_active": 1,
		"workflow_state_field": "workflow_state", "send_email_alert": 0,
		"states": [{"state": "Draft", "doc_status": "0", "allow_edit": "Accounts User"},
		           {"state": "Pending Approval", "doc_status": "0", "allow_edit": "Accounts Manager"},
		           {"state": "Approved", "doc_status": "1", "allow_edit": "Accounts Manager"},
		           {"state": "Rejected", "doc_status": "0", "allow_edit": "Accounts User"}],
		"transitions": [{"state": "Draft", "action": "Submit for Approval", "next_state": "Pending Approval",
		                 "allowed": "Accounts User", "allow_self_approval": 1},
		                {"state": "Pending Approval", "action": "Approve", "next_state": "Approved",
		                 "allowed": "Accounts Manager", "allow_self_approval": 0},
		                {"state": "Pending Approval", "action": "Reject", "next_state": "Rejected",
		                 "allowed": "Accounts Manager", "allow_self_approval": 0}]})
	admin.update("Workflow", WORKFLOW, {"is_active": 1})
	yield WORKFLOW
	# policy tests (tests/policy) use the 2B approval engine on Purchase Invoice without this workflow
	admin.update("Workflow", WORKFLOW, {"is_active": 0})


@pytest.fixture(scope="session")
def sessions(users):
	return {u: Frappe(user=email, pwd=PWD) for u, email in users.items()}


@pytest.fixture
def new_invoice(admin, company, workflow):
	"""Factory: draft Purchase Invoice created by the given session (default: accountant)."""
	def make(session, amount=1_000_000):
		return session.insert({"doctype": "Purchase Invoice", "company": company, "supplier": "C3 Supplier",
		                       "posting_date": "2026-12-10", "set_posting_time": 1,
		                       "items": [{"item_code": "C3-SERVICE", "qty": 1, "rate": amount}]})["name"]
	return make


def gl_rows(admin, voucher):
	return admin.get_list("GL Entry", [["voucher_no", "=", voucher], ["is_cancelled", "=", 0]], ["name"])
