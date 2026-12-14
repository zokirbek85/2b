"""A2 — chart of accounts over HTTP with real users: two persons, rights, company isolation, the D4 gate,
audit, concurrent activation and bypass attempts. Validation, installation and version changes are tested
in-bench (apps/twob_uz/twob_uz/tests/test_charts.py).

The real chart of NSBU 21 is a draft that waits for a person and is not touched. The module activates its
own test version for 1990 and installs it only in its own company, which is reset before and after.
"""
import json
import threading

import pytest
from frappe_client import SITE, Frappe, FrappeError
from policy_lib import ABBR3, COMPANY, COMPANY2, COMPANY3, PWD, activate, bench_execute, denied, uniq

RSV, FWA, TPL, CC = "TwoB Rule Set Version", "TwoB Framework Assignment", "TwoB Chart Template", "TwoB Company Chart"
RULES = '{"code_length": 4, "off_balance_code_length": 3, "currency": "UZS"}'
START = "1990-06-01"
LEDGER_ACCOUNTS = 322  # 338 accounts of the standard without the 16 off-balance ones
ROW = ("account_code", "parent_code", "is_group", "official_name", "name_uz", "name_ru", "name_en", "nature", "root_type", "account_type",
       "foreign_currency", "company_default", "wording_only")


def refused(fn, *a, text, **kw):
	with pytest.raises(FrappeError) as e:
		fn(*a, **kw)
	assert text in str(e.value), e.value


def reset():
	bench_execute(SITE, "twob_uz.tests.chart_company.reset")


def rows(admin):
	"""The seeded draft of NSBU 21, as a person would copy it."""
	name = admin.get_list(TPL, [["title", "like", "NSBU 21%"]], ["name"], limit=1)[0]["name"]
	return [{k: r.get(k) for k in ROW} for r in admin.get(TPL, name)["accounts"]]


def accounts(admin, company, *flt):
	return admin.get_list("Account", [["company", "=", company], *flt], ["name", "account_number", "account_name", "disabled", "modified"], limit=0)


def numbered(admin, company=COMPANY3):
	return [a for a in accounts(admin, company, ["disabled", "=", 0]) if a["account_number"]]


def acc(admin, number):
	return next(a["name"] for a in numbered(admin) if a["account_number"] == number)


@pytest.fixture(scope="module")
def tpl(admin, s, setup):
	"""Rule version and chart, prepared by the Chief Accountant and activated by the CFO."""
	reset()
	chief, cfo = s["chief_nas"], s["cfo_nas"]
	version = chief.insert({"doctype": RSV, "title": uniq("A2 test chart"), "framework": "NAS", "standard_code": uniq("A2 TEST"),
	                        "subjects": "chart-of-accounts", "valid_from": "1990-01-01", "valid_to": "1990-12-31", "legal_act": "test only",
	                        "source_url": "https://lex.uz/test", "source_status": "Official text verified", "rules": RULES})["name"]
	name = chief.insert({"doctype": TPL, "title": uniq("A2 test chart"), "rule_version": version, "accounts": rows(admin)})["name"]
	refused(activate, cfo, TPL, name, text="is not active")  # the legal source comes first
	denied(activate, chief, RSV, version, exc="PermissionError")
	activate(cfo, RSV, version)
	for who in (chief, s["chief"], s["accountant"], admin):
		denied(activate, who, TPL, name, exc="PermissionError")
	activate(cfo, TPL, name)
	yield name
	reset()
	for dt, n in ((TPL, name), (RSV, version)):
		chief.update(dt, n, {"enabled": 0})
		activate(cfo, dt, n)


@pytest.fixture
def company(tpl):
	reset()
	yield COMPANY3
	reset()


def assign(s):
	name = s["chief_nas"].insert({"doctype": FWA, "company": COMPANY3, "framework": "NAS", "basis": "Primary", "valid_from": "1990-01-01",
	                              "valid_to": "1990-12-31"})["name"]
	activate(s["cfo_nas"], FWA, name)


