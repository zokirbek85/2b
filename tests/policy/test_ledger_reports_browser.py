"""C2 in the browser: from the trial balance to the account card to the document, and from a cell of the
correspondence sheet to its documents. Screenshots to $TWOB_UI_EVIDENCE (default tests/.artifacts/ui/).
"""
import re

import pytest
from policy_lib import COMPANY, approve, journal, request
from test_twob_ui_browser import BASE, Desk, browser, expect  # noqa: F401  (browser is a fixture)

PERIOD = "from_date=2026-12-01&to_date=2026-12-31"


@pytest.fixture(scope="module")
def entry(s, setup):
	je = journal(s["accountant"], setup, 4_567_890)
	r = request(s["accountant"], "Journal Entry", je)
	for who in ("chief", "cfo")[: r["levels"]]:
		approve(s[who], r["request"])
	return je


def report(d, name, extra=""):
	d.page.goto(f"{BASE}/desk/query-report/{name}?company={COMPANY}&{PERIOD}{extra}")
	expect(d.page.locator(".dt-row[data-row-index]").first).to_be_visible(timeout=30000)
	d.page.wait_for_timeout(800)


def test_trial_balance_to_card_to_document(browser, s, setup, entry):  # noqa: F811
	d = Desk(browser, s["chief"].user)
	report(d, "TwoB Trial Balance")
	summary = d.page.locator(".report-summary")
	expect(summary).to_contain_text(re.compile("debit = credit", re.I))
	assert "difference" not in summary.inner_text().lower()
	assert d.page.evaluate("frappe.app.sidebar.current_module") == "TwoB Accounting"  # the 2B menu, not a technical one
	d.shot("c2-01-trial-balance")
	report(d, "TwoB Trial Balance", f"&from_account={setup['cash']}&to_account={setup['cash']}&show_groups=0")
	d.page.locator(".dt-cell a", has_text=setup["cash"]).first.click()
	d.page.wait_for_url(re.compile("Account(%20|\\+| )Card"), timeout=20000)
	expect(d.page.locator(".dt-scrollable")).to_contain_text("Opening balance", timeout=30000)
	d.page.wait_for_timeout(800)
	assert d.page.evaluate("frappe.query_report.get_filter_value('account')") == setup["cash"]
	assert d.page.evaluate("frappe.query_report.data.some(r => r.voucher_no === '%s')" % entry)
	d.shot("c2-02-account-card")
	d.close()


def test_sheet_cell_to_documents(browser, s, setup, entry):  # noqa: F811
	d = Desk(browser, s["chief"].user)
	report(d, "TwoB Correspondence Sheet", f"&account={setup['expense']}")
	d.shot("c2-03-correspondence-sheet")
	link = d.page.locator('.dt-cell a[href*="Correspondence%20Entries"][href*="credit_account=Cash"]').first
	link.click()
	d.page.wait_for_url(re.compile("Correspondence(%20|\\+| )Entries"), timeout=20000)
	expect(d.page.locator(".dt-scrollable")).to_contain_text("Journal Entry", timeout=30000)
	d.page.wait_for_timeout(800)
	assert d.page.evaluate("frappe.query_report.data.some(r => r.voucher_no === '%s')" % entry)
	assert d.page.evaluate("frappe.app.sidebar.current_module") == "TwoB Accounting"
	d.shot("c2-04-cell-documents")
	# Frappe 16 opens the document of a report row in a panel beside the report
	d.page.locator('.dt-cell a[data-doctype="Journal Entry"]').first.click()
	expect(d.page.get_by_text("Accounting Entries")).to_be_visible(timeout=20000)
	d.page.wait_for_timeout(800)
	d.shot("c2-04b-document-beside-the-report")
	d.close()


def test_company_administrator_gets_no_figures(browser, s):  # noqa: F811
	d = Desk(browser, s["coadmin"].user)
	d.page.goto(f"{BASE}/desk/query-report/TwoB Trial Balance?company={COMPANY}&{PERIOD}")
	d.page.wait_for_timeout(4000)
	assert d.page.locator(".dt-row[data-row-index]").count() == 0
	d.shot("c2-05-company-administrator-refused")
	d.close()
