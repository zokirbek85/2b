"""C2 over HTTP: trial balance (ОСВ), account card, correspondence sheet (шахматка) on documents posted and
cancelled through the approval engine, as real 2B users. The arithmetic of single cases is tested in
apps/twob_uz/twob_uz/tests/test_ledger_reports.py.
"""
from collections import defaultdict
from decimal import Decimal

import pytest
from frappe_client import SITE
from policy_lib import ABBR, ABBR2, COMPANY, COMPANY2, approve, bench_execute, denied, journal, purchase_invoice, request

OSV, CARD, SHEET, CELL = "TwoB Trial Balance", "TwoB Account Card", "TwoB Correspondence Sheet", "TwoB Correspondence Entries"
NOV = {"from_date": "2026-11-01", "to_date": "2026-11-30"}
DEC = {"from_date": "2026-12-01", "to_date": "2026-12-31"}
YEAR = {"from_date": "2026-01-01", "to_date": "2026-12-31"}
READERS = ("accountant", "chief", "cfo", "director", "auditor")
OTHERS = ("coadmin", "procurement", "sales", "wm", "ws", "hrm", "hrs", "api", "sysadmin")
D = lambda v: Decimal(str(v or 0)).quantize(Decimal("0.01"))  # noqa: E731


def run(sess, report, period=YEAR, company=COMPANY, **kw):
	return sess.call("frappe.desk.query_report.run", report_name=report, filters={"company": company, **period, **kw})


def rows(sess, report, period=YEAR, **kw):
	return [r for r in run(sess, report, period, **kw)["result"] if isinstance(r, dict)]


def osv(sess, period=YEAR, **kw):
	data = rows(sess, OSV, period, **kw)
	return ({r["account"]: r for r in data if not r.get("is_group") and not r.get("is_total") and not r.get("is_party")},
	        next((r for r in data if r.get("is_total")), None))


def turnover(sess, period, account):
	r = osv(sess, period)[0].get(account, {})
	return D(r.get("debit")), D(r.get("credit"))


@pytest.fixture(scope="module")
def posted(s, setup):
	"""Real documents: invoice, journal entries, one cancelled this month, one of November cancelled today."""
	acc = s["accountant"]

	def approved(doctype, name, purpose="Submit", reason=None):
		r = request(acc, doctype, name, purpose, reason)
		for who in ("chief", "cfo")[: r["levels"]]:
			approve(s[who], r["request"])
		return name

	out = {"november_before": osv(acc, NOV)[0], "december_before": turnover(acc, DEC, setup["expense"])}
	out["invoice"] = approved("Purchase Invoice", purchase_invoice(acc, 21_000_000))
	out["kept"] = approved("Journal Entry", journal(acc, setup, 1_111_111))
	out["same_month"] = approved("Journal Entry", journal(acc, setup, 2_222_222))
	out["november"] = approved("Journal Entry", journal(acc, setup, 3_333_333, posting_date="2026-11-10"))
	out["november_posted"] = osv(acc, NOV)[0]
	for k in ("same_month", "november"):
		approved("Journal Entry", out[k], "Cancel", "C2 test")
	return out


def test_reports_agree_with_each_other_and_with_the_ledger(admin, s, posted):
	"""Control sums on the whole ledger of the site, and against figures computed here from the raw rows."""
	acc = s["accountant"]
	raw = admin.get_list("GL Entry", [["company", "=", COMPANY], ["is_cancelled", "=", 0], ["posting_date", "<=", YEAR["to_date"]]],
	                     ["account", "debit", "credit", "posting_date"], limit=0)
	for period in (NOV, DEC, YEAR):
		accounts, total = osv(acc, period)
		assert D(total["opening_debit"]) == D(total["opening_credit"])
		assert D(total["debit"]) == D(total["credit"])
		assert D(total["closing_debit"]) == D(total["closing_credit"])
		opening, closing = defaultdict(Decimal), defaultdict(Decimal)
		for g in raw:
			if g["posting_date"] < period["from_date"]:
				opening[g["account"]] += D(g["debit"]) - D(g["credit"])
			if g["posting_date"] <= period["to_date"]:
				closing[g["account"]] += D(g["debit"]) - D(g["credit"])
		for name in {*opening, *closing}:
			r = accounts.get(name, {})
			assert D(r.get("opening_debit")) - D(r.get("opening_credit")) == opening[name], (period, name)
			assert D(r.get("closing_debit")) - D(r.get("closing_credit")) == closing[name], (period, name)
		sheet = run(acc, SHEET, period)
		field = {c["credit_account"]: c["fieldname"] for c in sheet["columns"] if c.get("credit_account")}
		body = {r["account"]: r for r in sheet["result"] if r.get("account")}
		bottom = next(r for r in sheet["result"] if r.get("is_total"))
		assert D(bottom["total"]) == D(total["debit"])
		for name, r in accounts.items():
			assert D(body.get(name, {}).get("total")) == D(r["debit"]), (period, name)
			assert D(bottom.get(field.get(name))) == D(r["credit"]), (period, name)
			last = rows(acc, CARD, period, account=name)[-1]
			assert (D(last["debit"]), D(last["credit"])) == (D(r["debit"]), D(r["credit"])), (period, name)
			assert D(last["balance"]) == abs(closing[name]), (period, name)