def draft(sess, tpl, company=COMPANY3, **kw):
	return sess.insert({"doctype": CC, "company": company, "chart_template": tpl, "start_date": START, "account_language": "uz", **kw})["name"]


def test_two_persons_install_the_chart_and_no_other_company_changes(admin, s, tpl, company):
	others = {c: accounts(admin, c) for c in (COMPANY, COMPANY2)}
	chief, cfo = s["chief_nas"], s["cfo_nas"]
	name = draft(chief, tpl)
	assert admin.get(CC, name)["pending_changed_by"] == chief.user and not numbered(admin)
	refused(activate, cfo, CC, name, text="no primary accounting framework")  # D4: nothing without an assignment
	assert "no primary accounting framework" in chief.call("twob_uz.charts.company_chart.preview", name=name)["problems"][0]
	assert not numbered(admin) and admin.get(CC, name)["activation_status"] == "Pending activation"
	assign(s)
	assert chief.call("twob_uz.charts.company_chart.preview", name=name)["problems"] == []
	for who in (chief, s["accountant_nas"], s["chief"], s["cfo"], s["coadmin"], s["director"], admin):
		denied(activate, who, CC, name, exc="PermissionError")
	assert not numbered(admin)
	activate(cfo, CC, name)
	assert len(numbered(admin)) == LEDGER_ACCOUNTS
	assert admin.get("Company", COMPANY3)["default_payable_account"] == acc(admin, "6010")
	assert {c: accounts(admin, c) for c in others} == others
	log = admin.get_list("TwoB Approval Log", [["reference_doctype", "=", CC], ["reference_name", "=", name]], ["action", "user"], limit=0)
	assert ("Config Changed", chief.user) in {(r["action"], r["user"]) for r in log}
	assert ("Config Activated", cfo.user) in {(r["action"], r["user"]) for r in log}
	assert admin.call("twob_core.audit.verify_chain")["ok"]


def test_chart_authority_of_one_person_is_required(admin, s, tpl, company):
	"""Two administrators may not build a chart without the Chief Accountant or the CFO (D12, D18)."""
	assign(s)
	name = draft(s["sysadmin"], tpl)
	refused(activate, s["sysadmin2"], CC, name, text="chart authority")
	assert not numbered(admin)
	s["chief_nas"].update(CC, name, {"description": "checked by the Chief Accountant"})
	activate(s["sysadmin2"], CC, name)
	assert len(numbered(admin)) == LEDGER_ACCOUNTS


@pytest.mark.parametrize("who", ["accountant", "cfo", "director", "auditor", "sales", "wm", "hrm", "api"])
def test_other_roles_cannot_prepare(admin, s, tpl, who):
	denied(draft, s[who], tpl, COMPANY, exc="PermissionError")
	denied(s[who].insert, {"doctype": TPL, "title": "x", "rule_version": admin.get(TPL, tpl)["rule_version"], "accounts": []}, exc="PermissionError")


def test_company_isolation(admin, s, tpl, company):
	denied(draft, s["chief"], tpl, COMPANY3)  # the Chief Accountant of another company
	denied(draft, s["chief_nas"], tpl, COMPANY)
	name = draft(s["chief_nas"], tpl)
	for who in ("chief", "cfo", "coadmin", "accountant_tb2"):
		denied(s[who].get, CC, name)
		denied(s[who].call, "twob_uz.charts.company_chart.preview", name=name)
		assert name not in {r["name"] for r in s[who].get_list(CC, [], ["name"], limit=0)}
	denied(s["chief"].update, CC, name, {"description": "x"})
	denied(activate, s["cfo"], CC, name, exc="PermissionError")


