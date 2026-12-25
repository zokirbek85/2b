"""Control of late entries, switched on with 3 allowed days."""
from datetime import datetime, timedelta

import pytest
from frappe_client import FrappeError
from g56_lib import *  # noqa: F403
from policy_lib import COMPANY, approve, denied, docstatus, request

LATE = "LateEntryError"
NOW = datetime.now()
day = lambda n: (NOW - timedelta(days=n)).strftime("%Y-%m-%d")  # noqa: E731
ASK, OK = "twob_ledger.late.request_late_entry", "twob_ledger.late.approve_late_entry"


@pytest.fixture(scope="module", autouse=True)
def control():
	late_control(3)
	yield
	late_control(None)


@pytest.fixture(scope="module")
def item(admin, s, setup):
	code = new_item(admin)
	receipt(s["ws"], setup, code, 10, day(1), "10:00:00")  # one day old, nothing later: no reason needed
	return code


def pr(s, setup, item, days, time="08:00:00", qty=1):
	return receipt(s["ws"], setup, item, qty, day(days), time, submit=False)


def test_right_order_needs_nothing(admin, s, setup, item):
	assert docstatus(admin, "Purchase Receipt", receipt(s["ws"], setup, item, 1, day(1), "10:30:00")) == 1


def test_late_within_the_days_needs_a_reason(admin, s, setup, item):
	n = pr(s, setup, item, 1)
	denied(s["ws"].submit, "Purchase Receipt", n, exc=LATE)
	assert docstatus(admin, "Purchase Receipt", n) == 0 and not ledger(n)
	denied(s["ws"].call, ASK, doctype="Purchase Receipt", name=n, reason=" ", exc=LATE)
	r = s["ws"].call(ASK, doctype="Purchase Receipt", name=n, reason="invoice came late")
	assert not r["needs_approval"] and len(r["later"]) >= 1
	s["ws"].submit("Purchase Receipt", n)
	run = run_of(item)[-1]["name"]
	cause = sql("select * from twob_ledger_cause where repost=%s", run)[0]
	assert (cause["voucher_no"], cause["user"], cause["reason"]) == (n, "ws@policy.test", "invoice came late")


def test_beyond_the_days_needs_another_person(admin, s, setup, item):
	n = pr(s, setup, item, 5)
	denied(s["chief"].call, OK, doctype="Purchase Receipt", name=n, exc=LATE)  # nothing asked yet
	assert s["ws"].call(ASK, doctype="Purchase Receipt", name=n, reason="found in the archive")["needs_approval"]
	denied(s["ws"].submit, "Purchase Receipt", n, exc=LATE)
	for who in ("ws", "wm", "accountant", "auditor", "chief_nas", "cfo_nas", "auditor_tb2"):
		denied(s[who].call, OK, doctype="Purchase Receipt", name=n)
	denied(admin.call, OK, doctype="Purchase Receipt", name=n)
	denied(s["ws"].submit, "Purchase Receipt", n, exc=LATE)
	s["chief"].call(OK, doctype="Purchase Receipt", name=n)
	s["ws"].submit("Purchase Receipt", n)
	assert docstatus(admin, "Purchase Receipt", n) == 1


def test_nobody_approves_an_own_late_entry(admin, s, setup, item):
	"""Chief Accountants do not enter receipts today, so owner and requester are set on the server."""
	r = python(f"""
from twob_ledger import late
def attempt(owner, asker, approver):
    doc=frappe.get_doc("Purchase Receipt", {pr(s, setup, item, 5)!r}); doc.db_set("owner", owner)
    doc=frappe.get_doc("Purchase Receipt", doc.name)
    frappe.set_user(asker); late._add(doc, "Requested", "test reason"); frappe.set_user(approver)
    try: late.approve_late_entry("Purchase Receipt", doc.name); out="approved"
    except frappe.PermissionError: out="refused"
    frappe.set_user("Administrator"); frappe.db.rollback(); return out
c, c2, w="chief@policy.test", "chief2@policy.test", "ws@policy.test"
print(json.dumps([attempt(c, w, c), attempt(w, c, c), attempt(w, w, c), attempt(c, c, c2)]))""")
	assert r == ["refused", "refused", "approved", "approved"]


