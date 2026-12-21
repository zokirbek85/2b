"""twob_ui: the 2B home page, the 2B ledger report and the first purchase workflow, over HTTP as real
2B users. The UI must show only what the user may read, refuse other companies on the server, add no
right, and leave every approval rule as it is (maker-checker, two levels, rejection).

Skipped on a site without twob_ui (dev.localhost has none).
"""
import pytest
from frappe_client import SITE, FrappeError
from policy_lib import (ABBR, ABBR2, COMPANY, COMPANY2, bench_execute, denied, gl, logs, purchase_invoice, reject,
                        request)
from policy_lib import approve as approve_request

HOME = "twob_ui.api.home"
YEAR = {"from_date": "2026-01-01", "to_date": "2026-12-31"}
LEDGER_ROLES = {"2B Chief Financial Officer", "2B Chief Accountant", "2B Accountant", "2B Director", "2B Auditor"}


@pytest.fixture(scope="module", autouse=True)
def installed(admin):
	if not admin.exists("Page", [["name", "=", "twob-home"]]):
		pytest.skip(f"twob_ui is not installed on {SITE}")


def home(sess, **kw):
	return sess.call(HOME, company=COMPANY, **YEAR, **kw)


def queue(sess):
	"""The whole approval queue of the person: request -> row. The home page shows its oldest six."""
	rows = [r for r in sess.call("twob_core.approvals.engine.get_my_pending_approvals") or [] if r["company"] == COMPANY]
	shown = home(sess)["approvals"]
	assert shown["count"] == len(rows)
	assert [a["request"] for a in shown["items"]] == [r["request"] for r in rows[:6]]
	return {r["request"]: r for r in rows}


def ledger(sess, company=COMPANY, **kw):
	return sess.call("frappe.desk.query_report.run", report_name="TwoB Ledger",
	                 filters={"company": company, **YEAR, **kw})


def expected(admin, company):
	"""The figures computed independently from all ledger rows of the company."""
	accounts = {a["name"]: a for a in admin.get_list("Account", [["company", "=", company], ["is_group", "=", 0]],
	                                                 ["name", "account_type", "root_type"])}
	rows = admin.get_list("GL Entry", [["company", "=", company], ["is_cancelled", "=", 0],
	                                   ["posting_date", "<=", YEAR["to_date"]]],
	                      ["account", "debit", "credit", "posting_date"])
	out = {"cash": 0.0, "receivables": 0.0, "payables": 0.0, "income": 0.0, "expense": 0.0}
	for r in rows:
		a, amount = accounts[r["account"]], r["debit"] - r["credit"]
		if a["account_type"] in ("Cash", "Bank"):
			out["cash"] += amount
		if a["account_type"] == "Receivable":
			out["receivables"] += amount
		if a["account_type"] == "Payable":
			out["payables"] -= amount
		if r["posting_date"] >= YEAR["from_date"]:
			if a["root_type"] == "Income":
				out["income"] -= amount
			if a["root_type"] == "Expense":
				out["expense"] += amount
	out["result"] = out["income"] - out["expense"]
	return out


def test_home_figures_are_the_ledger(admin, s, setup):
	h = home(s["accountant"])
	want = expected(admin, COMPANY)
	for key, value in want.items():
		fig = h["figures"][key]
		assert fig["source"], key
		if fig["status"] == "ok":
			assert abs(fig["value"] - value) < 0.01, (key, fig["value"], value)
		else:
			assert fig["status"] == "no_data" and abs(value) < 0.01, (key, fig)
	assert h["company"] == COMPANY and h["currency"] == "UZS"


def test_home_refuses_another_company_and_its_cost_center(s):
	denied(s["accountant"].call, HOME, company=COMPANY2)
	denied(s["accountant"].call, HOME, company=COMPANY, cost_center=f"Main - {ABBR2}")
	assert COMPANY2 not in home(s["accountant"])["companies"]


def test_home_without_ledger_right_shows_no_access(s):
	h = home(s["coadmin"])
	assert {f["status"] for f in h["figures"].values()} == {"no_permission"}
	assert all(f["value"] is None for f in h["figures"].values())
	assert h["recent"] == {"status": "no_permission", "items": []}


