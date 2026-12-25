"""Rollback, failure, kill, merged runs, rows with equal accounts, missing protection, tampering."""
import subprocess

import pytest
from frappe_client import SITE
from g56_lib import *  # noqa: F403
from policy_lib import COMPANY, approve, denied, docstatus, request

D = "2026-12-15"
RUN = "from erpnext.stock.doctype.repost_item_valuation.repost_item_valuation import repost_entries\n"
STATUS = "print(json.dumps(frappe.db.get_value('Repost Item Valuation', {'item_code': %r}, ['name','status'], order_by='creation desc')))"


def late_count(admin, s, setup):
	"""10 received, counted 3 (−70,000 approved); then 2 more received earlier: the count becomes −90,000."""
	item = new_item(admin)
	receipt(s["ws"], setup, item, 10, D, "10:00:00")
	sr = count(admin, s, setup, item, 3, D, "11:00:00")
	receipt(s["ws"], setup, item, 2, D, "09:00:00")
	return item, sr


@pytest.fixture(autouse=True)
def empty_queue():
	run_reposts()


def amounts(voucher):
	return sorted((float(r["debit"]), float(r["credit"])) for r in ledger(voucher))


OLD, NEW = [(0, 70000), (70000, 0)], [(0, 90000), (90000, 0)]


def restart(s, run):
	assert s["chief"].call("twob_ledger.runs.restart", run=run, reason="cause removed") == "Restart asked"
	denied(s["chief"].call, "twob_ledger.runs.restart", run=run, reason="alone")
	for who in ("wm", "auditor", "chief_nas"):
		denied(s[who].call, "twob_ledger.runs.restart", run=run, reason="x")
	assert s["cfo"].call("twob_ledger.runs.restart", run=run, reason="agreed") == "Restarted"


def unfinished():
	return sql("""select r.name run from `tabRepost Item Valuation` r where r.status='Failed' order by r.creation""")


def test_earlier_failed_runs_are_finished(admin, s):
	"""Among them the first run of the proof, which stopped because of D18 (evidence README)."""
	for r in unfinished():
		s["chief"].call("twob_ledger.runs.restart", run=r["run"], reason="cause removed")
		s["cfo"].call("twob_ledger.runs.restart", run=r["run"], reason="agreed")
	run_reposts()
	assert unfinished() == []
	left = sql("""select s.voucher_no, s.v, g.v gl from (select voucher_no, sum(stock_value_difference) v from `tabStock Ledger Entry` where is_cancelled=0 group by 1) s
		left join (select voucher_no, sum(debit-credit) v from `tabGL Entry` g join tabAccount a on a.name=g.account and a.account_type='Stock'
		where g.is_cancelled=0 group by 1) g on g.voucher_no=s.voucher_no where abs(s.v-ifnull(g.v,0)) > 0.01""")
	assert left == [], left


def test_copy_and_change_live_and_die_together(admin, s, setup):
	item, sr = late_count(admin, s, setup)
	r = python(f"""
n=lambda: frappe.db.sql("select count(*) from twob_ledger_archive where voucher_no=%s and src='GL Entry'", {sr!r})[0][0]
g=lambda: frappe.db.sql("select count(*) from `tabGL Entry` where voucher_no=%s", {sr!r})[0][0]
out=[n(), g()]
frappe.db.sql("delete from `tabGL Entry` where voucher_no=%s", {sr!r}); out += [n(), g()]
frappe.db.rollback(); out += [n(), g()]
frappe.db.sql("set @twob_run = repeat('x', 200)")
try: frappe.db.sql("delete from `tabGL Entry` where voucher_no=%s", {sr!r}); out.append("deleted")
except Exception as e: out.append("refused")
frappe.db.rollback(); out.append(g())
print(json.dumps(out))""")
	assert r == [0, 2, 2, 0, 0, 2, "refused", 2]


def test_failure_after_the_stock_rows_is_named_and_repaired(admin, s, setup):
	item, sr = late_count(admin, s, setup)
	name, state = python(RUN + f"""
from erpnext.stock.doctype.stock_reconciliation.stock_reconciliation import StockReconciliation
def boom(self, *a, **k): raise Exception("injected")
StockReconciliation.make_gl_entries = boom
repost_entries()
""" + STATUS % item)
	assert state == "Failed" and amounts(sr) == OLD and not [r for r in archived(sr) if r["op"] == "DELETE"]
	rep = report(s["chief"], name)
	assert rep["events"][-1]["event"] == "Incomplete" and rep["stock_differs_from_gl"] == [{"document": sr, "stock": -90000, "gl": -70000}]
	denied(s["cfo"].call, "twob_ledger.runs.confirm", run=name, comment="no")
	restart(s, name)
	run_reposts()
	rep = report(s["chief"], name)
	assert amounts(sr) == NEW and rep["stock_differs_from_gl"] == [] and rep["events"][-1]["event"] == "Completed", rep["events"]
	assert sorted(x["difference"] for d in rep["documents"] if d["document"] == sr for x in d["lines"]) == [-20000, 20000]


