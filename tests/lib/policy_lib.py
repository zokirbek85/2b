"""Shared constants and helpers for tests/policy (imported by its conftest and test modules)."""
import ast
import contextlib
import itertools
import json
import os
import subprocess
import time

from frappe_client import FrappeError

COMPANY, ABBR = "2B Test Co", "TBT"
COMPANY2, ABBR2 = "2B Second Co", "TB2"
COMPANY3, ABBR3 = "A2 NAS Test Co", "A2N"  # reset by twob_uz.tests.chart_company (A2)
PWD = "Test-Only-Pass1!"  # local dev test users only
DOMAIN = "policy.test"

# sysadmin and sysadmin2 are created by the console bootstrap (bench execute); everyone else is
# granted roles and permissions through dual-authorized access changes (sysadmin requests,
# sysadmin2 approves).
BOOTSTRAP_ADMINS = ("sysadmin", "sysadmin2")
USERS = {
	"sysadmin": (["2B System Administrator"], {}),
	"sysadmin2": (["2B System Administrator"], {}),
	"hrm2": (["2B HR Manager"], {"Company": [COMPANY]}),
	"hrs": (["2B HR Staff"], {"Company": [COMPANY]}),
	"coadmin": (["2B Company Administrator"], {"Company": [COMPANY]}),
	"coadmin2": (["2B Company Administrator"], {"Company": [COMPANY]}),
	"coadmin_tb2": (["2B Company Administrator"], {"Company": [COMPANY2]}),
	"auditor_tb2": (["2B Auditor"], {"Company": [COMPANY2]}),
	"director": (["2B Director"], {"Company": [COMPANY]}),
	"cfo": (["2B Chief Financial Officer"], {"Company": [COMPANY]}),
	"chief": (["2B Chief Accountant"], {"Company": [COMPANY]}),
	"chief2": (["2B Chief Accountant"], {"Company": [COMPANY]}),
	"chiefdir": (["2B Chief Accountant", "2B Director"], {"Company": [COMPANY]}),
	"chiefcfo": (["2B Chief Accountant", "2B Chief Financial Officer"], {"Company": [COMPANY]}),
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
	"hrm_tb2": (["2B HR Manager"], {"Company": [COMPANY2]}),
	"chief_nas": (["2B Chief Accountant"], {"Company": [COMPANY3]}),
	"cfo_nas": (["2B Chief Financial Officer"], {"Company": [COMPANY3]}),
	"accountant_nas": (["2B Accountant"], {"Company": [COMPANY3]}),
}

# unique per run and per process: consecutive runs started seconds apart must not reuse names
_run = f"{int(time.time() * 1000) % 10**8:08d}{os.getpid() % 100:02d}"
_seq = itertools.count(1)


def uniq(prefix):
	return f"{prefix}-{_run}{next(_seq):03d}"


def ensure(f, doctype, filters, doc):
	if not f.exists(doctype, filters):
		return f.insert({"doctype": doctype, **doc})


def one(f, doctype, filters):
	rows = f.get_list(doctype, filters, ["name"], limit=1)
	assert rows, f"missing {doctype} {filters}"
	return rows[0]["name"]


# --------------------------------------------------------------------------- helpers

ENGINE = "twob_core.approvals.engine."


def request(sess, doctype, name, purpose="Submit", comment=None):
	return sess.call(ENGINE + "request_approval", doctype=doctype, name=name, purpose=purpose, comment=comment)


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


# --------------------------------------------------------------------------- console / access / config helpers

BACKEND = os.environ.get("TWOB_BACKEND_CONTAINER", "twob-dev-backend-1")
DB_CONTAINER = os.environ.get("TWOB_DB_CONTAINER", "twob-dev-db-1")


def bench_execute(site, method, **kwargs):
	"""Run a server-side function from the console (local dev stack only)."""
	out = subprocess.run(["docker", "exec", BACKEND, "bench", "--site", site, "execute", method, "--kwargs", repr(kwargs)],
	                     capture_output=True, text=True, timeout=300)
	assert out.returncode == 0, out.stderr[-2000:]
	return out.stdout.strip()


def bench_set_config(site, key, value):
	cmd = ["docker", "exec", BACKEND, "bench", "--site", site, "set-config", key, value]
	out = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
	assert out.returncode == 0, out.stderr[-2000:]


def restart_backend(timeout=90):
	"""Web workers cache site_config: a changed key takes effect after the backend restarts."""
	import urllib.request

	from frappe_client import BASE, SITE

	subprocess.run(["docker", "restart", BACKEND], capture_output=True, check=True, timeout=120)
	end = time.time() + timeout
	while time.time() < end:
		try:
			req = urllib.request.Request(f"{BASE}/api/method/ping", headers={"Host": SITE})
			if urllib.request.urlopen(req, timeout=3).status == 200:
				return
		except Exception:
			pass
		time.sleep(1)
	raise AssertionError("backend did not come back")


def access_change(requester, approver, user, reason="test setup", add_roles=(), remove_roles=(), add_permissions=(),
                  remove_permissions=()):
	r = requester.call("twob_core.access.request_access_change", user=user, reason=reason, add_roles=list(add_roles),
	                   remove_roles=list(remove_roles), add_permissions=list(add_permissions),
	                   remove_permissions=list(remove_permissions))
	return approver.call("twob_core.access.approve_access_change", name=r["name"], comment="ok")


def create_from_console(email, first_name, roles):
	"""Test user with ERPNext's own roles (the application refuses to grant those, G41)."""
	from frappe_client import SITE

	bench_execute(SITE, "twob_core.tests.standard_users.create", email=email, first_name=first_name, password=PWD, roles=roles)


def own_password(user, password=PWD):
	"""The owner sets the password (see twob_core.tests.standard_users.set_password)."""
	from frappe_client import SITE

	bench_execute(SITE, "twob_core.tests.standard_users.set_password", email=user, password=password)


def activate(sess, doctype, name):
	return sess.call("twob_core.dual_control.activate", doctype=doctype, name=name)


def ensure_rule(creator, activator, spec):
	"""Create (or update) a rule as `creator` and have `activator` activate it (dual control)."""
	name = spec["rule_name"]
	if not creator.exists("TwoB Approval Rule", [["name", "=", name]]):
		creator.insert({"doctype": "TwoB Approval Rule", **spec})
	if creator.get("TwoB Approval Rule", name)["activation_status"] != "Active":
		activate(activator, "TwoB Approval Rule", name)


# --------------------------------------------------------------------------- outgoing mail (G50)

MAIL = "twob_core.mail_control."


def mail_change(s, name, box, **values):
	"""An outgoing account changes only by two System Administrators: one requests, the other approves."""
	r = s["sysadmin"].call(MAIL + "request_mail_change", account=name, reason="test mailbox", values={
		"email_id": f"noreply@{DOMAIN}", "enable_outgoing": 1, "default_outgoing": 1, "smtp_server": "host.docker.internal",
		"smtp_port": box.port, "use_tls": 0, "use_ssl_for_outgoing": 0, "no_smtp_authentication": 1, **values})
	return s["sysadmin2"].call(MAIL + "approve_mail_change", name=r["name"], comment="ok")


@contextlib.contextmanager
def mail_account(admin, s, box, name="G45 Test Mailbox"):
	"""A working outgoing account for the test; switched off afterwards, not deleted (the audit trail refers to it)."""
	mail_change(s, name, box)
	try:
		yield name
	finally:
		mail_change(s, name, box, enable_outgoing=0, default_outgoing=0)