def test_company_with_entries_is_refused(admin, s, tpl):
	existing = admin.get_list(CC, [["company", "=", COMPANY]], ["name"])
	name = existing[0]["name"] if existing else draft(s["chief"], tpl, COMPANY)
	a = s["chief"].insert({"doctype": FWA, "company": COMPANY, "framework": "NAS", "basis": "Primary", "valid_from": "1990-01-01", "valid_to": "1990-12-31"})["name"]
	before = accounts(admin, COMPANY)
	try:
		activate(s["cfo"], FWA, a)
		s["chief"].update(CC, name, {"chart_template": tpl})
		refused(activate, s["cfo"], CC, name, text="already has ledger entries")
	finally:
		s["sysadmin"].update(FWA, a, {"enabled": 0})
		activate(s["sysadmin2"], FWA, a)
	assert admin.get(CC, name)["activation_status"] == "Pending activation"  # it stays a draft; logged drafts are never deleted
	assert accounts(admin, COMPANY) == before


def test_activation_cannot_be_bypassed(admin, s, tpl, company):
	assign(s)
	chief = s["chief_nas"]
	config = json.dumps({"company": COMPANY3, "chart_template": tpl, "start_date": START, "account_language": "uz"})
	forged = {"activation_status": "Active", "active_config": config, "activated_by": s["cfo_nas"].user, "pending_changed_by": s["cfo_nas"].user,
	          "flags": {"twob_activate": 1, "ignore_permissions": 1}, "twob_activate": 1}
	name = draft(chief, tpl, **forged)

	def attempt(fn, *a, **kw):
		try:
			fn(*a, **kw)
		except FrappeError:
			pass
		doc = admin.get(CC, name)
		assert doc["activation_status"] == "Pending activation" and not doc.get("active_config") and not doc.get("activated_by")
		assert chief.user in doc["pending_changed_by"].split() and not numbered(admin)

	attempt(chief.update, CC, name, forged)
	attempt(chief.call, "frappe.client.set_value", doctype=CC, name=name, fieldname=forged)
	for action in ("Save", "Submit"):
		attempt(chief.call, "frappe.desk.form.save.savedocs", doc=json.dumps({**admin.get(CC, name), **forged}), action=action)
	attempt(chief.call, "frappe.client.bulk_update", docs=json.dumps([{"doctype": CC, "docname": name, **forged}]))
	attempt(chief.call, "run_doc_method", dt=CC, dn=name, method="on_update")
	for method in ("twob_uz.charts.company_chart.install", "twob_uz.charts.company_chart._create", "twob_uz.charts.seed.seed",
	               "twob_uz.tests.chart_company.reset", "twob_core.dual_control._activate"):
		denied(chief.call, method, cfg=config, old=None, doc=name, company=COMPANY3, rows="[]", language="uz", first=1, user="x", comment="x")
	attempt(chief.call, "erpnext.accounts.doctype.chart_of_accounts_importer.chart_of_accounts_importer.import_coa", file_name="x", company=COMPANY3)


def test_active_chart_and_its_accounts_are_protected(admin, s, tpl, company):
	assign(s)
	name = draft(s["chief_nas"], tpl)
	activate(s["cfo_nas"], CC, name)
	supplier, vat, rename = acc(admin, "6010"), acc(admin, "6410"), "erpnext.accounts.doctype.account.account."
	before = {a["name"]: a for a in accounts(admin, COMPANY3)}
	for who in (s["chief_nas"], s["sysadmin"], admin):
		denied(who.update, CC, name, {"account_language": "ru"})
		denied(who.call, "frappe.client.delete", doctype=CC, name=name)
		denied(who.call, "frappe.client.delete", doctype=TPL, name=tpl)
		denied(who.update, TPL, tpl, {"accounts": []})
	for who in (s["chief_nas"], s["cfo_nas"], s["accountant_nas"], admin):
		denied(who.update, "Account", supplier, {"account_type": "Tax"})
		denied(who.update, "Account", supplier, {"account_number": "60109", "disabled": 1})
		denied(who.call, "frappe.client.set_value", doctype="Account", name=supplier, fieldname="account_name", value="x")
		denied(who.call, "frappe.client.delete", doctype="Account", name=supplier)
		denied(who.call, rename + "update_account_number", name=supplier, account_name="x", account_number="6010")
		denied(who.call, rename + "merge_account", old=supplier, new=acc(admin, "6110"))
		denied(who.call, "frappe.client.rename_doc", doctype="Account", old_name=supplier, new_name="x")
		denied(who.insert, {"doctype": "Account", "company": COMPANY3, "account_name": "No number", "parent_account": vat})
		denied(who.insert, {"doctype": "Account", "company": COMPANY3, "account_name": "Wrong", "account_number": "70101", "parent_account": vat})
	assert {a["name"]: a for a in accounts(admin, COMPANY3)} == before
	# the accountant adds a working account where the standard allows it
	new = s["accountant_nas"].insert({"doctype": "Account", "company": COMPANY3, "account_name": "QQS", "account_number": "64101", "parent_account": vat,
	                                  "account_type": "Tax"})["name"]
	assert new == f"64101 - QQS - {ABBR3}"