def test_killed_process_continues_without_losing_or_doubling(admin, s, setup):
	item, sr = late_count(admin, s, setup)
	code = f"""import os,sys,frappe
frappe.init('{SITE}');frappe.connect()
from erpnext.accounts import utils
real=utils._delete_accounting_ledger_entries
def kill(vt, vn):
    real(vt, vn)
    if vn == {sr!r}: os.kill(os.getpid(), 9)
utils._delete_accounting_ledger_entries=kill
{RUN}repost_entries()"""
	out = subprocess.run(["docker", "exec", "-i", "-w", "/home/frappe/frappe-bench/sites", BACKEND, "../env/bin/python", "-"],
	                     input=code, capture_output=True, text=True, timeout=300)
	assert out.returncode == 137, out.stderr[-500:]
	name, state = run_of(item)[-1]["name"], run_of(item)[-1]["status"]
	assert state == "In Progress" and amounts(sr) == OLD and not [r for r in archived(sr) if r["op"] == "DELETE"]
	run_reposts()
	rep = report(s["chief"], name)
	assert [e["event"] for e in rep["events"]] == ["Started", "Continued", "Completed"]
	assert amounts(sr) == NEW and len([r for r in archived(sr) if r["op"] == "DELETE"]) == 2 and rep["stock_differs_from_gl"] == []


def test_merged_runs_name_every_cause(admin, s, setup):
	(a, sa), (b, sb) = late_count(admin, s, setup), late_count(admin, s, setup)
	run_reposts()
	ra, rb = run_of(a)[-1], run_of(b)[-1]
	assert {ra["status"], rb["status"]} <= {"Completed", "Skipped"}
	assert amounts(sa) == NEW and amounts(sb) == NEW
	main = ra if ra["status"] == "Completed" else rb
	rep = report(s["chief"], main["name"])
	if "Skipped" in (ra["status"], rb["status"]):
		assert len(rep["causes"]) == 2 and {sa, sb} <= {d["document"] for d in rep["documents"]}
	print("merged:", ra["status"], rb["status"])
	assert "Skipped" in (ra["status"], rb["status"]), "reposts were not merged: the case is not covered"


def test_rows_with_equal_accounts_are_replaced_without_a_change(admin, s, setup):
	item, other = new_item(admin), new_item(admin)
	receipt(s["ws"], setup, item, 10, D, "10:00:00")
	receipt(s["ws"], setup, other, 10, D, "10:00:00", rate=500)
	n = s["wm"].insert({"doctype": "Stock Entry", "company": COMPANY, "stock_entry_type": "Material Issue", "purpose": "Material Issue",
	                    "posting_date": D, "posting_time": "12:00:00", "set_posting_time": 1,
	                    "items": [{"item_code": i, "qty": 1, "s_warehouse": setup["stores"], "cost_center": setup["cc"]} for i in (item, other)]})["name"]
	r = request(s["wm"], "Stock Entry", n)
	for u in ("wm2", "chief"):
		if docstatus(admin, "Stock Entry", n) == 0:
			approve(s[u], r["request"])
	before = ledger(n)
	receipt(s["ws"], setup, item, 5, D, "09:00:00")  # same cost: nothing should change
	run_reposts()
	rep = report(s["chief"], run_of(item)[-1]["name"])
	doc = next((d for d in rep["documents"] if d["document"] == n), None)
	assert sum(float(r["debit"]) for r in before) == sum(float(r["debit"]) for r in ledger(n))
	assert doc is None or not doc["amounts_changed"]
	print("rows before", len(before), "replaced", doc and doc["gl_rows_replaced"])


def test_no_run_without_protection(admin, s, setup):
	item, sr = late_count(admin, s, setup)
	name, state = python(RUN + """
frappe.db.sql_ddl("drop trigger twob_gl_entry_delete")
repost_entries()
""" + STATUS % item)
	assert state == "Failed" and amounts(sr) == OLD
	assert "twob_gl_entry_delete" in sql("select error_log from `tabRepost Item Valuation` where name=%s", name)[0]["error_log"]
	assert not verify()["ok"]
	python("from twob_ledger import archive\narchive.protect()\nprint(json.dumps(1))")
	assert verify()["ok"]
	assert s["chief"].call("twob_ledger.runs.restart", run=name, reason="protection is back") == "Restart asked"
	s["cfo"].call("twob_ledger.runs.restart", run=name, reason="agreed")
	run_reposts()
	assert amounts(sr) == NEW


