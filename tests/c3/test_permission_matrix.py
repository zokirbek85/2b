"""C3 — permission matrix: role × financial doctype × permission type (permlevel 0) must equal the
reviewed policy file; plus hard invariants that hold whatever the policy says.

Policy file: apps/twob_core/twob_core/permission_policy/financial_matrix.json
Regenerate a snapshot for review (does not change the policy in force):
    TWOB_SNAPSHOT=1 .venv/bin/python -m pytest tests/c3/test_permission_matrix.py
then review the diff, have it approved, and commit it.
"""
import json
import os
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
POLICY = ROOT / "apps/twob_core/twob_core/permission_policy/financial_matrix.json"
DOCTYPES = ["Purchase Invoice", "Sales Invoice", "Journal Entry", "Payment Entry", "Purchase Receipt",
            "Delivery Note", "Stock Entry", "Stock Reconciliation", "Asset", "Period Closing Voucher",
            "Exchange Rate Revaluation", "Bank Transaction", "GL Entry", "Account", "Company"]
ROLES = ["Accounts User", "Accounts Manager", "Auditor", "Stock User", "Stock Manager", "Purchase User",
         "Sales User", "Manufacturing User", "Employee"]
PTYPES = ["read", "write", "create", "submit", "cancel", "amend", "delete"]
POSTING = ["submit", "cancel", "amend", "delete"]
LEDGER_DOCS = ["Purchase Invoice", "Sales Invoice", "Journal Entry", "Payment Entry", "Period Closing Voucher",
               "Exchange Rate Revaluation"]


def actual_matrix(admin):
	m = {}
	for dt in DOCTYPES:
		rows = [r for r in admin.call("frappe.core.page.permission_manager.permission_manager.get_permissions",
		                              doctype=dt) if int(r.get("permlevel") or 0) == 0]
		m[dt] = {}
		for role in ROLES:
			granted = {p for r in rows if r["role"] == role for p in PTYPES if r.get(p)}
			if granted:
				m[dt][role] = sorted(granted)
	return m


@pytest.fixture(scope="module")
def matrix(admin, company):
	return actual_matrix(admin)


def test_matrix_matches_reviewed_policy(matrix):
	if os.environ.get("TWOB_SNAPSHOT") or not POLICY.exists():
		POLICY.parent.mkdir(parents=True, exist_ok=True)
		snap = POLICY.with_suffix(".snapshot.json")
		snap.write_text(json.dumps(matrix, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
		pytest.skip(f"snapshot written to {snap.relative_to(ROOT)}: review, approve, then save as {POLICY.name}")
	policy = json.loads(POLICY.read_text())
	drift = {}
	for dt in DOCTYPES:
		for role in ROLES:
			a, p = set(matrix.get(dt, {}).get(role, [])), set(policy.get(dt, {}).get(role, []))
			if a != p:
				drift[f"{dt} / {role}"] = {"granted_not_in_policy": sorted(a - p), "in_policy_not_granted": sorted(p - a)}
	assert not drift, json.dumps(drift, indent=1)


@pytest.mark.parametrize("dt", DOCTYPES)
def test_auditor_is_read_only(matrix, dt):
	assert set(matrix.get(dt, {}).get("Auditor", [])) <= {"read"}


@pytest.mark.parametrize("dt", LEDGER_DOCS)
def test_non_finance_roles_cannot_post_ledger_documents(matrix, dt):
	for role in ("Stock User", "Purchase User", "Sales User", "Manufacturing User", "Employee", "Auditor"):
		assert not set(matrix.get(dt, {}).get(role, [])) & set(POSTING), f"{role} can post {dt}"


def test_nobody_edits_gl_entries(matrix):
	for role, perms in matrix.get("GL Entry", {}).items():
		assert not set(perms) & {"write", "create", "delete", "submit", "cancel", "amend"}, f"{role}: {perms}"