def test_ledger_report_follows_rights_and_company(s):
	rows = ledger(s["accountant"])["result"]
	data = [r for r in rows if isinstance(r, dict) and r.get("voucher_no")]
	assert data, "no posted rows in the company"
	assert abs(sum(r["debit"] for r in data) - sum(r["credit"] for r in data)) < 0.01
	accounts = {r["account"] for r in data}
	assert all(a.endswith(f" - {ABBR}") for a in accounts), accounts
	denied(ledger, s["accountant"], COMPANY2)
	denied(ledger, s["coadmin"])
	denied(ledger, s["procurement"])
	assert ledger(s["auditor"])["result"]


def test_purchase_workflow_from_invoice_to_report(admin, s, setup):
	acc, chief = s["accountant"], s["chief"]
	before = home(acc)["figures"]["payables"]["value"] or 0.0
	pi = purchase_invoice(acc, 25_000_000)
	denied(acc.submit, "Purchase Invoice", pi)
	req = request(acc, "Purchase Invoice", pi)["request"]
	for who in ("accountant", "auditor", "coadmin", "procurement"):
		denied(approve_request, s[who], req)
	assert admin.get("Purchase Invoice", pi)["docstatus"] == 0
	assert not gl(admin, pi)
	approve_request(chief, req, "requisites checked")
	assert admin.get("Purchase Invoice", pi)["docstatus"] == 1
	assert len(gl(admin, pi)) == 2
	acts = set(logs(admin, "Purchase Invoice", pi))
	assert "Requested" in acts and acts & {"Approved", "Final Approval"}, acts
	vouchers = {r.get("voucher_no") for r in ledger(acc, voucher_no=pi)["result"] if isinstance(r, dict)}
	assert pi in vouchers
	after = home(acc)["figures"]["payables"]["value"]
	assert abs(after - before - 25_000_000) < 0.01


def test_purchase_rejection_leaves_nothing_posted(admin, s):
	acc = s["accountant"]
	pi = purchase_invoice(acc, 12_000_000)
	req = request(acc, "Purchase Invoice", pi)["request"]
	reject(s["chief"], req, "contract missing")
	assert admin.get("Purchase Invoice", pi)["docstatus"] == 0
	assert not gl(admin, pi)
	denied(acc.submit, "Purchase Invoice", pi)
	assert "Rejected" in logs(admin, "Purchase Invoice", pi)


def test_two_levels_show_on_the_home_page_of_the_next_approver(admin, s):
	acc = s["accountant"]
	pi = purchase_invoice(acc, 150_000_000)
	req = request(acc, "Purchase Invoice", pi)["request"]
	assert req not in queue(s["director"])
	approve_request(s["chief"], req)
	assert admin.get("Purchase Invoice", pi)["docstatus"] == 0
	waiting = queue(s["director"])
	assert req in waiting and waiting[req]["level"] == 2
	assert req not in queue(s["chief2"])
	denied(approve_request, s["chief2"], req)
	approve_request(s["director"], req)
	assert admin.get("Purchase Invoice", pi)["docstatus"] == 1


def test_auditor_reads_but_cannot_create(s):
	assert home(s["auditor"])["figures"]["cash"]["status"] in ("ok", "no_data")
	with pytest.raises(FrappeError):
		purchase_invoice(s["auditor"], 1_000_000)


def test_twob_ui_adds_no_right(admin):
	"""The 2B rights stay exactly the reviewed policy: policy drift finds nothing with twob_ui installed."""
	page = admin.get("Page", "twob-home")
	roles = {r["role"] for r in page["roles"]}
	assert roles and all(r.startswith("2B ") for r in roles) and "2B Integration User" not in roles
	report = admin.get("Report", "TwoB Ledger")
	assert {r["role"] for r in report["roles"]} == LEDGER_ROLES
	assert report["ref_doctype"] == "GL Entry" and report["is_standard"] == "Yes"
	out = bench_execute(SITE, "twob_core.policy_drift.findings")
	assert out.strip() in ("[]", ""), out[-2000:]
