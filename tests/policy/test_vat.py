"""A3 — VAT over HTTP with real users: preparation and activation by two persons, posting, credit notes,
cancellation through approval (D14), unchanged history and bypass attempts. The calculation, dates and
installation are tested in-bench (apps/twob_uz/twob_uz/tests/test_vat.py).

The VAT rate on this site may still be a draft (it waits for a person), so the module activates its own
2026 test version and the VAT setup of the test company, and disables both at the end.
"""
import json

import pytest
from frappe_client import FrappeError
from policy_lib import ABBR, COMPANY, COMPANY2, activate, approve, denied, request, uniq

RSV, SETUP, SI, PI = "TwoB Rule Set Version", "TwoB VAT Setup", "Sales Invoice", "Purchase Invoice"
STX, PTX = "Sales Taxes and Charges Template", "Purchase Taxes and Charges Template"
DAY = "2026-12-10"
L = "QQS (НДС)"


def refused(fn, *a, text, **kw):
	with pytest.raises(FrappeError) as e:
		fn(*a, **kw)
	assert text in str(e.value), e.value


def set_enabled(s, dt, name, value):
	s["chief"].update(dt, name, {"enabled": value})
	activate(s["cfo"], dt, name)


@pytest.fixture(scope="module")
def vat(admin, s, setup):
	chief, own = s["chief"], None
	rates = admin.get_list(RSV, [["subjects", "=", "vat-rates"], ["activation_status", "=", "Active"], ["enabled", "=", 1]], ["name"], limit=0)
	if not rates:
		own = chief.insert({"doctype": RSV, "title": uniq("A3 test VAT"), "framework": "NAS", "standard_code": "A3 TEST", "subjects": "vat-rates",
		                    "valid_from": "2026-01-01", "valid_to": "2026-12-31", "legal_act": "test only", "source_url": "https://lex.uz/test",
		                    "source_status": "Official text verified", "rules": '{"standard_rate": 12}'})["name"]
		denied(activate, chief, RSV, own)
		activate(s["cfo"], RSV, own)
	accounts = chief.call("twob_uz.vat.setup.create_accounts", company=COMPANY)
	if not admin.exists(SETUP, [["name", "=", COMPANY]]):
		chief.insert({"doctype": SETUP, "company": COMPANY, **accounts})
		denied(activate, chief, SETUP, COMPANY)
		denied(activate, s["chief2"], SETUP, COMPANY)
		activate(s["cfo"], SETUP, COMPANY)
	elif not admin.get(SETUP, COMPANY)["enabled"] or admin.get(SETUP, COMPANY)["activation_status"] != "Active":
		set_enabled(s, SETUP, COMPANY, 1)
	yield {"out": accounts["output_account"], "in": accounts["input_account"], "rate": own or rates[0]["name"], "own": bool(own)}
	if admin.get(SETUP, COMPANY)["enabled"]:
		set_enabled(s, SETUP, COMPANY, 0)
	if own:
		set_enabled(s, RSV, own, 0)


def tax(vat, side="out", **kw):
	row = {"charge_type": "On Net Total", "account_head": vat[side], "rate": 12, "description": "VAT", "cost_center": f"Main - {ABBR}", **kw}
	return {**row, "category": "Total", "add_deduct_tax": "Add"} if side == "in" else row


def invoice(sess, vat, *lines, doctype=SI, taxes=None, **kw):
	"""lines: (qty, rate, item tax template or None)"""
	side = "out" if doctype == SI else "in"
	party = {"customer": "P Customer", "due_date": "2026-12-31"} if doctype == SI else {"supplier": "C3 Supplier", "bill_no": uniq("BILL")}
	return sess.insert({"doctype": doctype, "company": COMPANY, "posting_date": DAY, "set_posting_time": 1, **party,
	                    "items": [{"item_code": "C3-SERVICE", "qty": q, "rate": r, **({"item_tax_template": f"{L} {t} - {ABBR}"} if t else {})}
	                              for q, r, t in lines], "taxes": [tax(vat, side)] if taxes is None else taxes, **kw})["name"]


def ledger(admin, name):
	"""Net debit by account, all rows including reversals."""
	out = {}
	for r in admin.get_list("GL Entry", [["voucher_no", "=", name]], ["account", "debit", "credit"], limit=0):
		out[r["account"]] = round(out.get(r["account"], 0) + r["debit"] - r["credit"], 2)
	assert round(sum(out.values()), 2) == 0
	return out


