"""Browser verification of the approval panel (Sprint 1.2, security gap 5).

Drives the real Desk UI in headless Chromium as different users: send for approval, approve,
request cancellation with a mandatory reason, reject, and create a corrected copy. Screenshots are
saved to $TWOB_UI_EVIDENCE (default tests/.artifacts/ui/, git-ignored). The panel is convenience only; enforcement is tested at API level.
"""
import os
import pathlib
import re

import pytest
from frappe_client import SITE
from policy_lib import PWD, approve, docstatus, payment, request

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

BASE = f"http://{SITE}:8092"  # *.localhost resolves to 127.0.0.1 in Chromium
# Screenshots go to a git-ignored folder unless an evidence folder is named explicitly, so a test run
# never overwrites committed evidence of an earlier sprint.
SHOTS = pathlib.Path(os.environ.get("TWOB_UI_EVIDENCE") or pathlib.Path(__file__).resolve().parents[1] / ".artifacts" / "ui")


@pytest.fixture(scope="module")
def browser():
	with sync_api.sync_playwright() as p:
		b = p.chromium.launch()
		yield b
		b.close()


class Desk:
	def __init__(self, browser, user):
		self.ctx = browser.new_context(viewport={"width": 1400, "height": 900}, locale="en-US")
		# same login endpoint the login page posts to; the browser context shares the session cookie
		r = self.ctx.request.post(f"{BASE}/api/method/login", form={"usr": user, "pwd": PWD})
		assert r.ok, r.text()
		self.page = self.ctx.new_page()

	def open(self, doctype, name):
		slug = doctype.lower().replace(" ", "-")
		self.page.goto(f"{BASE}/desk/{slug}/{name}")
		self.page.wait_for_function("n => window.cur_frm && cur_frm.docname === n && cur_frm.doc && !cur_frm.doc.__unsaved",
		                            arg=name, timeout=30000)
		self.page.wait_for_timeout(1200)  # panel loads asynchronously after form-refresh

	# v16 renders a group's items as an ARIA menu (the legacy .dropdown-item copies stay hidden)
	def _open_group(self):
		btn = self.page.get_by_role("button", name="Approval", exact=True)
		if not btn.count():
			return False
		btn.first.click()
		self.page.get_by_role("menuitem").first.wait_for(timeout=10000)
		return True

	def menu(self, item):
		assert self._open_group(), "approval panel not shown"
		self.page.get_by_role("menuitem", name=item, exact=True).click()

	def has_action(self, item):
		if not self._open_group():
			return False
		found = self.page.get_by_role("menuitem", name=item, exact=True).count() > 0
		self.page.keyboard.press("Escape")
		self.page.wait_for_timeout(200)
		return found

	def prompt(self, text):
		dlg = self.page.get_by_role("dialog")
		dlg.locator("textarea:visible").first.fill(text)
		dlg.locator(".btn-modal-primary:visible").click()
		self.page.wait_for_timeout(2000)

	def indicator(self, pattern):
		expect(self.page.get_by_text(re.compile(pattern)).first).to_be_visible(timeout=15000)

	def shot(self, name):
		SHOTS.mkdir(parents=True, exist_ok=True)
		self.page.screenshot(path=str(SHOTS / f"{name}.png"), full_page=True)

	def close(self):
		self.ctx.close()


def test_request_and_approve_in_the_browser(admin, s, setup, browser):
	pe = payment(s["accountant"], setup)
	acc = Desk(browser, s["accountant"].user)
	acc.open("Payment Entry", pe)
	acc.menu("Send for approval")
	acc.indicator(r"Approval: Pending \(level 1/1\)")
	assert not acc.has_action("Approve")  # the requester never gets the decision buttons
	acc.shot("01-accountant-sent-for-approval")
	acc.close()

	chief = Desk(browser, s["chief"].user)
	chief.open("Payment Entry", pe)
	assert chief.has_action("Approve") and chief.has_action("Reject")
	chief.shot("02-chief-sees-approve-reject")
	chief.menu("Approve")
	chief.prompt("checked against invoice")
	assert docstatus(admin, "Payment Entry", pe) == 1
	chief.open("Payment Entry", pe)
	chief.indicator(r"Approval: Approved")
	chief.shot("03-chief-approved-posted")

	# cancellation: reason is mandatory in the dialog, then a second chief approves in the browser
	chief.menu("Request cancellation")
	dlg = chief.page.get_by_role("dialog")
	dlg.locator(".btn-modal-primary:visible").click()  # empty reason: the dialog refuses
	expect(chief.page.get_by_text(re.compile("Missing|Mandatory|required", re.I)).first).to_be_visible(timeout=10000)
	chief.shot("04a-cancellation-reason-is-mandatory")
	chief.open("Payment Entry", pe)  # discard the dialogs
	assert docstatus(admin, "Payment Entry", pe) == 1
	assert not admin.get_list("TwoB Approval Request", [["reference_name", "=", pe], ["purpose", "=", "Cancel"]])
	chief.menu("Request cancellation")
	chief.prompt("duplicate payment")
	chief.indicator(r"Cancel: Pending")
	chief.shot("04-cancellation-requested-with-reason")
	assert not chief.has_action("Approve")
	chief.close()

	chief2 = Desk(browser, s["chief2"].user)
	chief2.open("Payment Entry", pe)
	chief2.menu("Approve")
	chief2.prompt("agreed")
	assert docstatus(admin, "Payment Entry", pe) == 2
	chief2.open("Payment Entry", pe)
	chief2.menu("History")
	expect(chief2.page.get_by_role("dialog")).to_contain_text("Cancelled")
	chief2.shot("05-history-after-approved-cancellation")
	chief2.close()


def test_reject_and_corrected_copy_in_the_browser(admin, s, setup, browser):
	pe = payment(s["accountant"], setup)
	request(s["accountant"], "Payment Entry", pe)
	chief = Desk(browser, s["chief"].user)
	chief.open("Payment Entry", pe)
	chief.menu("Reject")
	chief.prompt("wrong supplier bank account")
	chief.close()

	acc = Desk(browser, s["accountant"].user)
	acc.open("Payment Entry", pe)
	acc.indicator(r"Approval: Rejected")
	expect(acc.page.get_by_text("permanently blocked")).to_be_visible()
	assert not acc.has_action("Send for approval")
	acc.shot("06-rejected-permanently-blocked")
	acc.menu("Create corrected copy")
	acc.page.wait_for_url(re.compile(r".*/payment-entry/(?!" + re.escape(pe) + r"$).+"), timeout=30000)
	new = acc.page.url.rstrip("/").rsplit("/", 1)[-1]
	assert new != pe and admin.get("Payment Entry", new)["twob_supersedes"] == pe
	acc.page.wait_for_timeout(1200)
	acc.shot("07-corrected-copy-references-rejected")
	acc.close()
	assert docstatus(admin, "Payment Entry", pe) == 0
	r = request(s["accountant"], "Payment Entry", new)
	assert approve(s["chief"], r["request"])["posted"] is True
