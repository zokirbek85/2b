"""Cost of the G56 triggers on ui-run1.localhost. Run inside the backend container, in sites/:
../env/bin/python - < scripts/g56_benchmark.py. Every write is rolled back; triggers are put back."""
import statistics
import time

import frappe

frappe.init("ui-run1.localhost")
frappe.connect()
from twob_ledger import archive  # noqa: E402

sql, N = frappe.db.sql, 5000
VALUES = "stock_value_difference=stock_value_difference+1, stock_value=stock_value+1"


def timed(q):
	sql("start transaction")
	t = time.perf_counter()
	sql(q)
	d = time.perf_counter() - t
	frappe.db.rollback()
	return d * 1000


def fill(table):
	"""A copy with N rows and the same columns and indexes, filled from the site's own rows."""
	copy = "twob_bench_" + frappe.scrub(table)
	sql(f"drop table if exists `{copy}`")
	frappe.db.sql_ddl(f"create table `{copy}` like `tab{table}`")
	cols = ", ".join(f"t.`{c}`" for c in archive._columns(table)[1:])
	sql(f"insert into `{copy}` select concat('B', s.seq), {cols} from seq_1_to_{N} s join "
	    f"(select *, row_number() over (order by name) - 1 rn, count(*) over () total from `tab{table}`) t on t.rn = s.seq % t.total")
	frappe.db.commit()
	return copy


out = {}
for table, op, q in (("GL Entry", "DELETE", "delete from `{0}`"), ("Stock Ledger Entry", "UPDATE", f"update `{{0}}` set {VALUES}"),
                     ("GL Entry", "UPDATE", "update `{0}` set to_rename=1-to_rename, modified=now()")):
	copy = fill(table)
	plain = [timed(q.format(copy)) for _ in range(5)]
	frappe.db.sql_ddl(f"create trigger twob_bench before {op} on `{copy}` for each row {archive._copy(table, op, archive._columns(table))}")
	marked = [timed(q.format(copy)) for _ in range(5)]
	sql(f"drop table `{copy}`")
	out[f"{table} {op}" + (" (name only, no copy)" if "to_rename" in q else "")] = (statistics.median(plain), statistics.median(marked))
print(f"{N} rows, median of 5, ms: without trigger / with trigger / added per row")
for k, (a, b) in out.items():
	print(f"{k:45} {a:8.0f} {b:8.0f} {(b - a) / N * 1000:8.1f} us")
size = sql("select avg(length(old_row)+ifnull(length(new_row),0)), max(length(old_row)+ifnull(length(new_row),0)) from twob_ledger_archive")[0]
print("text per archive row, bytes: average", int(size[0]), "largest", size[1])
print("gaps", archive.protection_gaps(), "verify", archive.verify())