def snapshot(admin, name, doctype=SI):
	return (admin.get(doctype, name), admin.get_list("GL Entry", [["voucher_no", "=", name]], ["*"], limit=0))


def credit_note(sess, name, change=None, doctype=SI):
	method = {SI: "erpnext.accounts.doctype.sales_invoice.sales_invoice.make_sales_return",
	          PI: "erpnext.accounts.doctype.purchase_invoice.purchase_invoice.make_debit_note"}[doctype]
	doc = sess.call(method, source_name=name)
	doc.update({"posting_date": "2026-12-11", "set_posting_time": 1})
	if change:
		change(doc)
	return sess.insert(doc)["name"]


# --------------------------------------------------------------------------- rights


def test_only_the_approved_roles_prepare_and_nobody_activates_alone(admin, s, vat):
	for who in ("accountant", "cfo", "director", "auditor", "sales", "api"):
		denied(s[who].insert, {"doctype": SETUP, "company": COMPANY2, "output_account": vat["out"], "input_account": vat["in"]}, exc="PermissionError")
		denied(s[who].update, SETUP, COMPANY, {"description": "x"}, exc="PermissionError")
		denied(s[who].call, "twob_uz.vat.setup.create_accounts", company=COMPANY, exc="PermissionError")
	s["chief"].update(SETUP, COMPANY, {"enabled": 0})
	try:
		for who in ("chief", "chief2", "accountant", "director", "auditor"):
			denied(activate, s[who], SETUP, COMPANY, exc="PermissionError")
		denied(activate, admin, SETUP, COMPANY, exc="PermissionError")
		assert json.loads(admin.get(SETUP, COMPANY)["active_config"])["enabled"] == 1  # the draft is not in force
		refused(invoice, s["accountant"], vat, (1, 100, None), taxes=[tax(vat, rate=20)], text="not in force")
	finally:
		s["chief"].update(SETUP, COMPANY, {"enabled": 1})
	assert admin.get(SETUP, COMPANY)["activation_status"] == "Active"
	assert admin.call("twob_core.audit.verify_chain")["ok"]


def test_other_companies_are_out_of_reach(admin, s, vat):
	denied(s["chief"].call, "twob_uz.vat.setup.create_accounts", company=COMPANY2, exc="PermissionError")
	denied(s["chief"].insert, {"doctype": SETUP, "company": COMPANY2, "output_account": vat["out"], "input_account": vat["in"]}, exc="PermissionError")
	denied(s["accountant_tb2"].get, SETUP, COMPANY, exc="PermissionError")
	assert s["accountant_tb2"].get_list(SETUP, [["company", "=", COMPANY]]) == []


def test_configuration_in_force_is_locked_on_every_path(admin, s, vat):
	chief, before = s["chief"], admin.get(SETUP, COMPANY)
	denied(chief.update, SETUP, COMPANY, {"output_account": f"TB Income Tax Withheld - {ABBR}"}, exc="PermissionError")
	denied(chief.call, "frappe.client.delete", doctype=SETUP, name=COMPANY, exc="PermissionError")
	denied(chief.update, RSV, vat["rate"], {"rules": '{"standard_rate": 5}'}, exc="PermissionError")
	for forged in ({"active_config": "{}"}, {"activation_status": "Pending activation"}, {"activated_by": chief.user}):
		chief.update(SETUP, COMPANY, forged)
	after = admin.get(SETUP, COMPANY)
	assert all(after[k] == before[k] for k in ("active_config", "activation_status", "activated_by", "output_account"))
	for who in ("chief", "cfo", "accountant", "coadmin"):
		for dt, name in ((STX, f"{L} 12% - {ABBR}"), (PTX, f"{L} 12% - {ABBR}"), ("Item Tax Template", f"{L} 12% - {ABBR}")):
			denied(s[who].update, dt, name, {"disabled": 1}, exc="PermissionError")
	for method in ("twob_uz.vat.setup.install", "twob_uz.vat.setup.install_all", "twob_uz.vat.setup.disable_outdated_templates"):
		denied(chief.call, method, company=COMPANY)  # not callable from the web


# --------------------------------------------------------------------------- posting and corrections


