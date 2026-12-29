"""G56 M4: synthetic stock movements on the copy site g56-perf1.localhost ONLY.

Runs in the site's console as Administrator with frappe.flags.in_patch set, so that the approval engine and D18
step aside while thousands of test documents are made. This is a data-making shortcut on a throw-away copy, not a
code path that is measured; the measured part (the repost) runs without in_patch (see measure.py).

Fixed seed 56. Usage (from the bench sites folder):
    ../env/bin/python - <set> < gen_dataset.py
where <set> is one of the names in SETS. Each set is made once; a second call stops if its items exist.

Layout of one set: pairs of Stock Entries, each with ROWS rows: a Material Receipt (qty 5 per row, rate 9,000 to
11,000) followed by a Material Issue (qty 5 per row, the last row 4), so stock grows by 1 per pair and the FIFO
queue stays realistic. Movements are dated from 2026-02-01; late receipts (measure.py) go into January, before
every movement, so the repost rewrites all of them.
"""
import datetime
import json
import random
import sys
import time

import frappe

SITE = "g56-perf1.localhost"
COMPANY, WH, CC, GROUP = "2B Test Co", "Stores - TBT", "Main - TBT", "Products"
ROWS = 10
# name: (number of items, valuation method, pairs of documents); SLE per item = 2 * pairs * ROWS / items
SETS = {
	"fifo1k": (1, "FIFO", 50),
	"fifo5k": (1, "FIFO", 250),
	"ma5k": (1, "Moving Average", 250),
	"fifo20k": (1, "FIFO", 1000),
	"merged50x400": (50, "FIFO", 1000),  # 5 groups of 10 items, 200 pairs per group: 400 SLE per item
}


def items_of(name, n, method):
	codes = [f"M4-{name}-{i:02d}" for i in range(n)]
	for c in codes:
		if frappe.db.exists("Item", c):
			sys.exit(f"{c} exists: set {name} was made before")
		frappe.get_doc({"doctype": "Item", "item_code": c, "item_name": c, "item_group": GROUP, "stock_uom": "Nos",
		                "is_stock_item": 1, "valuation_method": method, "valuation_rate": 10000}).insert()
	return codes


def entry(kind, rows, when):
	d = frappe.get_doc({"doctype": "Stock Entry", "company": COMPANY, "stock_entry_type": kind, "purpose": kind,
	                    "posting_date": when.date(), "posting_time": when.time(), "set_posting_time": 1, "items": rows})
	d.insert()
	d.submit()
	return d.name


def main(name):
	n, method, pairs = SETS[name]
	rnd = random.Random(56)
	frappe.flags.in_patch = True
	codes = items_of(name, n, method)
	frappe.db.commit()
	groups = [codes[i:i + ROWS] for i in range(0, len(codes), ROWS)] if n > 1 else [codes]
	start = datetime.datetime(2026, 2, 1, 8, 0, 0)
	t0, made = time.time(), 0
	for p in range(pairs):
		g = groups[p % len(groups)]
		row_items = g if len(g) == ROWS else [g[0]] * ROWS
		when = start + datetime.timedelta(minutes=2 * p)
		rec = [{"item_code": c, "qty": 5, "basic_rate": rnd.randint(9000, 11000), "t_warehouse": WH, "cost_center": CC}
		       for c in row_items]
		entry("Material Receipt", rec, when)
		iss = [{"item_code": c, "qty": 5 if (i < ROWS - 1 or len(g) == ROWS) else 4, "s_warehouse": WH, "cost_center": CC}
		       for i, c in enumerate(row_items)]
		if len(g) == ROWS:  # merged sets: one item of the group keeps 1 unit per pair
			iss[p % ROWS]["qty"] = 4
		entry("Material Issue", iss, when + datetime.timedelta(minutes=1))
		made += 2
		if made % 20 == 0:
			frappe.db.commit()
			print(json.dumps({"set": name, "docs": made, "seconds": round(time.time() - t0, 1)}), flush=True)
	frappe.db.commit()
	sle = frappe.db.sql("select count(*) from `tabStock Ledger Entry` where item_code like %s and is_cancelled=0",
	                    f"M4-{name}-%")[0][0]
	print(json.dumps({"set": name, "done": True, "docs": made, "sle": sle, "seconds": round(time.time() - t0, 1)}))


if __name__ == "__main__":
	frappe.init(SITE)
	frappe.connect()
	main(sys.argv[1])
