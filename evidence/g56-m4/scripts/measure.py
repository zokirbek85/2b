"""G56 M4: one repost measurement on the copy site g56-perf1.localhost ONLY.

    ../env/bin/python - <set> <variant> <k> < measure.py        (from the bench sites folder)

<variant>
  with     M1-A' and M1-B' as shipped: copy triggers on, recorded run, D18 exception, commit guard.
           The repost job is called in this console with frappe.local.job set to the repost job. That is the
           forgeable Python context (R1); it is set here only to reach the code path a worker takes, not to
           test security (tests 20 to 30 do that with real workers).
  baseline As "without", but with the same job context as "with" (a real worker always has one). Added on
           2026-12-29 after "without" was found slower than "with" on the merged set; the fair baseline.
  without  The first baseline (no job context): the copy triggers are dropped (archive.unprotect()), the setting is 0 in this process
           only, and the D18 exception is replaced in this process by "allow the three ledger tables", so
           the repost can finish as plain ERPNext would. After the run protect() puts every trigger back and
           the script checks that no protection gap is left.

<k> numbers the late receipt (1..28): posting date 2026-01-<k>, before every movement of the set (from
2026-02-01), so the repost rewrites them all. The late receipt is made by ws@policy.test, as the tests do.
Prints one JSON line.
"""
import datetime
import json
import sys
import time

import frappe
from frappe.utils import CallbackManager

SITE = "g56-perf1.localhost"
COMPANY, WH, CC, SUPPLIER = "2B Test Co", "Stores - TBT", "Main - TBT", "C3 Supplier"
REPOST_JOB = "erpnext.stock.doctype.repost_item_valuation.repost_item_valuation.repost_entries"
ROWS = ("GL Entry", "Payment Ledger Entry", "Advance Payment Ledger Entry")


def one(scalar, *v):
	return frappe.db.sql(scalar, v)[0][0]


def late_receipt(name, k):
	items = [r[0] for r in frappe.db.sql("select name from tabItem where name like %s order by name", f"M4-{name}-%")]
	frappe.set_user("ws@policy.test")
	d = frappe.get_doc({"doctype": "Purchase Receipt", "company": COMPANY, "supplier": SUPPLIER,
	                    "posting_date": datetime.date(2026, 1, k), "posting_time": "09:00:00", "set_posting_time": 1,
	                    "items": [{"item_code": c, "qty": 3, "rate": 20000, "warehouse": WH, "cost_center": CC} for c in items]})
	d.insert()
	d.submit()
	frappe.db.commit()
	frappe.set_user("Administrator")
	return d.name, len(items)


def main(name, variant, k):
	from erpnext.stock.doctype.repost_item_valuation.repost_item_valuation import repost_entries
	from twob_core.ledger import archive as A
	from twob_core.ledger import runs

	assert not A.protection_gaps(), "protection must be complete before a measurement"
	assert one("select count(*) from `tabRepost Item Valuation` where status='Queued'") == 0, "the queue must be empty"
	pr, n_items = late_receipt(name, k)
	# ERPNext v16 queues one 'Item and Warehouse' repost per row, without the voucher
	rivs = [r[0] for r in frappe.db.sql("select name from `tabRepost Item Valuation` where status='Queued' and item_code like %s",
	                                     f"M4-{name}-%")]
	assert rivs, f"no repost queued for {pr}"
	others = one("select count(*) from `tabRepost Item Valuation` where status='Queued' and item_code not like %s", f"M4-{name}-%")
	assert others == 0, f"{others} other reposts queued: the time would not be this set's"

	arch0 = one("select coalesce(max(id), 0) from twob_g56_archive")
	gl0 = one("select count(*) from `tabGL Entry`")
	if variant in ("without", "baseline"):
		A.unprotect()
		frappe.conf[A.SETTING] = 0
		runs.ledger_row_allowed = lambda doc, method: doc.doctype in ROWS and method == "before_submit"
	if variant in ("with", "baseline"):
		frappe.local.job = frappe._dict(method=REPOST_JOB, kwargs={}, site=frappe.local.site, user="Administrator", after_job=CallbackManager())
	start = frappe.utils.now_datetime()
	t0 = time.perf_counter()
	try:
		repost_entries()
		frappe.db.commit()  # a worker commits at the end of the job
		seconds = time.perf_counter() - t0
	finally:
		# a Python failure must not leave the copy triggers dropped (a killed process still can: run_all.sh
		# checks protection before every run and stops on a gap)
		frappe.local.job = None
		if variant in ("without", "baseline"):
			frappe.db.rollback()
			frappe.conf[A.SETTING] = 1
			A.protect()
			frappe.db.commit()
	gaps = A.protection_gaps()

	status = frappe.db.sql("select status, count(*), left(max(coalesce(error_log, '')), 300) from `tabRepost Item Valuation` "
	                       f"where name in ({', '.join(['%s'] * len(rivs))}) group by status", rivs)
	sle = one("select count(*) from `tabStock Ledger Entry` where item_code like %s and is_cancelled=0", f"M4-{name}-%")
	sle_touched = one("select count(*) from `tabStock Ledger Entry` where item_code like %s and modified >= %s",
	                  f"M4-{name}-%", start)
	gl_new = one("select count(*) from `tabGL Entry` where creation >= %s", start)
	arch = frappe.db.sql("select count(*), coalesce(sum(src='GL Entry'), 0), coalesce(sum(src='Stock Ledger Entry'), 0), "
	                     "coalesce(sum(length(old_row) + coalesce(length(new_row), 0)), 0) from twob_g56_archive where id > %s", arch0)[0]
	frappe.db.rollback()
	print(json.dumps({"set": name, "variant": variant, "k": k, "late_receipt": pr, "items": n_items, "reposts": len(rivs), "seconds": round(seconds, 2),
	                  "status": [list(s) for s in status], "sle_of_set": sle, "sle_touched": sle_touched,
	                  "gl_rows_inserted": gl_new, "gl_total_before": gl0, "archive_rows": int(arch[0]),
	                  "archive_gl": int(arch[1]), "archive_sle": int(arch[2]), "archive_data_bytes": int(arch[3]),
	                  "gaps_after": gaps}, default=str))


if __name__ == "__main__":
	frappe.init(SITE)
	frappe.connect()
	main(sys.argv[1], sys.argv[2], int(sys.argv[3]))
