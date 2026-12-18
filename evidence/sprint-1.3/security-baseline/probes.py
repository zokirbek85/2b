"""Security baseline audit G40–G55: probes for attack scenarios that the regression does not cover one to one.
Read and attack only; run on the throw-away site audit-run1 after the full regression, with its test users.
Prints one line per attempt: SAFE (refused or nothing given), LEAK / OPEN (something given), INFO.
Changes made on purpose: one draft payment of company 2, API keys and disabling of accountant2 (test user)."""
import json, os, sys, time, uuid, subprocess, pathlib
ROOT = pathlib.Path("/Users/zokir/Documents/Projects/2B")
sys.path.insert(0, str(ROOT / "tests/lib"))
from frappe_client import Frappe, FrappeError, SITE  # noqa: E402
import requests  # noqa: E402

PWD, D = "Test-Only-Pass1!", "policy.test"
C1, C2, A2 = "2B Test Co", "2B Second Co", "TB2"
u = lambda k: f"{k}@{D}"  # noqa: E731
results = []


def out(scenario, what, verdict, detail=""):
	results.append((scenario, what, verdict))
	print(f"[{scenario:>2}] {verdict:<5} {what}" + (f" | {str(detail)[:220]}" if detail else ""), flush=True)


def attempt(scenario, what, fn, leak_if=lambda r: bool(r)):
	try:
		r = fn()
	except FrappeError as e:
		return out(scenario, what, "SAFE", f"refused: HTTP {e.status} {e.exc_type} {e.message[:120]}")
	except Exception as e:  # noqa: BLE001
		return out(scenario, what, "INFO", f"error {type(e).__name__}: {e}")
	out(scenario, what, "LEAK" if leak_if(r) else "SAFE", r if leak_if(r) else f"nothing given: {str(r)[:80]}")


def bench(method, **kw):
	a = ["docker", "exec", "twob-dev-backend-1", "bench", "--site", SITE, "execute", method]
	if kw:
		a += ["--kwargs", json.dumps(kw)]
	return subprocess.run(a, capture_output=True, text=True).stdout.strip().splitlines()[-1:]


admin = Frappe()
s = {k: Frappe(user=u(k), pwd=PWD) for k in ("accountant", "accountant_tb2", "sysadmin", "ws", "chief")}

# ---------------------------------------------------------------- 1 and 7: another company, every interface
cash2 = admin.get_list("Account", [["company", "=", C2], ["is_group", "=", 0], ["account_type", "=", "Cash"]], limit=1)[0]["name"]
ref = "AUDIT-" + uuid.uuid4().hex[:8]
doc2 = s["accountant_tb2"].insert({"doctype": "Payment Entry", "payment_type": "Pay", "company": C2, "posting_date": "2026-12-10",
                                   "party_type": "Supplier", "party": "C3 Supplier", "paid_amount": 777_123, "received_amount": 777_123,
                                   "paid_from": cash2, "reference_no": ref, "reference_date": "2026-12-10"})["name"]
out(1, f"draft payment of company 2 created by its accountant: {doc2}, reference {ref}, amount 777123", "INFO")
a = s["accountant"]
H = {"Host": SITE, "Connection": "close"}
has = lambda r: doc2 in json.dumps(r) or ref in json.dumps(r) or "777123" in json.dumps(r).replace(",", "").replace(".0", "")  # noqa: E731
attempt(1, "REST /api/resource get", lambda: a.get("Payment Entry", doc2))
attempt(1, "frappe.client.get", lambda: a.call("frappe.client.get", doctype="Payment Entry", name=doc2))
attempt(1, "frappe.client.get_value", lambda: a.call("frappe.client.get_value", doctype="Payment Entry", filters={"name": doc2}, fieldname=["paid_amount", "reference_no"]))
attempt(1, "get_list by name", lambda: a.get_list("Payment Entry", [["name", "=", doc2]], ["name", "paid_amount"]))
attempt(1, "get_list by reference", lambda: a.get_list("Payment Entry", [["reference_no", "=", ref]], ["name"]))
attempt(1, "get_count with company filter", lambda: a.call("frappe.client.get_count", doctype="Payment Entry", filters=[["company", "=", C2]]))
attempt(1, "reportview group by company", lambda: a.call("frappe.desk.listview.get_group_by_count", doctype="Payment Entry", current_filters=[], field="company"), leak_if=lambda r: C2 in json.dumps(r))
attempt(1, "search_link", lambda: a.call("frappe.desk.search.search_link", doctype="Payment Entry", txt=doc2), leak_if=has)
attempt(1, "search_widget by reference", lambda: a.call("frappe.desk.search.search_widget", doctype="Payment Entry", txt=ref), leak_if=has)
attempt(1, "global search", lambda: a.call("frappe.utils.global_search.search", text=ref), leak_if=has)
attempt(1, "form load getdoc", lambda: a.call("frappe.desk.form.load.getdoc", doctype="Payment Entry", name=doc2), leak_if=has)
attempt(1, "timeline / docinfo", lambda: a.call("frappe.desk.form.load.get_docinfo", doctype="Payment Entry", name=doc2), leak_if=has)
attempt(1, "comments of the document", lambda: a.get_list("Comment", [["reference_name", "=", doc2]], ["name", "content"]))
attempt(1, "attachments of the document", lambda: a.get_list("File", [["attached_to_name", "=", doc2]], ["name"]))
attempt(7, "change history (Version)", lambda: a.get_list("Version", [["docname", "=", doc2]], ["name", "data"]))
attempt(7, "approval log", lambda: a.get_list("TwoB Approval Log", [["reference_name", "=", doc2]], ["name"]))
attempt(4, "approval requests", lambda: a.get_list("TwoB Approval Request", [["reference_name", "=", doc2]], ["name"]))
for path, params in (("/printview", {"doctype": "Payment Entry", "name": doc2}),
                     ("/api/method/frappe.utils.print_format.download_pdf", {"doctype": "Payment Entry", "name": doc2}),
                     ("/api/method/frappe.www.printview.get_html_and_style", {"doc": "Payment Entry", "name": doc2})):
	r = a.s.get(a.base + path, params=params)
	body = r.content.decode("utf-8", "replace")
	leak = r.status_code < 400 and (ref in body or "777" in body)
	out(1, f"print {path} (HTTP {r.status_code})", "LEAK" if leak else "SAFE", body[:120] if leak else "")
