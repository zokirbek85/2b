"""G56 M4: ordinary posting latency on the copy site g56-perf1.localhost ONLY.

    ../env/bin/python - <label> <n> [without] < poster.py      (from the bench sites folder)

ws@policy.test makes and submits <n> Purchase Receipts of one row (item M4-poster-00, today's date, so no repost
is queued). Each insert+submit+commit is timed. With "without", this process runs with the archive setting 0
(the caller has dropped the copy triggers first and puts them back after). Prints one JSON line with all
timings in milliseconds.
"""
import json
import statistics
import sys
import time

import frappe

SITE = "g56-perf1.localhost"
ITEM = "M4-poster-00"


def pct(xs, p):
	xs = sorted(xs)
	return round(xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))], 1)


def main(label, n, without):
	if without:
		frappe.conf["twob_g56_archive"] = 0
	if not frappe.db.exists("Item", ITEM):
		frappe.get_doc({"doctype": "Item", "item_code": ITEM, "item_name": ITEM, "item_group": "Products", "stock_uom": "Nos",
		                "is_stock_item": 1, "valuation_rate": 10000}).insert()
		frappe.db.commit()
	frappe.set_user("ws@policy.test")
	ms = []
	for _ in range(n):
		t0 = time.perf_counter()
		d = frappe.get_doc({"doctype": "Purchase Receipt", "company": "2B Test Co", "supplier": "C3 Supplier",
		                    "items": [{"item_code": ITEM, "qty": 1, "rate": 10000, "warehouse": "Stores - TBT",
		                               "cost_center": "Main - TBT"}]})
		d.insert()
		d.submit()
		frappe.db.commit()
		ms.append((time.perf_counter() - t0) * 1000)
	print(json.dumps({"label": label, "n": n, "without": without, "p50": pct(ms, 50), "p95": pct(ms, 95), "p99": pct(ms, 99),
	                  "mean": round(statistics.mean(ms), 1), "max": round(max(ms), 1), "ms": [round(x, 1) for x in ms]}))


if __name__ == "__main__":
	frappe.init(SITE)
	frappe.connect()
	main(sys.argv[1], int(sys.argv[2]), len(sys.argv) > 3 and sys.argv[3] == "without")