def test_a_missing_column_is_reported():
	r = python("""
from twob_ledger import archive
real=archive._columns
archive._columns=lambda dt: real(dt) + (["new_field_of_an_update"] if dt == "GL Entry" else [])
print(json.dumps(archive.protection_gaps()))""")
	assert sorted(r) == ["trigger twob_gl_entry_delete is missing or different", "trigger twob_gl_entry_update is missing or different"]


def test_renaming_job_leaves_no_copy():
	r = python("""
from erpnext.accounts.doctype.gl_entry.gl_entry import rename_gle_sle_docs
n=lambda: frappe.db.sql("select count(*) from twob_ledger_archive")[0][0]
a=n(); waiting=frappe.db.count("GL Entry", {"to_rename": 1}); rename_gle_sle_docs(); print(json.dumps([a, n(), waiting]))""")
	assert r[0] == r[1] and r[2] > 0


def test_tampering_is_refused_or_reported():
	r = python("""
from twob_ledger import archive
frappe.db.commit(); archive.seal(); frappe.db.commit()
out={"refused": [], "start": archive.verify()}
for t in archive.TABLES:
    col="archive_id" if t == "twob_ledger_seal_row" else "id"
    if not frappe.db.sql(f"select 1 from {t} limit 1"): out["refused"].append([t, "empty"]); continue
    for q in (f"update {t} set {col}={col}+1000000 limit 1", f"delete from {t} limit 1", f"replace into {t} select * from {t} limit 1"):
        try: frappe.db.sql(q); out["refused"].append([t, q[:7], False])
        except Exception as e: out["refused"].append([t, q[:7], "never changed" in str(e)])
        frappe.db.rollback()
# a database owner: triggers off, one amount changed, triggers back
i, old, h = frappe.db.sql("select id, old_row, row_hash from twob_ledger_archive where src='GL Entry' order by id limit 1")[0]
def owner(q, *v):
    frappe.db.sql_ddl("drop trigger twob_ledger_archive_no_update"); frappe.db.sql(q, v); frappe.db.commit(); archive.protect()
owner("update twob_ledger_archive set old_row=replace(old_row, '0000', '1111') where id=%s", i); out["changed"]=archive.verify()["problems"]
owner("update twob_ledger_archive set row_hash=sha2(concat_ws('\\\\n', src, op, row_name, coalesce(run,''), taken_at, old_row, coalesce(new_row,'')), 256) where id=%s", i)
out["changed_with_new_hash"]=archive.verify()["problems"]
owner("update twob_ledger_archive set old_row=%s, row_hash=%s where id=%s", old, h, i)
out["put_back"]=archive.verify()["ok"]
# emptied table: rows kept aside and returned
frappe.db.sql_ddl("create temporary table keep_rows as select * from twob_ledger_archive")
frappe.db.sql_ddl("truncate table twob_ledger_archive"); out["emptied"]=len(archive.verify()["problems"])
frappe.db.sql("insert into twob_ledger_archive select * from keep_rows"); frappe.db.commit()
out["end"]=archive.verify()
print(json.dumps(out))""")
	assert r["start"]["ok"], r["start"]
	assert all(x[-1] in (True, "empty") for x in r["refused"]), r["refused"]
	assert r["changed"] and r["changed_with_new_hash"] and r["put_back"]
	assert r["emptied"] >= r["start"]["rows"] and r["end"] == r["start"], (r["emptied"], r["end"])


def test_a_removed_last_seal_is_reported():
	r = python("""
from twob_ledger import archive
frappe.db.commit(); archive.seal(); frappe.db.commit(); out=[archive.verify()["ok"]]
last=frappe.db.sql("select max(id) from twob_ledger_seal")[0][0]
for t, c in (("twob_ledger_seal", "id"), ("twob_ledger_seal_row", "seal_id")):
    frappe.db.sql_ddl(f"create temporary table keep_{t} as select * from {t} where {c}={last}")
    frappe.db.sql_ddl(f"drop trigger {t}_no_delete"); frappe.db.sql(f"delete from {t} where {c}={last}")
frappe.db.commit(); archive.protect(); out.append(archive.verify()["problems"])
for t in ("twob_ledger_seal", "twob_ledger_seal_row"): frappe.db.sql(f"insert into {t} select * from keep_{t}")
frappe.db.commit(); out.append(archive.verify()["ok"]); print(json.dumps(out))""")
	assert r[0] and r[2] and len(r[1]) == 1 and "audit trail is missing" in r[1][0], r


def test_installation_is_refused_elsewhere():
	r = python("""
from twob_ledger import archive
frappe.local.site="dev.localhost"
try: archive.before_install(); print(json.dumps("installed"))
except frappe.ValidationError: print(json.dumps("refused"))""")
	assert r == "refused"