def test_approval_covers_only_the_content_that_was_approved(admin, s, setup, item):
	n = pr(s, setup, item, 5)
	s["ws"].call(ASK, doctype="Purchase Receipt", name=n, reason="found in the archive")
	s["chief"].call(OK, doctype="Purchase Receipt", name=n)
	doc = s["ws"].get("Purchase Receipt", n)
	doc["items"][0].update(qty=7, received_qty=7, stock_qty=7)
	s["ws"].update("Purchase Receipt", n, {"items": doc["items"]})
	denied(s["ws"].submit, "Purchase Receipt", n, exc=LATE)


def test_no_other_path_posts_a_late_document(admin, s, setup, item):
	n = pr(s, setup, item, 5)
	doc = s["ws"].get("Purchase Receipt", n)
	paths = (
		lambda: s["ws"].update("Purchase Receipt", n, {"docstatus": 1}),
		lambda: s["ws"].call("frappe.client.submit", doc=doc),
		lambda: s["ws"].call("frappe.desk.form.save.savedocs", doc=json.dumps(doc), action="Submit"),
		lambda: s["ws"].insert({**{k: v for k, v in doc.items() if k not in ("name", "creation", "modified")}, "docstatus": 1}),
	)
	for p in paths:
		with pytest.raises(FrappeError):
			p()
	assert docstatus(admin, "Purchase Receipt", n) == 0


def test_final_approval_does_not_post_a_late_count_without_a_reason(admin, s, setup, item):
	adj = admin.get_list("Account", [["company", "=", COMPANY], ["account_type", "=", "Stock Adjustment"], ["is_group", "=", 0]], limit=1)[0]["name"]
	n = s["wm"].insert({"doctype": "Stock Reconciliation", "company": COMPANY, "purpose": "Stock Reconciliation", "posting_date": day(1),
	                    "posting_time": "09:00:00", "set_posting_time": 1, "expense_account": adj, "cost_center": setup["cc"],
	                    "items": [{"item_code": item, "warehouse": setup["stores"], "qty": 40, "valuation_rate": 10000}]})["name"]
	r = request(s["wm"], "Stock Reconciliation", n)
	approve(s["wm2"], r["request"])
	denied(approve, s["chief"], r["request"], exc=LATE)
	assert docstatus(admin, "Stock Reconciliation", n) == 0
	s["wm"].call(ASK, doctype="Stock Reconciliation", name=n, reason="count sheet found")
	approve(s["chief"], r["request"])
	assert docstatus(admin, "Stock Reconciliation", n) == 1


def test_cancellation_keeps_its_approval_and_names_the_cause(admin, s, setup):
	code = new_item(admin)
	first = receipt(s["ws"], setup, code, 5, day(1), "10:00:00")
	receipt(s["ws"], setup, code, 5, day(1), "11:00:00", rate=20000)
	issued = issue(s, setup, code, 2, day(1), "12:00:00")
	r = request(s["wm"], "Purchase Receipt", first, purpose="Cancel", comment="wrong supplier")
	approve(s["wm2"], r["request"]) if r["levels"] > 1 else None
	approve(s["chief"], r["request"])
	if docstatus(admin, "Purchase Receipt", first) != 2:
		s["wm"].call("frappe.client.cancel", doctype="Purchase Receipt", name=first)
	run = run_of(code)[-1]["name"]
	cause = sql("select * from twob_ledger_cause where repost=%s", run)[0]
	assert cause["action"] == "Cancel" and cause["voucher_no"] == first and cause["reason"] == "wrong supplier", cause
	run_reposts()
	rep = report(s["chief"], run)
	issue_doc = next(d for d in rep["documents"] if d["document"] == issued)
	assert sorted(x["difference"] for x in issue_doc["lines"]) == [-20000, 20000] and rep["stock_differs_from_gl"] == []


def test_repost_by_hand_is_refused(admin, item, setup):
	doc = {"doctype": "Repost Item Valuation", "based_on": "Item and Warehouse", "item_code": item, "warehouse": setup["stores"],
	       "company": COMPANY, "posting_date": day(1), "posting_time": "00:00:00"}
	before = len(run_of(item))
	with pytest.raises(FrappeError) as e:
		admin.submit("Repost Item Valuation", admin.insert(doc)["name"])
	assert e.value.exc_type == LATE, e.value
	assert len([r for r in run_of(item) if r["status"] == "Completed"]) <= before