def test_sale_and_purchase_post_vat_to_the_right_accounts(admin, s, vat):
	acc = s["accountant"]
	name = invoice(acc, vat, (1, 1_000_000, "12%"), (1, 500_000, "0%"), (1, 300_000, "ozod (освобождено)"))
	acc.submit(SI, name)
	gl = ledger(admin, name)
	assert gl[vat["out"]] == -120_000 and gl[admin.get(SI, name)["debit_to"]] == 1_920_000 and vat["in"] not in gl
	name = invoice(acc, vat, (1, 1_120_000, None), doctype=PI, taxes=[tax(vat, "in", included_in_print_rate=1)])
	acc.submit(PI, name)
	gl = ledger(admin, name)
	assert gl[vat["in"]] == 120_000 and gl[admin.get(PI, name)["credit_to"]] == -1_120_000 and vat["out"] not in gl


def test_partial_credit_note_and_debit_note_reverse_their_share(admin, s, vat):
	acc = s["accountant"]
	for dt, side, sign in ((SI, "out", -1), (PI, "in", 1)):
		name = invoice(acc, vat, (4, 250_000, "12%"), (2, 100_000, "0%"), doctype=dt)
		acc.submit(dt, name)
		before = snapshot(admin, name, dt)[1]

		def one_of_four(doc):
			doc["items"] = [{**doc["items"][0], "qty": -1}]

		note = credit_note(acc, name, one_of_four, dt)
		acc.submit(dt, note)
		assert ledger(admin, name)[vat[side]] == sign * 120_000
		assert ledger(admin, note)[vat[side]] == -sign * 30_000
		assert snapshot(admin, name, dt)[1] == before  # the original entries stay as posted


def test_credit_note_must_carry_the_vat_of_the_original(admin, s, vat):
	acc = s["accountant"]
	name = invoice(acc, vat, (1, 1_000_000, "12%"))
	acc.submit(SI, name)
	refused(credit_note, acc, name, lambda d: d.update(taxes=[]), text="VAT differs from the corrected invoice")
	refused(credit_note, acc, name, lambda d: d["items"][0].update(item_tax_template=f"{L} 0% - {ABBR}"), text="VAT differs from the corrected invoice")


def test_cancellation_needs_approval_and_the_correction_is_a_new_invoice(admin, s, vat):
	acc = s["accountant"]
	name = invoice(acc, vat, (1, 2_000_000, "12%"))
	acc.submit(SI, name)
	denied(acc.call, "frappe.client.cancel", doctype=SI, name=name)
	posted = {r["name"] for r in snapshot(admin, name)[1]}
	req = request(acc, SI, name, purpose="Cancel", comment="wrong quantity")
	approve(s["chief"], req["request"] if isinstance(req, dict) else req)
	if admin.get(SI, name)["docstatus"] != 2:
		acc.call("frappe.client.cancel", doctype=SI, name=name)
	assert admin.get(SI, name)["docstatus"] == 2
	rows = snapshot(admin, name)[1]
	assert posted < {r["name"] for r in rows}  # nothing deleted, reversal rows added
	assert set(ledger(admin, name).values()) == {0}
	fixed = invoice(acc, vat, (1, 1_500_000, "12%"), amended_from=name)
	acc.submit(SI, fixed)
	assert ledger(admin, fixed)[vat["out"]] == -180_000
	assert admin.call("twob_core.audit.verify_chain")["ok"]


def test_a_change_of_the_rate_never_touches_posted_invoices(admin, s, vat):
	if not vat["own"]:
		pytest.skip("the real VAT rate is active on this site; the test does not disable it")
	acc = s["accountant"]
	posted, draft = invoice(acc, vat, (1, 1_000_000, "12%")), invoice(acc, vat, (1, 1_000_000, "12%"))
	acc.submit(SI, posted)
	before = snapshot(admin, posted)
	set_enabled(s, RSV, vat["rate"], 0)
	try:
		assert snapshot(admin, posted) == before
		refused(acc.submit, SI, draft, text="No rule version is in force")  # a draft is checked again when posted
		assert admin.get(SI, draft)["docstatus"] == 0 and ledger(admin, draft) == {}
	finally:
		set_enabled(s, RSV, vat["rate"], 1)
	assert snapshot(admin, posted) == before
	acc.submit(SI, draft)
	assert ledger(admin, draft)[vat["out"]] == -120_000


# --------------------------------------------------------------------------- bypass attempts


