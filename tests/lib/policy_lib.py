"""Shared constants and helpers for tests/policy (imported by its conftest and test modules)."""
import itertools
import time

from frappe_client import FrappeError

COMPANY, ABBR = "2B Test Co", "TBT"
COMPANY2, ABBR2 = "2B Second Co", "TB2"
PWD = "Test-Only-Pass1!"  # local dev test users only
DOMAIN = "policy.test"

USERS = {
	"sysadmin": (["2B System Administrator"], {}),
	"coadmin": (["2B Company Administrator"], {"Company": [COMPANY]}),
	"director": (["2B Director"], {"Company": [COMPANY]}),
	"cfo": (["2B Chief Financial Officer"], {"Company": [COMPANY]}),
	"chief": (["2B Chief Accountant"], {"Company": [COMPANY]}),
	"chief2": (["2B Chief Accountant"], {"Company": [COMPANY]}),
	"chiefdir": (["2B Chief Accountant", "2B Director"], {"Company": [COMPANY]}),
	"accountant": (["2B Accountant"], {"Company": [COMPANY]}),
	"accountant2": (["2B Accountant"], {"Company": [COMPANY]}),
	"procurement": (["2B Procurement Manager"], {"Company": [COMPANY]}),
	"sales": (["2B Sales Manager"], {"Company": [COMPANY]}),
	"wm": (["2B Warehouse Manager"], {"Company": [COMPANY], "Warehouse": [f"Stores - {ABBR}", f"Work In Progress - {ABBR}"]}),
	"wm2": (["2B Warehouse Manager"], {"Company": [COMPANY], "Warehouse": [f"Stores - {ABBR}", f"Work In Progress - {ABBR}"]}),
	"ws": (["2B Warehouse Staff"], {"Company": [COMPANY], "Warehouse": [f"Stores - {ABBR}", f"Work In Progress - {ABBR}"]}),
	"ws_nowh": (["2B Warehouse Staff"], {"Company": [COMPANY]}),
	"hrm": (["2B HR Manager"], {"Company": [COMPANY]}),
	"auditor": (["2B Auditor"], {"Company": [COMPANY]}),
	"api": (["2B Integration User"], {"Company": [COMPANY]}),
	"accountant_tb2": (["2B Accountant"], {"Company": [COMPANY2]}),
	"director_tb2": (["2B Director"], {"Company": [COMPANY2]}),
}

_seq = itertools.count(int(time.time()) % 100000)


def uniq(prefix):
	return f"{prefix}-{next(_seq)}"


def ensure(f, doctype, filters, doc):
	if not f.exists(doctype, filters):
		return f.insert({"doctype": doctype, **doc})


def one(f, doctype, filters):
	rows = f.get_list(doctype, filters, ["name"], limit=1)
	assert rows, f"missing {doctype} {filters}"
	return rows[0]["name"]


# --------------------------------------------------------------------------- helpers

ENGINE = "twob_core.approvals.engine."


def request(sess, doctype, name, purpose="Submit"):
	return sess.call(ENGINE + "request_approval", doctype=doctype, name=name, purpose=purpose)


def approve(sess, req, comment=None):
	return sess.call(ENGINE + "approve", request=req, comment=comment)


def reject(sess, req, reason="not justified"):
	return sess.call(ENGINE + "reject", request=req, reason=reason)


def status(sess, doctype, name):
	return sess.call(ENGINE + "get_status", doctype=doctype, name=name)


def denied(fn, *a, exc=None, **kw):
	"""Call must fail with 403 (or the given exception type). Returns the FrappeError."""
	try:
		fn(*a, **kw)
	except FrappeError as e:
		if exc:
			assert e.exc_type == exc, f"expected {exc}, got {e}"
		else:
			assert e.status in (403, 417) or "Permission" in e.exc_type, f"expected denial, got {e}"
		return e
	raise AssertionError("call was not denied")


def gl(admin, voucher):
	return admin.get_list("GL Entry", [["voucher_no", "=", voucher], ["is_cancelled", "=", 0]], ["name"])


def docstatus(admin, doctype, name):
	return admin.get(doctype, name)["docstatus"]


def logs(admin, doctype, name):
	return [r["action"] for r in admin.get_list("TwoB Approval Log", [["reference_doctype", "=", doctype],
	        ["reference_name", "=", name]], ["action", "timestamp", "name"], limit=0)]


def payment(sess, setup, amount=1_000_000, company=COMPANY, cash=None, ptype="Pay"):
	party = {"party_type": "Supplier", "party": "C3 Supplier"} if ptype == "Pay" else {"party_type": "Customer", "party": "P Customer"}
	acct = cash or setup["cash"]
	d = {"doctype": "Payment Entry", "payment_type": ptype, "company": company, "posting_date": "2026-12-10",
	     **party, "paid_amount": amount, "received_amount": amount,
	     "reference_no": uniq("REF"), "reference_date": "2026-12-10"}
	d["paid_from" if ptype == "Pay" else "paid_to"] = acct
	return sess.insert(d)["name"]


def purchase_invoice(sess, amount, company=COMPANY, cost_center=None, currency=None, rate=None):
	d = {"doctype": "Purchase Invoice", "company": company, "supplier": "C3 Supplier", "posting_date": "2026-12-10",
	     "set_posting_time": 1, "bill_no": uniq("BILL"),
	     "items": [{"item_code": "C3-SERVICE", "qty": 1, "rate": amount, **({"cost_center": cost_center} if cost_center else {})}]}
	if cost_center:
		d["cost_center"] = cost_center
	if currency:
		d.update({"currency": currency, "conversion_rate": rate})
	return sess.insert(d)["name"]


def journal(sess, setup, amount=1_000_000, **extra):
	return sess.insert({"doctype": "Journal Entry", "company": COMPANY, "posting_date": "2026-12-10", **extra,
	                    "accounts": [{"account": setup["expense"], "debit_in_account_currency": amount, "cost_center": setup["cc"]},
	                                 {"account": setup["cash"], "credit_in_account_currency": amount, "cost_center": setup["cc"]}]})["name"]
