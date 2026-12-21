"""Policy section 6: the permission matrix in force equals policy.json exactly, nothing is inherited
from ERPNext defaults, and the matrix holds functionally (positive and negative calls per role)."""
import json
import pathlib

import pytest
from policy_lib import COMPANY, denied, journal, payment, purchase_invoice

ROOT = pathlib.Path(__file__).resolve().parents[2]
POLICY = json.loads((ROOT / "apps/twob_core/twob_core/permission_policy/policy.json").read_text())
ROLES = list(POLICY["roles"])
LETTERS = {"c": "create", "r": "read", "w": "write", "s": "submit", "x": "cancel", "d": "delete", "e": "export"}
PTYPES = ["create", "read", "write", "submit", "cancel", "delete", "export", "amend", "import", "share"]


def expected():
	out = {dt: dict(v) for dt, v in POLICY["matrix"].items()}
	for dt in POLICY["support_read"]:
		for role in ROLES:
			out.setdefault(dt, {}).setdefault(role, "r")
	return out


@pytest.fixture(scope="module")
def actual(admin):
	rows = admin.get_list("Custom DocPerm", [["role", "in", ROLES]], ["parent", "role", "permlevel", "if_owner", *PTYPES], limit=0)
	std = admin.get_list("DocPerm", [["role", "in", ROLES]], ["parent", "role"], limit=0)
	return rows, std


def test_2b_roles_exist(admin):
	have = {r["name"] for r in admin.get_list("Role", [["name", "like", "2B %"]], ["name"], limit=0)}
	assert set(ROLES) <= have and len(ROLES) == 14


def test_matrix_in_force_equals_policy(admin, actual):
	rows, std = actual
	assert not std, f"2B roles must not appear in standard DocPerm: {std[:5]}"
	exp = expected()
	got = {}
	for r in rows:
		assert int(r["permlevel"] or 0) == 0 and not int(r["if_owner"] or 0)
		got.setdefault(r["parent"], {})[r["role"]] = {p for p in PTYPES if int(r.get(p) or 0)}
	drift = {}
	for dt in set(exp) | set(got):
		meta_sub = None
		for role in ROLES:
			want = {LETTERS[c] for c in exp.get(dt, {}).get(role, "")}
			have = got.get(dt, {}).get(role, set())
			if want != have:
				if meta_sub is None:
					meta_sub = bool(admin.get("DocType", dt).get("is_submittable")) if admin.exists("DocType", [["name", "=", dt]]) else False
				if not meta_sub:
					want -= {"submit", "cancel"}
				if want != have:
					drift[f"{dt} / {role}"] = {"granted_not_in_policy": sorted(have - want), "missing": sorted(want - have)}
	assert not drift, json.dumps(drift, indent=1)


def test_users_with_2b_roles_cannot_hold_standard_roles(admin, users):
	email = users["accountant"]
	user = admin.get("User", email)
	roles = [r["role"] for r in user["roles"]]
	denied(admin.update, "User", email, {"roles": [{"role": r} for r in roles] + [{"role": "Accounts Manager"}]})
	denied(admin.update, "User", email, {"roles": [{"role": r} for r in roles] + [{"role": "System Manager"}]})
	assert {r["role"] for r in admin.get("User", email)["roles"]} == set(roles)


def test_every_test_user_holds_only_2b_roles(admin, users):
	for email in users.values():
		roles = {r["role"] for r in admin.get("User", email)["roles"]}
		assert roles and all(r.startswith("2B ") for r in roles), (email, roles)


def test_auditor_is_read_only(admin, s, setup):
	pe = payment(s["accountant"], setup)
	s["auditor"].get("Payment Entry", pe)
	s["auditor"].get_list("GL Entry", [["company", "=", COMPANY]], limit=1)
	s["auditor"].get_list("TwoB Approval Log", limit=1)
	denied(payment, s["auditor"], setup)
	denied(s["auditor"].update, "Payment Entry", pe, {"remarks": "x"})
	denied(s["auditor"].call, "frappe.client.delete", doctype="Payment Entry", name=pe)
	denied(s["auditor"].submit, "Payment Entry", pe)


@pytest.mark.parametrize("who,doctype,allowed", [
	("accountant", "Journal Entry", True), ("chief", "Journal Entry", True), ("cfo", "Journal Entry", True),
	("director", "Journal Entry", False), ("sales", "Journal Entry", False), ("procurement", "Journal Entry", False),
	("wm", "Journal Entry", False), ("ws", "Journal Entry", False), ("hrm", "Journal Entry", False),
	("auditor", "Journal Entry", False), ("api", "Journal Entry", False), ("sysadmin", "Journal Entry", False),
	("coadmin", "Journal Entry", False),
	("accountant", "Payment Entry", True), ("api", "Payment Entry", True), ("sales", "Payment Entry", False),
	("procurement", "Payment Entry", False), ("wm", "Payment Entry", False), ("director", "Payment Entry", False),
	("procurement", "Purchase Invoice", True), ("sales", "Purchase Invoice", False), ("ws", "Purchase Invoice", False),
])
def test_create_rights_match_matrix(admin, s, setup, who, doctype, allowed):
	make = {"Journal Entry": lambda x: journal(x, setup), "Payment Entry": lambda x: payment(x, setup),
	        "Purchase Invoice": lambda x: purchase_invoice(x, 100_000)}[doctype]
	if allowed:
		assert make(s[who])
	else:
		denied(make, s[who])


@pytest.mark.parametrize("who", ["sysadmin", "coadmin", "hrm", "sales", "ws"])
def test_non_finance_roles_cannot_read_ledger(s, who):
	denied(s[who].get_list, "GL Entry", [["company", "=", COMPANY]])


def test_rule_configuration_is_admin_only(admin, s, setup):
	rule = {"doctype": "TwoB Approval Rule", "rule_name": "P tmp rule", "company": COMPANY, "document_type": "Purchase Invoice",
	        "enabled": 0, "min_amount": 999_000_000_000, "levels": [{"approver_role": "2B Director"}]}
	for who in ("accountant", "chief", "cfo", "director", "api"):
		denied(s[who].insert, rule)
	if not admin.exists("TwoB Approval Rule", [["name", "=", "P tmp rule"]]):
		s["coadmin"].insert(rule)
	s["coadmin"].update("TwoB Approval Rule", "P tmp rule", {"min_amount": 998_000_000_000})
	s["auditor"].get("TwoB Approval Rule", "P tmp rule")
	versions = admin.get_list("Version", [["ref_doctype", "=", "TwoB Approval Rule"], ["docname", "=", "P tmp rule"]])
	assert versions, "rule changes are versioned"


@pytest.mark.parametrize("who", ["accountant", "chief", "director", "procurement", "auditor"])
def test_buying_settings_are_read_only(s, who):
	"""Policy v1.7 (PO 2026-12-18): ERPNext's purchase invoice form reads maintain_same_rate. Every 2B role
	may read the settings; nobody changes them through a 2B role."""
	s[who].call("frappe.client.get_single_value", doctype="Buying Settings", field="maintain_same_rate")
	denied(s[who].call, "frappe.client.set_value", doctype="Buying Settings", name="Buying Settings",
	       fieldname="maintain_same_rate", value=1)
