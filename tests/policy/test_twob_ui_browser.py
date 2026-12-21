"""twob_ui in the browser: after sign-in the 2B home page opens; the 14 module pages open and say
what works and what is not built; a purchase invoice goes from draft to the ledger report through the
approval panel. Screenshots to $TWOB_UI_EVIDENCE (default tests/.artifacts/ui/, git-ignored).

Skipped on a site without twob_ui.
"""
import os
import pathlib
import re

import pytest
from frappe_client import SITE
from policy_lib import COMPANY, PWD, docstatus

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

BASE = f"http://{SITE}:8092"
SHOTS = pathlib.Path(os.environ.get("TWOB_UI_EVIDENCE") or pathlib.Path(__file__).resolve().parents[1] / ".artifacts" / "ui")
MODULES = ["twob-buying", "twob-selling", "twob-bank-and-cash", "twob-stock", "twob-manufacturing", "twob-accounting",
           "twob-fixed-assets", "twob-payroll", "twob-taxes", "twob-reports", "twob-approvals", "twob-company-and-users",
           "twob-settings"]


@pytest.fixture(scope="module", autouse=True)
def installed(admin):
	if not admin.exists("Page", [["name", "=", "twob-home"]]):
		pytest.skip(f"twob_ui is not installed on {SITE}")


@pytest.fixture(scope="module")
def browser():
	with sync_api.sync_playwright() as p:
		b = p.chromium.launch()
		yield b
		b.close()


class Desk:
	def __init__(self, browser, user, width=1400):
		self.ctx = browser.new_context(viewport={"width": width, "height": 900}, locale="en-US")
		self.page = self.ctx.new_page()
		self.page.goto(f"{BASE}/login")
		self.page.fill("#login_email", user)
		self.page.fill("#login_password", PWD)
		self.page.press("#login_password", "Enter")
		self.page.wait_for_url(re.compile(r"/desk"), timeout=30000)

	def shot(self, name):
		SHOTS.mkdir(parents=True, exist_ok=True)
		self.page.screenshot(path=str(SHOTS / f"{name}.png"), full_page=True)

	def menu(self, item):
		self.page.get_by_role("button", name="Approval", exact=True).first.click()
		self.page.get_by_role("menuitem", name=item, exact=True).click()

	def prompt(self, text):
		dlg = self.page.get_by_role("dialog")
		dlg.locator("textarea:visible").first.fill(text)
		dlg.locator(".btn-modal-primary:visible").click()
		self.page.wait_for_timeout(2000)

	def open(self, doctype, name):
		self.page.goto(f"{BASE}/desk/{doctype.lower().replace(' ', '-')}/{name}")
		self.page.wait_for_function("n => window.cur_frm && cur_frm.docname === n && cur_frm.doc", arg=name, timeout=30000)
		self.page.wait_for_timeout(1200)

	def close(self):
		self.ctx.close()


def test_sign_in_opens_the_2b_home_page(browser, s):
	d = Desk(browser, s["accountant"].user)
	assert "/desk/twob-home" in d.page.url
	expect(d.page.locator(".twob-company-name")).to_have_text(COMPANY, timeout=15000)
	expect(d.page.locator(".twob-figure")).to_have_count(7)
	d.shot("ui-01-home-accountant")
	d.close()
	d = Desk(browser, s["coadmin"].user)
	expect(d.page.locator(".twob-figure").first).to_contain_text("No access", timeout=15000)
	d.shot("ui-02-home-company-administrator-no-ledger-access")
	d.close()


def test_every_module_page_opens_with_its_status(browser, s):
	d = Desk(browser, s["chief"].user)
	for route in MODULES:
		d.page.goto(f"{BASE}/desk/{route}")
		expect(d.page.locator(".twob-status")).to_be_visible(timeout=15000)
	d.shot("ui-03-module-settings-chief")
	d.close()


def test_purchase_invoice_in_the_browser(admin, s, browser):
	acc_s = s["accountant"]
	pi = acc_s.insert({"doctype": "Purchase Invoice", "company": COMPANY, "supplier": "C3 Supplier",
	                   "posting_date": "2026-12-10", "set_posting_time": 1,
	                   "items": [{"item_code": "C3-SERVICE", "qty": 1, "rate": 30_000_000}]})["name"]
	acc = Desk(browser, acc_s.user)
	acc.open("Purchase Invoice", pi)
	expect(acc.page.get_by_text(re.compile("Requisites missing")).first).to_be_visible(timeout=15000)
	acc.shot("ui-04-purchase-invoice-requisites-warning")
	acc_s.update("Purchase Invoice", pi, {"bill_no": f"UI-{pi}", "bill_date": "2026-12-10"})
	acc.open("Purchase Invoice", pi)
	acc.menu("Send for approval")
	expect(acc.page.get_by_text(re.compile(r"Approval: Pending \(level 1/1\)")).first).to_be_visible(timeout=15000)
	acc.shot("ui-05-sent-for-approval")
	acc.close()

	chief = Desk(browser, s["chief"].user)
	# the card lists the oldest requests; with a longer queue the person goes on to the full list
	card = chief.page.locator(".twob-card").first
	expect(card).to_contain_text("Purchase Invoice", timeout=15000)
	chief.shot("ui-06-chief-home-waiting")
	if pi not in card.inner_text():
		card.get_by_text(re.compile(r"^All \d+$")).click()
		expect(chief.page.get_by_text(pi).first).to_be_visible(timeout=20000)
	chief.open("Purchase Invoice", pi)
	chief.menu("Approve")
	chief.prompt("requisites checked")
	assert docstatus(admin, "Purchase Invoice", pi) == 1
	chief.page.goto(f"{BASE}/desk/query-report/TwoB Ledger?company={COMPANY}&from_date=2026-12-01&to_date=2026-12-31&voucher_no={pi}")
	expect(chief.page.get_by_text(pi).first).to_be_visible(timeout=20000)
	chief.shot("ui-07-ledger-report-shows-the-posting")
	chief.close()


def test_home_page_on_a_phone(browser, s):
	d = Desk(browser, s["director"].user, width=390)
	expect(d.page.locator(".twob-figure")).to_have_count(7, timeout=15000)
	d.shot("ui-08-home-director-phone")
	d.close()
