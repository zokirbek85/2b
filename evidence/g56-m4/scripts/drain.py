"""G56 M4: empties the repost queue the dataset left (copy site only), through the shipped code path
(archive on, recorded runs, the repost job context set in this console as in measure.py). Prints one JSON line."""
import json, time
import frappe
from frappe.utils import CallbackManager
frappe.init("g56-perf1.localhost"); frappe.connect()
from erpnext.stock.doctype.repost_item_valuation.repost_item_valuation import repost_entries
from twob_core.ledger import archive as A
q = lambda s: frappe.db.sql(s)
before = q("select status, count(*) from `tabRepost Item Valuation` group by status")
a0 = q("select coalesce(max(id), 0) from twob_g56_archive")[0][0]
frappe.local.job = frappe._dict(method="erpnext.stock.doctype.repost_item_valuation.repost_item_valuation.repost_entries", kwargs={}, site=frappe.local.site, user="Administrator", after_job=CallbackManager())
t0 = time.perf_counter(); repost_entries(); frappe.db.commit(); sec = time.perf_counter() - t0  # a worker commits at the end of the job
frappe.local.job = None
after = q("select status, count(*) from `tabRepost Item Valuation` group by status")
print(json.dumps({"seconds": round(sec, 1), "before": before, "after": after, "gaps": A.protection_gaps(),
                  "archive_added": q("select count(*) from twob_g56_archive where id > %s" % int(a0))[0][0]}, default=str))