def test_simultaneous_activation_installs_once(admin, s, users, tpl, company):
	assign(s)
	name = draft(s["chief_nas"], tpl)
	sessions = [Frappe(user=users["cfo_nas"], pwd=PWD), Frappe(user=users["sysadmin"], pwd=PWD)]
	barrier, errors = threading.Barrier(2), []

	def run(sess):
		barrier.wait()
		try:
			activate(sess, CC, name)
		except FrappeError as e:
			errors.append(e)

	threads = [threading.Thread(target=run, args=(x,)) for x in sessions]
	[t.start() for t in threads]
	[t.join() for t in threads]
	assert len(errors) == 1, errors
	numbers = [a["account_number"] for a in numbered(admin)]
	assert len(numbers) == len(set(numbers)) == LEDGER_ACCOUNTS
	assert admin.get(CC, name)["activation_status"] == "Active" and admin.call("twob_core.audit.verify_chain")["ok"]


def test_nothing_real_is_active_or_assigned(admin, tpl):
	"""The seeded chart of NSBU 21 is not activated by tests, and only the test company ever gets a chart."""
	real = admin.get_list(RSV, [["standard_code", "=", "NSBU 21"]], ["source_status", "activation_status"])
	assert len(real) == 1
	if real[0]["source_status"] == "Not verified":
		assert real[0]["activation_status"] == "Pending activation"
	assert {c["company"] for c in admin.get_list(CC, [["activation_status", "=", "Active"]], ["company"], limit=0)} <= {COMPANY3}


def test_desk(admin, s, tpl, company):
	"""The Chief Accountant checks the draft, the CFO activates it in the browser, the tree shows the chart."""
	ui = pytest.importorskip("test_ui_approval_panel")
	assign(s)
	name = draft(s["chief_nas"], tpl)
	ui.SHOTS.mkdir(parents=True, exist_ok=True)
	with ui.sync_api.sync_playwright() as p:
		b = p.chromium.launch()
		try:
			chief = ui.Desk(b, s["chief_nas"].user)
			chief.open(CC, name)
			assert chief.page.get_by_role("button", name="Activate (second person)").count() == 0
			chief.page.get_by_role("button", name="Check", exact=True).first.click()
			chief.page.get_by_text("Accounts to create: 322").wait_for(timeout=15000)
			chief.page.screenshot(path=str(ui.SHOTS / "a2-check.png"))
			cfo = ui.Desk(b, s["cfo_nas"].user)
			cfo.open(CC, name)
			cfo.page.get_by_role("button", name="Activate (second person)").first.click()
			cfo.prompt("checked")
			cfo.page.wait_for_function("cur_frm.doc.activation_status === 'Active'", timeout=60000)
			cfo.page.goto(cfo.page.url.split("/desk")[0] + "/desk/account/view/tree?company=" + COMPANY3.replace(" ", "%20"))
			cfo.page.get_by_text("Majburiyatlar").first.wait_for(timeout=20000)
			cfo.page.screenshot(path=str(ui.SHOTS / "a2-account-tree.png"))
		finally:
			b.close()
	assert len(numbered(admin)) == LEDGER_ACCOUNTS