def test_a_cell_opens_to_its_documents(s, setup, posted):
	acc = s["accountant"]
	sheet = run(acc, SHEET, DEC)
	field = next(c["fieldname"] for c in sheet["columns"] if c.get("credit_account") == setup["cash"])
	cell = next(r for r in sheet["result"] if r.get("account") == setup["expense"])[field]
	lines = rows(acc, CELL, DEC, debit_account=setup["expense"], credit_account=setup["cash"])
	assert D(lines[-1]["amount"]) == D(cell)
	numbers = {r.get("voucher_no") for r in lines}
	assert posted["kept"] in numbers and posted["same_month"] not in numbers


def test_cancellation_through_approval_does_not_inflate_the_turnover(admin, s, setup, posted):
	acc, expense = s["accountant"], setup["expense"]
	assert len(admin.get_list("GL Entry", [["voucher_no", "=", posted["same_month"]], ["is_cancelled", "=", 0]], ["name"], limit=0)) == 4
	# November stays as it was before the cancellation of December
	november = osv(acc, NOV)[0]
	assert november == posted["november_posted"]
	was = posted["november_before"].get(expense, {})
	assert D(november[expense]["debit"]) - D(was.get("debit")) == 3_333_333
	# December: the kept entry on the debit (the invoice books to another account); the reversal of November on the credit
	dr, cr = turnover(acc, DEC, expense)
	assert dr - posted["december_before"][0] == 1_111_111
	assert cr - posted["december_before"][1] == 3_333_333
	card = {r.get("voucher_no"): r for r in rows(acc, CARD, DEC, account=expense)}
	assert posted["same_month"] not in card and card[posted["november"]]["state"]
	shown = [r for r in rows(acc, CARD, DEC, account=expense, show_cancelled=1) if r.get("voucher_no") == posted["same_month"]]
	assert len(shown) == 2 and all(r["is_off"] for r in shown)


def test_card_rows_name_the_document_and_the_other_account(s, setup, posted):
	r = next(r for r in rows(s["accountant"], CARD, DEC, account=setup["expense"]) if r.get("voucher_no") == posted["kept"])
	assert r["voucher_type"] == "Journal Entry" and r["against"] and r["against"] != "Not determined"
	assert D(r["debit"]) == 1_111_111


def test_invoice_in_the_card_of_the_supplier_account(s, setup, posted):
	payable = next(r["account"] for r in osv(s["accountant"], DEC, party_type="Supplier", party="C3 Supplier")[0].values() if D(r["credit"]))
	r = next(r for r in rows(s["accountant"], CARD, DEC, account=payable) if r.get("voucher_no") == posted["invoice"])
	assert r["voucher_type"] == "Purchase Invoice" and r["party"] == "C3 Supplier" and D(r["credit"]) == 21_000_000 and r["against"]


@pytest.mark.parametrize("who", READERS)
def test_accounting_roles_read_all_reports(s, setup, posted, who):
	want = osv(s["accountant"], DEC)[1]
	assert osv(s[who], DEC)[1] == want
	assert rows(s[who], CARD, DEC, account=setup["cash"])
	assert rows(s[who], SHEET, DEC)[-1]["total"] == want["debit"]
	assert rows(s[who], CELL, DEC, debit_account=setup["expense"], credit_account=setup["cash"])


@pytest.mark.parametrize("who", OTHERS)
def test_other_roles_are_refused_by_the_server(s, setup, who):
	denied(run, s[who], OSV, DEC)
	denied(run, s[who], CARD, DEC, account=setup["cash"])
	denied(run, s[who], SHEET, DEC)
	denied(run, s[who], CELL, DEC, debit_account=setup["expense"], credit_account=setup["cash"])


def test_companies_are_isolated(s, setup, posted):
	acc, other = s["accountant"], s["accountant_tb2"]
	foreign = f"Cash - {ABBR2}"
	for report, extra in ((OSV, {}), (CARD, {"account": foreign}), (SHEET, {}), (CELL, {"debit_account": foreign})):
		denied(run, acc, report, DEC, company=COMPANY2, **extra)
	denied(run, acc, CARD, DEC, account=foreign)  # own company, account of the other one
	denied(run, acc, CELL, DEC, debit_account=foreign)
	denied(run, acc, OSV, DEC, cost_center=f"Main - {ABBR2}")
	denied(run, other, OSV, DEC)
	denied(run, other, CARD, DEC, account=setup["cash"])
	names = set(osv(other, YEAR, company=COMPANY2)[0])
	assert all(n.endswith(f" - {ABBR2}") for n in names), names
	assert all(n.endswith(f" - {ABBR}") for n in osv(acc, YEAR)[0])


def test_no_right_is_added_and_erpnext_reports_stay_closed(admin, s):
	for name in (OSV, CARD, SHEET, CELL):
		report = admin.get("Report", name)
		assert {r["role"] for r in report["roles"]} == {"2B Chief Financial Officer", "2B Chief Accountant", "2B Accountant", "2B Director", "2B Auditor"}
		assert report["ref_doctype"] == "GL Entry" and report["is_standard"] == "Yes"
	for who in READERS:
		for name in ("General Ledger", "Trial Balance"):
			denied(run, s[who], name, DEC)
	out = bench_execute(SITE, "twob_core.policy_drift.findings")
	assert out.strip() in ("[]", ""), out[-2000:]