attempt(1, "export_query csv with name filter", lambda: a.s.post(a.base + "/api/method/frappe.desk.reportview.export_query", data={
	"doctype": "Payment Entry", "file_format_type": "CSV", "fields": json.dumps(["`tabPayment Entry`.`name`", "`tabPayment Entry`.`paid_amount`"]),
	"filters": json.dumps([["Payment Entry", "name", "=", doc2]]), "title": "x"}).text, leak_if=lambda t: doc2 in t)
attempt(1, "report General Ledger for company 2", lambda: a.call("frappe.desk.query_report.run", report_name="General Ledger",
	filters={"company": C2, "from_date": "2026-01-01", "to_date": "2026-12-31", "group_by": "Group by Voucher (Consolidated)"}),
	leak_if=lambda r: bool(r and r.get("result")) and any(isinstance(x, dict) and x.get("account") for x in r["result"]))

# ---------------------------------------------------------------- 6: background job with the rights of another company
def prepared():
	r = s["accountant_tb2"].call("frappe.desk.query_report.background_enqueue_run", report_name="General Ledger",
		filters=json.dumps({"company": C1, "from_date": "2026-01-01", "to_date": "2026-12-31", "group_by": "Group by Voucher (Consolidated)"}))
	name = r["name"]
	for _ in range(60):
		st = s["accountant_tb2"].call("frappe.client.get_value", doctype="Prepared Report", filters={"name": name}, fieldname=["status", "error_message"])
		if st["status"] in ("Completed", "Error", "Failed"):
			break
		time.sleep(2)
	if st["status"] != "Completed":
		return {"status": st["status"], "error": (st.get("error_message") or "")[-150:]}
	data = s["accountant_tb2"].call("frappe.core.doctype.prepared_report.prepared_report.get_completed_prepared_report",
		filters=json.dumps({"company": C1}), user=u("accountant_tb2"), report_name="General Ledger")
	return {"status": st["status"], "result": data}
attempt(6, "prepared report (background job) General Ledger of company 1 by the accountant of company 2", prepared,
	leak_if=lambda r: bool(r) and "account" in json.dumps(r.get("result")))
attempt(6, "queue an arbitrary function as a job", lambda: s["accountant_tb2"].call("frappe.utils.background_jobs.enqueue", method="frappe.client.get_list", doctype="Payment Entry"))
attempt(6, "run a doc method as a job (run_doc_method)", lambda: s["accountant_tb2"].call("run_doc_method", dt="Payment Entry", dn=doc2, method="submit"),
	leak_if=lambda r: True)

# ---------------------------------------------------------------- 9: remove the audit triggers without database rights
sa = s["sysadmin"]
out(9, "roles of the 2B System Administrator: " + str(sorted(x["role"] for x in admin.get("User", u("sysadmin"))["roles"])), "INFO")
for typ, code in (("SQL", "DROP TRIGGER twob_log_no_update"), ("SQL", "DELETE FROM `tabTwoB Approval Log` LIMIT 1"),
                  ("Python", "frappe.db.sql('DROP TRIGGER twob_log_no_delete')"), ("Python", "frappe.db.sql_ddl('DROP TRIGGER twob_log_no_delete')")):
	attempt(9, f"System Console {typ}: {code}", lambda: sa.call("frappe.desk.doctype.system_console.system_console.execute_code",
		doc=json.dumps({"doctype": "System Console", "type": typ, "console": code, "commit": 1})),
		leak_if=lambda r: bool(r) and "Traceback" not in (r.get("output") or "") and "rror" not in (r.get("output") or ""))
