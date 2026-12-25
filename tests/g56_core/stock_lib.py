"""Stock helpers for the G56 M1-A' repost test: items, receipts, issues, counts, the hourly repost job and the GL of a
voucher. Moved verbatim on 2026-12-25 from the proof's tests/g56/g56_lib.py (now poc/g56-ledger-proof/tests/), so
that the accepted M1-A' tests no longer load anything from the proof. None of these functions uses the proof app."""
import json
import subprocess

from frappe_client import SITE
from policy_lib import BACKEND, COMPANY, approve, request, uniq

RATE = 10000


def python(code, *args, timeout=600):
	"""Run code in the site's console; the last line it prints is JSON."""
	head = f"import sys,json,frappe\nfrappe.init('{SITE}');frappe.connect()\n"
	out = subprocess.run(["docker", "exec", "-i", "-w", "/home/frappe/frappe-bench/sites", BACKEND, "../env/bin/python", "-", *args],
	                     input=head + code, capture_output=True, text=True, timeout=timeout)
	assert out.returncode == 0, out.stderr[-3000:]
	return json.loads(out.stdout.strip().splitlines()[-1])


def sql(query, *values):
	return python(f"r=frappe.db.sql({query!r}, {values!r}, as_dict=True);frappe.db.rollback()\nprint(json.dumps(r, default=str))")


def new_item(admin):
	code = uniq("G56")
	admin.insert({"doctype": "Item", "item_code": code, "item_name": code, "item_group": "Products", "stock_uom": "Nos",
	              "is_stock_item": 1, "valuation_rate": RATE})
	return code


def receipt(sess, setup, item, qty, date, time, rate=RATE, submit=True):
	n = sess.insert({"doctype": "Purchase Receipt", "company": COMPANY, "supplier": "C3 Supplier", "posting_date": date, "posting_time": time,
	                 "set_posting_time": 1, "items": [{"item_code": item, "qty": qty, "rate": rate, "warehouse": setup["stores"], "cost_center": setup["cc"]}]})["name"]
	if submit:
		sess.submit("Purchase Receipt", n)
	return n


def issue(s, setup, item, qty, date, time, who="wm"):
	n = s[who].insert({"doctype": "Stock Entry", "company": COMPANY, "stock_entry_type": "Material Issue", "purpose": "Material Issue",
	                   "posting_date": date, "posting_time": time, "set_posting_time": 1,
	                   "items": [{"item_code": item, "qty": qty, "s_warehouse": setup["stores"], "cost_center": setup["cc"]}]})["name"]
	r = request(s[who], "Stock Entry", n)
	for u in ("wm2", "chief", "director"):
		if (r.get("status") or "") == "Approved":
			break
		try:
			r = approve(s[u], r.get("request") or r.get("name"))
		except Exception as e:
			print("approve", u, e)
	return n


def count(admin, s, setup, item, qty, date, time):
	adj = admin.get_list("Account", [["company", "=", COMPANY], ["account_type", "=", "Stock Adjustment"], ["is_group", "=", 0]], limit=1)[0]["name"]
	n = s["wm"].insert({"doctype": "Stock Reconciliation", "company": COMPANY, "purpose": "Stock Reconciliation", "posting_date": date,
	                    "posting_time": time, "set_posting_time": 1, "expense_account": adj, "cost_center": setup["cc"],
	                    "items": [{"item_code": item, "warehouse": setup["stores"], "qty": qty, "valuation_rate": RATE}]})["name"]
	r = request(s["wm"], "Stock Reconciliation", n)
	approve(s["wm2"], r["request"])
	approve(s["chief"], r["request"])
	return n


def run_reposts():
	"""What the hourly job does."""
	return python("""
from erpnext.stock.doctype.repost_item_valuation.repost_item_valuation import repost_entries
repost_entries()
print(json.dumps(frappe.get_all("Repost Item Valuation", fields=["name", "status", "item_code"], order_by="creation desc", limit=10)))""")


def run_of(item):
	return sql("select name, status from `tabRepost Item Valuation` where item_code=%s order by creation", item)


def ledger(voucher):
	return sql("select name, account, debit, credit, posting_date, creation from `tabGL Entry` where voucher_no=%s order by account", voucher)
