"""Security baseline audit, probes part 2 (audit-run1 only): background report, API key after disabling,
who may disable and enable accounts, approval rule disabled while a request is pending."""
import json, sys, time, subprocess, pathlib
sys.path.insert(0, "/Users/zokir/Documents/Projects/2B/tests/lib")
from frappe_client import Frappe, FrappeError, SITE  # noqa: E402

PWD, D = "Test-Only-Pass1!", "policy.test"
C1, C2 = "2B Test Co", "2B Second Co"
u = lambda k: f"{k}@{D}"  # noqa: E731
admin = Frappe()
S = {}
def s(k):
	if k not in S:
		S[k] = Frappe(user=u(k), pwd=PWD)
	return S[k]
def out(n, verdict, what, detail=""):
	print(f"[{n:>2}] {verdict:<5} {what}" + (f" | {str(detail)[:260]}" if detail else ""), flush=True)
def server(code):
	r = subprocess.run(["docker", "exec", "-i", "-w", "/home/frappe/frappe-bench/sites", "twob-dev-backend-1", "../env/bin/python", "-"], text=True,
		capture_output=True, input=f"import frappe,json;frappe.init('{SITE}');frappe.connect();frappe.set_user('Administrator')\n{code}\nfrappe.db.commit()")
	return (r.stdout.strip() or r.stderr.strip()[-300:])

# ------------------------------------------------ 12: API key after disabling
victim = u("sales")
key, secret = "auditprobekey", "audit-probe-secret-1"
print("[12] INFO  a key that existed before, written into the database from the server console (the application lets nobody make one):",
      server(f"from frappe.utils.password import set_encrypted_password;frappe.db.set_value('User','{victim}','api_key','{key}');set_encrypted_password('User','{victim}','{secret}','api_secret');print('written')"))
tok = Frappe.with_token(key, secret)
try:
	out(12, "INFO", f"key works before disabling: {tok.call('frappe.auth.get_logged_user')}")
except FrappeError as e:
	out(12, "INFO", "key does not work even before disabling", e.message[:120])
ws_before = s("sales")
s("sysadmin").call("frappe.client.set_value", doctype="User", name=victim, fieldname="enabled", value=0)
out(12, "INFO", "one 2B System Administrator disabled the account")
for what, fn in (("API key after disabling", lambda: tok.call("frappe.auth.get_logged_user")),
                 ("API key: list of quotations after disabling", lambda: tok.get_list("Quotation", limit=1)),
                 ("old session after disabling", lambda: ws_before.call("frappe.auth.get_logged_user"))):
	try:
		r = fn()
		out(12, "OPEN", what, r)
	except FrappeError as e:
		out(12, "SAFE", what, f"refused: {e.status} {e.exc_type} {e.message[:100]}")

# ------------------------------------------------ 3: who may disable or enable an account
def try_set(who, target, value, n=3):
	try:
		s(who).call("frappe.client.set_value", doctype="User", name=u(target), fieldname="enabled", value=value)
		out(n, "OPEN", f"{who} sets enabled={value} on {target}", f"now {admin.get('User', u(target))['enabled']}")
	except FrappeError as e:
		out(n, "SAFE", f"{who} sets enabled={value} on {target}", f"refused: {e.status} {e.exc_type} {e.message[:120]}")
try_set("coadmin", "hrm_tb2", 0)          # company administrator of company 1, user of company 2
try_set("coadmin", "hrm2", 0)             # same company
try_set("accountant", "chief", 0)          # business role
try_set("sysadmin", "accountant2", 1)     # re-enable the account disabled in part 1, roles unchanged
roles = [r["role"] for r in admin.get("User", u("accountant2"))["roles"]]
out(3, "INFO", f"accountant2 after re-enabling by one person: enabled {admin.get('User', u('accountant2'))['enabled']}, roles {roles}")
try_set("sysadmin", "sysadmin2", 0)       # one administrator disables the other
try:
	s("sysadmin").call("twob_core.access.request_access_change", user=u("hrm2"), reason="audit probe", add_roles=["2B HR Staff"])
	out(3, "INFO", "with the second administrator disabled, a request for an access change can still be filed (it needs a second person to decide)")
except FrappeError as e:
	out(3, "INFO", "with the second administrator disabled, a request is refused", e.message[:150])
print("[ 3] INFO  ", server(f"print(json.loads(json.dumps(__import__('twob_core.readiness',fromlist=['x']).problems())))")[:400])
try_set("sysadmin", "sysadmin2", 1)

# ------------------------------------------------ 10: approval rule disabled while a request is pending
RULE = "TB2 G51 payments"
def switch(enabled):
	if not admin.exists("TwoB Approval Rule", [["name", "=", RULE]]):
		s("sysadmin2").insert({"doctype": "TwoB Approval Rule", "rule_name": RULE, "company": C2, "document_type": "Payment Entry",
		                       "enabled": 1, "submit_on_final_approval": 1, "levels": [{"approver_role": "2B Director"}]})
	elif admin.get("TwoB Approval Rule", RULE)["enabled"] != enabled:
		s("sysadmin2").update("TwoB Approval Rule", RULE, {"enabled": enabled})
	else:
		return
	s("sysadmin").call("twob_core.dual_control.activate", doctype="TwoB Approval Rule", name=RULE)
switch(1)
cash2 = admin.get_list("Account", [["company", "=", C2], ["is_group", "=", 0], ["account_type", "=", "Cash"]], limit=1)[0]["name"]
acc = s("accountant_tb2")
pe = acc.insert({"doctype": "Payment Entry", "payment_type": "Pay", "company": C2, "posting_date": "2026-12-10", "party_type": "Supplier",
                 "party": "C3 Supplier", "paid_amount": 900_000_000, "received_amount": 900_000_000, "paid_from": cash2,
                 "reference_no": f"AUDIT-R{int(time.time())}", "reference_date": "2026-12-10"})["name"]
req = acc.call("twob_core.approvals.engine.request_approval", doctype="Payment Entry", name=pe, purpose="Submit")
out(10, "INFO", f"payment {pe} of 900 million sent for approval under rule {RULE}", req)
switch(0)
out(10, "INFO", f"rule disabled by two persons; rule now enabled={admin.get('TwoB Approval Rule', RULE)['enabled']}")
rq = req.get("request") if isinstance(req, dict) else req
try:
	r = s("director_tb2").call("twob_core.approvals.engine.approve", request=rq, comment="audit probe")
	ds = admin.get("Payment Entry", pe)["docstatus"]
	out(10, "INFO" if ds == 0 else "OPEN", f"director approves the request after the rule was disabled: answer {r}, docstatus {ds}")
except FrappeError as e:
	out(10, "SAFE", "director approves the request after the rule was disabled", f"refused: {e.status} {e.exc_type} {e.message[:160]}")
try:
	acc.submit("Payment Entry", pe)
	out(10, "OPEN", "accountant submits the payment after the rule was disabled", admin.get("Payment Entry", pe)["docstatus"])
except FrappeError as e:
	out(10, "SAFE", "accountant submits the payment after the rule was disabled", f"refused: {e.status} {e.exc_type} {e.message[:160]}")
out(10, "INFO", f"final docstatus of {pe}: {admin.get('Payment Entry', pe)['docstatus']}; GL rows: {len(admin.get_list('GL Entry', [['voucher_no', '=', pe]]))}")
print("[ 9] INFO   audit chain and protection gaps at the end:", server("from twob_core import audit;e,p=audit._verify();print(e,len(p),audit.protection_gaps())"))