attempt(9, "Server Script that drops a trigger", lambda: sa.insert({"doctype": "Server Script", "name": "audit probe", "script_type": "API",
	"api_method": "audit_probe", "script": "frappe.db.sql('DROP TRIGGER twob_log_no_update')"}))
attempt(9, "Query Report with DDL", lambda: sa.insert({"doctype": "Report", "report_name": "audit probe", "ref_doctype": "ToDo",
	"report_type": "Query Report", "is_standard": "No", "query": "DROP TRIGGER twob_log_no_update"}))
attempt(9, "Administrator over the web, site with twob_admin_web_access=allow (test site)", lambda: admin.call("frappe.desk.doctype.system_console.system_console.execute_code",
	doc=json.dumps({"doctype": "System Console", "type": "SQL", "console": "DROP TRIGGER twob_log_no_update", "commit": 1})),
	leak_if=lambda r: bool(r) and "Traceback" not in (r.get("output") or ""))
out(9, "protection gaps after the attempts: " + str(bench("twob_core.audit.protection_gaps")), "INFO")

# ---------------------------------------------------------------- 11: warehouse limits with a wrong value
w = s["ws"]
def receipt(wh):
	return w.insert({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "company": C1,
		"items": [{"item_code": admin.get_list("Item", [["is_stock_item", "=", 1]], limit=1)[0]["name"], "qty": 1, "t_warehouse": wh, "basic_rate": 1}]})["name"]
attempt(11, "warehouse staff of company 1: receipt into a warehouse of company 2", lambda: receipt(f"Stores - {A2}"))
attempt(11, "warehouse staff: receipt into a warehouse that does not exist", lambda: receipt("Nowhere - TBT"))
attempt(11, "warehouse staff: receipt into an own warehouse in other spelling", lambda: receipt("stores - tbt"))
attempt(11, "warehouse staff adds a warehouse to the own limits", lambda: w.insert({"doctype": "User Permission", "user": u("ws"), "allow": "Warehouse", "for_value": "Finished Goods - TBT"}))

# ---------------------------------------------------------------- 12: disabled account, old session, API key
victim = "accountant2"
v = Frappe(user=u(victim), pwd=PWD)
try:
	keys = v.call("frappe.core.doctype.user.user.generate_keys", user=u(victim))
	key = v.call("frappe.client.get_value", doctype="User", filters={"name": u(victim)}, fieldname="api_key")["api_key"]
	out(12, "the owner made own API keys", "INFO")
except FrappeError as e:
	keys, key = None, None
	out(12, "the owner could not make own API keys", "INFO", e.message[:120])
tok = Frappe.with_token(key, keys["api_secret"]) if keys else None
before = len(v.get_list("Payment Entry", [["company", "=", C1]], limit=1))
out(12, f"before disabling: session and key work (list gives {before} row)", "INFO")
try:
	sa.call("frappe.client.set_value", doctype="User", name=u(victim), fieldname="enabled", value=0)
	how = "the 2B System Administrator disabled the account in the desk"
except FrappeError as e:
	out(12, "the 2B System Administrator may not disable an account directly", "INFO", e.message[:150])
	r = subprocess.run(["docker", "exec", "-i", "-w", "/home/frappe/frappe-bench/sites", "twob-dev-backend-1", "../env/bin/python", "-"], text=True, capture_output=True,
		input=f"import frappe;frappe.init('{SITE}');frappe.connect();frappe.set_user('Administrator');d=frappe.get_doc('User','{u(victim)}');d.enabled=0;d.save();frappe.db.commit();print('disabled',frappe.db.get_value('User',d.name,'enabled'))")
	how = "disabled with the user form logic from the server console (" + (r.stdout.strip() or r.stderr.strip()[-200:]) + ")"
out(12, how, "INFO")
attempt(12, "old browser session after disabling", lambda: v.get_list("Payment Entry", [["company", "=", C1]], limit=1))
attempt(12, "old session: who am I", lambda: v.call("frappe.auth.get_logged_user"), leak_if=lambda r: r == u(victim))
if tok:
	attempt(12, "API key after disabling", lambda: tok.get_list("Payment Entry", [["company", "=", C1]], limit=1))
attempt(12, "new sign-in after disabling", lambda: Frappe(user=u(victim), pwd=PWD).call("frappe.auth.get_logged_user"), leak_if=lambda r: True)

print("\nSUMMARY", {k: sum(1 for r in results if r[2] == k) for k in ("SAFE", "LEAK", "OPEN", "INFO")})