def test_wrong_vat_is_refused_on_every_path(admin, s, vat):
	acc = s["accountant"]
	for bad in (tax(vat, rate=15), tax(vat, charge_type="Actual", tax_amount=1), tax(vat, dont_recompute_tax=1, tax_amount=1),
	            tax(vat, "in"), tax(vat, account_head=f"VAT - {ABBR}", rate=20)):
		with pytest.raises(FrappeError):
			invoice(acc, vat, (1, 1_000_000, None), taxes=[bad])
	name = invoice(acc, vat, (1, 1_000_000, None))
	row = admin.get(SI, name)["taxes"][0]["name"]

	def attempt(fn, *a, **kw):
		try:
			fn(*a, **kw)
		except FrappeError:
			pass
		doc = admin.get(SI, name)
		assert (doc["docstatus"], doc["taxes"][0]["rate"], doc["total_taxes_and_charges"]) == (0, 12, 120_000)

	def bad_doc():
		doc = admin.get(SI, name)
		doc["taxes"][0].update(rate=5, tax_amount=50_000)
		return doc

	attempt(acc.update, SI, name, {"taxes": bad_doc()["taxes"]})
	attempt(acc.update, SI, name, {"total_taxes_and_charges": 1, "grand_total": 1})
	attempt(acc.call, "frappe.client.set_value", doctype="Sales Taxes and Charges", name=row, fieldname="rate", value=5)
	attempt(acc.call, "frappe.client.submit", doc=json.dumps(bad_doc()))
	attempt(acc.call, "frappe.client.save", doc=json.dumps({**bad_doc(), "flags": {"ignore_validate": 1}, "ignore_validate": 1}))
	for action in ("Save", "Submit"):
		attempt(acc.call, "frappe.desk.form.save.savedocs", doc=json.dumps(bad_doc()), action=action)
	acc.submit(SI, name)
	before = snapshot(admin, name)
	for fn, a in ((acc.update, (SI, name, {"taxes": bad_doc()["taxes"]})),):
		with pytest.raises(FrappeError):
			fn(*a)
	with pytest.raises(FrappeError):
		acc.call("frappe.client.set_value", doctype="Sales Taxes and Charges", name=row, fieldname="rate", value=5)
	assert snapshot(admin, name) == before


# --------------------------------------------------------------------------- Desk


def test_vat_in_the_desk_form(admin, s, vat):
	"""ERPNext's own form script: choosing the template copies its row, an item template does not add input VAT."""
	ui = pytest.importorskip("test_ui_approval_panel")
	with ui.sync_api.sync_playwright() as p:
		b = p.chromium.launch()
		try:
			page = ui.Desk(b, s["accountant"].user).page
			page.goto(f"{ui.BASE}/desk/sales-invoice/new", wait_until="networkidle")
			page.wait_for_function("window.cur_frm && cur_frm.doctype === 'Sales Invoice' && cur_frm.is_new()", timeout=20000)
			page.evaluate("""async ([company, template, item_template]) => {
				await cur_frm.set_value('company', company);
				await cur_frm.set_value('customer', 'P Customer');
				await frappe.after_ajax();
				const row = cur_frm.doc.items[0] || cur_frm.add_child('items');
				await frappe.model.set_value(row.doctype, row.name, 'item_code', 'C3-SERVICE');
				await frappe.after_ajax();
				await frappe.model.set_value(row.doctype, row.name, 'qty', 1);
				await frappe.model.set_value(row.doctype, row.name, 'rate', 1000000);
				await frappe.model.set_value(row.doctype, row.name, 'item_tax_template', item_template);
				await frappe.after_ajax();
				await cur_frm.set_value('taxes_and_charges', template);
				await frappe.after_ajax();
			}""", [COMPANY, f"{L} 12% - {ABBR}", f"{L} 12% - {ABBR}"])
			page.wait_for_function("cur_frm.doc.total_taxes_and_charges === 120000", timeout=15000)
			page.evaluate("cur_frm.save()")
			page.wait_for_function("!cur_frm.is_new() && !cur_frm.is_dirty()", timeout=20000)
			name = page.evaluate("cur_frm.doc.name")
			ui.SHOTS.mkdir(parents=True, exist_ok=True)
			page.evaluate("cur_frm.scroll_to_field('taxes')")
			page.screenshot(path=str(ui.SHOTS / "a3-sales-invoice-vat.png"))
		finally:
			b.close()
	doc = admin.get(SI, name)
	assert [(t["account_head"], t["rate"], t["tax_amount"]) for t in doc["taxes"]] == [(vat["out"], 12, 120_000)]
	assert doc["grand_total"] == 1_120_000
