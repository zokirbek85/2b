"""G56 M1-B' (D47): recorded repost runs, the narrow D18 exception, preflight, commit guard, two-person restart,
recovery and report. Real MariaDB, real Frappe workers, test site g56-core-run1.localhost only.

The main case: a receipt entered late, before an issue and a stock count of the same item. ERPNext's repost
must rewrite the count's GL rows. Before M1-B' D18 refused that half way (test_17); now a recorded run, executed
by the real repost job of a worker, completes, and every rewritten row is in the archive under the run.
"""
import importlib.util
import json
import pathlib
import time

import pytest

_HERE = pathlib.Path(__file__).resolve()


def _load(name, path):
	spec = importlib.util.spec_from_file_location(name, path)
	mod = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(mod)
	return mod


_policy = _load("policy_conftest_m1b", _HERE.parents[1] / "policy" / "conftest.py")
admin, setup, users, s, rules = _policy.admin, _policy.setup, _policy.users, _policy.s, _policy.rules
_g56 = _load("stock_lib_m1b", _HERE.parent / "stock_lib.py")

from frappe_client import FrappeError  # noqa: E402
from m1a_lib import archive_rows, new_problems, python, root_sql, sql, verify  # noqa: E402
from policy_lib import COMPANY  # noqa: E402

RIV = "Repost Item Valuation"
REPOST_JOB = "erpnext.stock.doctype.repost_item_valuation.repost_item_valuation.repost_entries"
GL_DELETE_TRIGGER = "twob_g56_gl_entry_delete"
OLD = [(0.0, 60000.0), (60000.0, 0.0)]
NEW = [(0.0, 90000.0), (90000.0, 0.0)]


def amounts(rows):
	return sorted((float(r["debit"]), float(r["credit"])) for r in rows)


def scenario(admin, s, setup, day):
	"""receipt 10, issue 1, count to 3 (GL 60,000), then a late receipt of 3 before all of them."""
	item = _g56.new_item(admin)
	_g56.receipt(s["ws"], setup, item, 10, day, "10:00:00")
	_g56.issue(s, setup, item, 1, day, "10:10:00")
	sr = _g56.count(admin, s, setup, item, 3, day, "11:00:00")
	assert amounts(_g56.ledger(sr)) == OLD
	start = sql("select coalesce(max(id), 0) m from twob_g56_archive")[0]["m"]
	late = _g56.receipt(s["ws"], setup, item, 3, day, "09:00:00")
	riv = _g56.run_of(item)
	assert [r["status"] for r in riv] == ["Queued"], riv
	return item, sr, late, riv[0]["name"], start


def job_repost(item, timeout=300):
	"""What the scheduler does every hour: the repost job, executed by a real worker as Administrator."""
	python(f"st = frappe.get_doc('Scheduled Job Type', {{'method': {REPOST_JOB!r}}})\n"
	       "r = st.enqueue(force=True); frappe.db.commit()\nprint(json.dumps(r))")
	end = time.time() + timeout
	while time.time() < end:
		runs = _g56.run_of(item)
		if runs and all(r["status"] not in ("Queued", "In Progress") for r in runs):
			return runs
		time.sleep(3)
	raise AssertionError(f"repost of {item} did not finish: {_g56.run_of(item)}")


def events(run):
	return sql("select event, user, conn, detail from twob_g56_run_event where run=%s order by id", run)


def riv_row(run):
	return sql("select name, status, error_log from `tabRepost Item Valuation` where name=%s", run)[0]


def protect():
	return python("A.protect(); frappe.db.commit()\nprint(json.dumps(A.protection_gaps()))")


def refused(sess, fn, *a, **kw):
	try:
		fn(*a, **kw)
	except FrappeError as e:
		return f"{e}"[:200]
	return None


# --------------------------------------------------------------------------- main case


def test_20_recorded_run_completes_and_archives(record, admin, s, setup):
	item, sr, late, run, start = scenario(admin, s, setup, "2026-12-16")
	runs = job_repost(item)
	after = _g56.ledger(sr)
	ev = events(run)
	causes = sql("select voucher_type, voucher_no, action, user from twob_g56_cause where repost=%s", run)
	copies = archive_rows("id > %s and run = %s", start, run)
	gl_del = [c for c in copies if c["src"] == "GL Entry" and c["op"] == "DELETE" and c["voucher_no"] == sr]
	refusals = sql("select count(*) n from `tabTwoB Approval Log` where action='Administrator Action Refused' and comment like %s",
	               f"%{sr}%")[0]["n"]
	report = s["chief"].call("twob_core.ledger.runs.get_report", run=run)
	python("A.seal()\nprint(json.dumps(1))")
	v = verify()

	assert [r["status"] for r in runs] == ["Completed"], runs
	assert amounts(after) == NEW, "the count's GL follows the new stock value"
	assert [e["event"] for e in ev] == ["Started", "Completed"]
	assert causes == [{"voucher_type": "Purchase Receipt", "voucher_no": late, "action": "Submit",
	                   "user": s["ws"].user}], causes
	assert len(gl_del) == 2 and amounts([c["old"] for c in gl_del]) == OLD, "both old GL rows copied under the run"
	assert all(c["run"] == run for c in copies)
	assert refusals == 0
	doc = next(d for d in report["documents"] if d["document"] == sr)
	assert doc["gl_rows_replaced"] == 2 and doc["amounts_changed"] and report["stock_differs_from_gl"] == []
	assert new_problems(v) == []
	record(before=f"item {item}: receipt 10, issue 1, count {sr} to 3 (GL 60,000)",
	       operation=f"late receipt {late} at 09:00; the hourly repost job enqueued and run by a worker as Administrator",
	       expected="RIV Completed; count GL rewritten to 90,000; old rows archived under the run; events Started, Completed; "
	                "cause = the late receipt and its user; no D18 refusal; report without differences; verify clean",
	       actual=f"RIV {runs[0]['status']}; GL {amounts(after)}; GL DELETE copies {len(gl_del)}, all copies {len(copies)} with run "
	              f"{run}; events {[e['event'] for e in ev]}; cause {causes}; D18 refusals {refusals}; report differences "
	              f"{report['stock_differs_from_gl']}; verify new problems {new_problems(v)}",
	       db_evidence={"run": run, "events": ev, "gl_delete_copies": [{k: c[k] for k in ("id", "row_name", "db_user", "run")} for c in gl_del]})


# --------------------------------------------------------------------------- preflight


def test_21_no_run_without_protection(record, admin, s, setup):
	item, sr, late, run, start = scenario(admin, s, setup, "2026-12-17")
	stock_before = sql("select stock_value_difference v from `tabStock Ledger Entry` where voucher_no=%s and is_cancelled=0", sr)
	root_sql(f"drop trigger if exists `{GL_DELETE_TRIGGER}`")  # plays the database owner
	try:
		runs = job_repost(item)
	finally:
		gaps = protect()
	ev = events(run)
	stock_after = sql("select stock_value_difference v from `tabStock Ledger Entry` where voucher_no=%s and is_cancelled=0", sr)
	assert [r["status"] for r in runs] == ["Failed"]
	assert [e["event"] for e in ev] == ["Refused"] and "not protected" in ev[0]["detail"] and GL_DELETE_TRIGGER in ev[0]["detail"]
	assert amounts(_g56.ledger(sr)) == OLD and stock_after == stock_before, "nothing rewritten"
	assert not archive_rows("id > %s and run = %s", start, run)
	assert gaps == []
	record(before=f"scenario as test 20 (item {item}); trigger {GL_DELETE_TRIGGER} dropped as database superuser",
	       operation="repost job by a worker", expected="run refused before any change; event Refused naming the gap; protect() restores",
	       actual=f"RIV {runs[0]['status']}; events {[e['event'] for e in ev]}; GL {amounts(_g56.ledger(sr))}; stock unchanged "
	              f"{stock_after == stock_before}; gaps after protect {gaps}", db_evidence={"run": run, "event": ev[0]})


def test_22_separate_gl_reposting_refused(record, admin, s, setup):
	item, sr, late, run, start = scenario(admin, s, setup, "2026-12-18")
	python("frappe.db.set_single_value('Stock Reposting Settings', 'enable_separate_reposting_for_gl', 1); frappe.db.commit()\nprint(1)")
	try:
		runs = job_repost(item)
	finally:
		python("frappe.db.set_single_value('Stock Reposting Settings', 'enable_separate_reposting_for_gl', 0); frappe.db.commit()\nprint(1)")
	ev = events(run)
	assert [r["status"] for r in runs] == ["Failed"]
	assert [e["event"] for e in ev] == ["Refused"] and "R3" in ev[0]["detail"]
	assert amounts(_g56.ledger(sr)) == OLD
	record(before=f"scenario (item {item}); Stock Reposting Settings: separate GL reposting on", operation="repost job by a worker",
	       expected="run refused (R3), nothing rewritten; setting reset afterwards",
	       actual=f"RIV {runs[0]['status']}; events {[e['event'] for e in ev]}; GL {amounts(_g56.ledger(sr))}", db_evidence={"event": ev[0]})


# --------------------------------------------------------------------------- console refused, two-person restart


def test_23_console_refused_then_two_person_restart(record, admin, s, setup):
	item, sr, late, run, start = scenario(admin, s, setup, "2026-12-19")
	_g56.run_reposts()  # the console, as Administrator: no repost job -> D18 refuses (condition 3)
	failed = riv_row(run)
	ev1 = [e["event"] for e in events(run)]
	assert failed["status"] == "Failed" and "Administrator cannot submit business documents" in (failed["error_log"] or "")
	assert ev1 == ["Started", "Incomplete"] and amounts(_g56.ledger(sr)) == OLD

	ERP = "erpnext.stock.doctype.repost_item_valuation.repost_item_valuation."
	R = "twob_core.ledger.runs.restart"
	attempts = {
		"admin_doc_method": refused(admin, admin.call, "run_doc_method", method="restart_reposting", dt=RIV, dn=run),
		"admin_bulk": refused(admin, admin.call, ERP + "bulk_restart_reposting", names=json.dumps([run])),
		"admin_repost_now": refused(admin, admin.call, ERP + "execute_repost_item_valuation"),
		"admin_2b_restart": refused(admin, admin.call, R, run=run, reason="restart please"),
		"chief_doc_method": refused(s["chief"], s["chief"].call, "run_doc_method", method="restart_reposting", dt=RIV, dn=run),
		"chief_bulk": refused(s["chief"], s["chief"].call, ERP + "bulk_restart_reposting", names=json.dumps([run])),
		"chief_no_reason": refused(s["chief"], s["chief"].call, R, run=run, reason="x"),
		"accountant": refused(s["accountant"], s["accountant"].call, R, run=run, reason="restart please"),
		"auditor": refused(s["auditor"], s["auditor"].call, R, run=run, reason="restart please"),
		"chief_other_company": refused(s["chief_nas"], s["chief_nas"].call, R, run=run, reason="restart please"),
	}
	assert all(attempts.values()), attempts
	assert riv_row(run)["status"] == "Failed"

	first = s["chief"].call(R, run=run, reason="late receipt checked, restart")
	same = refused(s["chief"], s["chief"].call, R, run=run, reason="late receipt checked, restart")
	assert riv_row(run)["status"] == "Failed"
	second = s["cfo"].call(R, run=run, reason="agreed, restart")
	queued = riv_row(run)["status"]
	audit = sql("select action, user from `tabTwoB Approval Log` where reference_doctype=%s and reference_name=%s order by creation", RIV, run)
	runs = job_repost(item)
	ev = [e["event"] for e in events(run)]

	assert first == "Restart asked" and same and second == "Restarted" and queued == "Queued"
	assert [a["action"] for a in audit] == ["Ledger Run Incomplete", "Ledger Run Restart Requested", "Ledger Run Restarted"]
	assert [r["status"] for r in runs] == ["Completed"] and amounts(_g56.ledger(sr)) == NEW
	assert ev == ["Started", "Incomplete", "Restart asked", "Restarted", "Continued", "Completed"]
	record(before=f"scenario (item {item}); repost started from the console as Administrator",
	       operation="restart attempts on Desk/REST paths, then 2B restart by chief (asks) and cfo (executes), then the repost job",
	       expected="console repost refused by D18 and marked Incomplete; every ERPNext restart path and every unqualified person refused; "
	                "the same person cannot ask and execute; two different persons restart; the run then completes",
	       actual=f"console: {failed['status']}, events {ev1}; refused attempts {sorted(attempts)}; first {first}; same person refused "
	              f"{bool(same)}; second {second}; status {queued}; audit {[a['action'] for a in audit]}; after job {runs[0]['status']}, "
	              f"GL {amounts(_g56.ledger(sr))}; events {ev}",
	       db_evidence={"run": run, "refusals": attempts, "audit": audit})


# --------------------------------------------------------------------------- D18 exception: one mutation per condition


MATRIX = r"""
from twob_core.ledger import runs
ok_run = frappe.db.sql('''select r.name, r.company from `tabRepost Item Valuation` r where r.docstatus=1 and r.status='Completed'
	and r.company=%s and exists (select 1 from twob_g56_cause c where c.repost=r.name) order by r.creation desc limit 1''', COMPANY)[0]
no_cause = frappe.db.sql('''select r.name from `tabRepost Item Valuation` r where r.docstatus=1 and r.status='Completed'
	and r.company=%s and not exists (select 1 from twob_g56_cause c where c.repost=r.name) limit 1''', COMPANY)[0][0]
run, company = ok_run
n_events = frappe.db.sql("select count(*) from twob_g56_run_event")[0][0]
setrun = lambda name, **v: frappe.db.sql("update `tabRepost Item Valuation` set " + ", ".join(f"{k}=%s" for k in v) + " where name=%s", (*v.values(), name))
setrun(run, status="In Progress"); runs.event(run, "Continued")
setrun(no_cause, status="In Progress"); runs.event(no_cause, "Continued")
frappe.local.job = frappe._dict(method=runs.REPOST_JOB, kwargs={}); frappe.flags.through_repost_item_valuation = True
frappe.flags.twob_g56_run = run
gl = frappe._dict(doctype="GL Entry", company=company)
ok = lambda d=gl, m="before_submit": runs.ledger_row_allowed(d, m)
r = {"baseline_forged_console": ok(),
     "ple": ok(frappe._dict(doctype="Payment Ledger Entry", company=company)),
     "aple": ok(frappe._dict(doctype="Advance Payment Ledger Entry", company=company)),
     "1_stock_ledger_entry": ok(frappe._dict(doctype="Stock Ledger Entry", company=company)),
     "1_journal_entry": ok(frappe._dict(doctype="Journal Entry", company=company)),
     "2_cancel": ok(m="before_cancel"), "2_change_after_submit": ok(m="before_update_after_submit")}
job = frappe.local.job
frappe.local.job = None; r["3_no_job"] = ok()
frappe.local.job = frappe._dict(method="frappe.utils.background_jobs.run_doc_method", kwargs={}); r["3_other_job"] = ok()
sjt = frappe.db.get_value("Scheduled Job Type", {"method": runs.REPOST_JOB})
other = frappe.db.get_value("Scheduled Job Type", {"method": ["!=", runs.REPOST_JOB]})
frappe.local.job = frappe._dict(method=runs.SCHEDULED_JOB, kwargs={"scheduled_job_type": sjt}); r["3_scheduler_wrapper_repost"] = ok()
frappe.local.job = frappe._dict(method=runs.SCHEDULED_JOB, kwargs={"scheduled_job_type": other}); r["3_scheduler_wrapper_other"] = ok()
frappe.local.job = job
frappe.local.request = frappe._dict(path="/api/method/x"); r["3_web_request"] = ok(); del frappe.local.request
frappe.flags.through_repost_item_valuation = False; r["3_not_inside_repost"] = ok(); frappe.flags.through_repost_item_valuation = True
setrun(run, status="Completed"); r["4_status_completed"] = ok(); setrun(run, status="Failed"); r["4_status_failed"] = ok()
setrun(run, status="In Progress")
frappe.flags.twob_g56_run = "RIV-DOES-NOT-EXIST"; r["4_unknown_run"] = ok(); frappe.flags.twob_g56_run = None; r["4_no_run_flag"] = ok()
frappe.flags.twob_g56_run = run
runs.event(run, "Incomplete"); r["5_last_event_incomplete"] = ok(); runs.event(run, "Continued")
frappe.db.sql("insert into twob_g56_run_event (at, run, event, user, conn) values (now(6), %s, 'Continued', 'Administrator', connection_id() + 100000)", run)
r["5_event_of_other_connection"] = ok(); runs.event(run, "Continued")
frappe.flags.twob_g56_run = no_cause; r["6_no_cause"] = ok(frappe._dict(doctype="GL Entry", company=company)); frappe.flags.twob_g56_run = run
r["7_other_company"] = ok(frappe._dict(doctype="GL Entry", company="2B Second Co"))
setrun(run, recreate_stock_ledgers=1); r["8_recreate_stock_ledgers"] = ok(); setrun(run, recreate_stock_ledgers=0)
setrun(run, recalculate_valuation_rate=1); r["8_recalculate_valuation"] = ok(); setrun(run, recalculate_valuation_rate=0)
frappe.conf.twob_g56_archive = 0; r["0_archive_not_enabled"] = ok(); frappe.conf.twob_g56_archive = 1
r["baseline_again"] = ok()
frappe.db.rollback()
r["events_left_after_rollback"] = frappe.db.sql("select count(*) from twob_g56_run_event")[0][0] - n_events
r["status_after_rollback"] = frappe.db.get_value("Repost Item Valuation", run, "status")
print(json.dumps(r))
"""


def test_24_d18_exception_one_mutation_per_condition(record):
	r = python(f"COMPANY = {COMPANY!r}\n" + MATRIX)
	allowed = {k for k, v in r.items() if v is True}
	assert allowed == {"baseline_forged_console", "ple", "aple", "3_scheduler_wrapper_repost", "baseline_again"}, r
	assert r["events_left_after_rollback"] == 0 and r["status_after_rollback"] == "Completed"
	record(before="a completed run with a cause; inside one console transaction it is set In Progress and given a Continued "
	              "event of this connection, with a forged repost job (the R1 console residual); rolled back at the end",
	       operation="ledger_row_allowed for GL/PLE/APLE, then each condition broken one at a time",
	       expected="allowed only for the full forged context (GL, PLE, APLE, also via the scheduler wrapper); every single broken "
	                "condition refuses; nothing left after rollback",
	       actual=json.dumps(r), db_evidence=r)


# --------------------------------------------------------------------------- commit guard


def test_25_commit_refused_when_protection_lost(record, admin, s, setup):
	item = _g56.new_item(admin)
	pr = _g56.receipt(s["ws"], setup, item, 2, "2026-12-20", "10:00:00")
	row = _g56.ledger(pr)[0]["name"]
	start = sql("select coalesce(max(id), 0) m from twob_g56_archive")[0]["m"]
	root_sql(f"drop trigger if exists `{GL_DELETE_TRIGGER}`")
	try:
		out = python(f"""
from twob_core.ledger import runs
runs._mark('G56-GUARD-TEST'); frappe.db.before_commit.add(runs._guard)
frappe.db.sql("delete from `tabGL Entry` where name=%s", {row!r})
try:
	frappe.db.commit(); res = "committed"
except runs.ProtectionLost as e:
	res = "refused: " + str(e); frappe.db.rollback()
runs._mark(None)
print(json.dumps({{"result": res, "row_exists": bool(frappe.db.exists("GL Entry", {row!r}))}}))""")
	finally:
		gaps = protect()
	copies = archive_rows("id > %s and row_name = %s", start, row)
	assert out["result"].startswith("refused") and GL_DELETE_TRIGGER in out["result"]
	assert out["row_exists"] and not copies and gaps == []
	record(before=f"GL row {row} of receipt {pr}; trigger {GL_DELETE_TRIGGER} dropped as database superuser",
	       operation="inside a guarded run transaction: DELETE of the GL row, then commit",
	       expected="commit refused by the guard, transaction rolled back, the row is still there; protect() restores",
	       actual=f"{out['result'][:160]}; row exists {out['row_exists']}; copies {len(copies)}; gaps after protect {gaps}",
	       db_evidence=out)


# --------------------------------------------------------------------------- cause, closing, recovery, report


def test_26_riv_without_person_refused_and_closing_blocked(record):
	r = python(f"""
from twob_core.ledger import runs
pr = frappe.db.sql("select name from `tabPurchase Receipt` where docstatus=1 and company=%s order by creation desc limit 1", {COMPANY!r})[0][0]
doc = frappe.get_doc({{"doctype": "Repost Item Valuation", "based_on": "Transaction", "voucher_type": "Purchase Receipt",
                      "voucher_no": pr, "company": {COMPANY!r}, "posting_date": "2026-12-20", "posting_time": "08:00:00"}})
try:
	doc.insert(); doc.submit(); riv = "submitted " + doc.name
except Exception as e:
	riv = type(e).__name__ + ": " + str(e)
frappe.db.rollback()
waiting = frappe.get_all("Repost Item Valuation", filters={{"company": {COMPANY!r}, "docstatus": 1,
                         "status": ("in", ("Queued", "In Progress", "Failed"))}}, pluck="name")
try:
	runs.block_closing(frappe._dict(company={COMPANY!r})); closing = "allowed"
except runs.RunRefused as e:
	closing = "refused: " + str(e)
ev = frappe.get_hooks("doc_events")
print(json.dumps({{"riv": riv, "waiting": len(waiting), "closing": closing,
                  "hooks": [ev.get(d, {{}}).get("before_submit") for d in ("Repost Item Valuation", "Period Closing Voucher", "Stock Closing Entry")]}}))""")
	assert r["riv"].startswith("RunRefused") and "named person" in r["riv"]
	assert r["waiting"] > 0 and r["closing"].startswith("refused")  # failed runs of earlier tests are present
	assert all(r["hooks"]), r["hooks"]
	record(before="test site with failed runs of 2B Test Co", operation="Administrator submits an RIV from the console; "
	       "the period-closing check for 2B Test Co", expected="RIV refused (no named person); closing refused while runs fail",
	       actual=json.dumps(r)[:600], db_evidence=r)


def test_27_settle_marks_a_killed_run(record, admin, s, setup):
	"""Two runs of their own (late receipts), made to look failed 3 hours ago; one gets a stale Started event."""
	made = [scenario(admin, s, setup, day)[3] for day in ("2026-12-21", "2026-12-22")]
	r = python(f"""
from twob_core.ledger import runs
from frappe.utils import add_to_date, now_datetime
old = add_to_date(now_datetime(), hours=-3)
killed, fresh = {made!r}
frappe.db.sql("update `tabRepost Item Valuation` set status='Failed', modified=%s where name in %s", (old, (killed, fresh)))
frappe.db.sql("insert into twob_g56_run_event (at, run, event, user, conn) values (%s, %s, 'Started', 'Administrator', connection_id())", (old, killed))
frappe.db.sql("insert into twob_g56_run_event (at, run, event, user, conn) values (%s, %s, 'Started', 'Administrator', connection_id())", (now_datetime(), fresh))  # local time, as runs.event writes it
frappe.db.commit()
runs.settle(); runs.settle()
ev = lambda n: [e for (e,) in frappe.db.sql("select event from twob_g56_run_event where run=%s order by id", n)]
audit = frappe.db.sql("select count(*) from `tabTwoB Approval Log` where action='Ledger Run Incomplete' and reference_name=%s", killed)[0][0]
print(json.dumps({{"killed": killed, "killed_events": ev(killed), "fresh_events": ev(fresh), "audit": audit}}))""")
	assert r["killed_events"] == ["Started", "Incomplete"], r
	assert r["fresh_events"] == ["Started"] and r["audit"] == 1
	record(before="two runs of late receipts, set Failed with a last change 3 hours ago; one gets a Started event 3 hours old "
	              "(killed), one a fresh one", operation="settle() twice (hourly job)",
	       expected="only the stale run marked Incomplete, once, with one audit entry", actual=json.dumps(r), db_evidence=r)


def test_28_report_only_for_readers_of_the_company(record, admin, s):
	run = sql("select repost from twob_g56_cause c join `tabRepost Item Valuation` r on r.name=c.repost where r.status='Completed' "
	          "and r.company=%s order by c.id desc limit 1", COMPANY)[0]["repost"]
	got = {u: refused(s[u], s[u].call, "twob_core.ledger.runs.get_report", run=run) for u in ("auditor", "chief", "cfo")}
	denied = {u: refused(s[u], s[u].call, "twob_core.ledger.runs.get_report", run=run)
	          for u in ("auditor_tb2", "accountant", "wm", "chief_nas")}
	denied["admin"] = refused(admin, admin.call, "twob_core.ledger.runs.get_report", run=run)
	assert not any(got.values()), got
	assert all(denied.values()), denied
	record(before=f"completed run {run} of {COMPANY}", operation="get_report by readers and non-readers",
	       expected="auditor, chief, cfo of the company read it; other company, other roles and Administrator refused",
	       actual=f"allowed {sorted(got)}; refused {sorted(denied)}", db_evidence=denied)


@pytest.mark.parametrize("dummy", [0])
def test_29_archive_still_clean(record, dummy):
	python("A.seal()\nprint(json.dumps(1))")
	v = verify()
	gaps = python("print(json.dumps(A.protection_gaps()))")
	assert gaps == [] and new_problems(v) == []
	record(before="after all M1-B' tests", operation="seal and verify", expected="no gap, no new verify problem",
	       actual=f"gaps {gaps}; new problems {new_problems(v)}", db_evidence={"verify_ok": v.get("ok"), "problems": v.get("problems")})


# --------------------------------------------------------------------------- Payment Ledger rewritten by a real run


def test_30_real_run_rewrites_payment_ledger_without_duplicates(record, admin, s, setup):
	"""A stock sales invoice (update_stock) has a receivable, so ERPNext deletes and re-submits its Payment Ledger row
	when the repost rewrites its GL. Advance Payment Ledger rows come only from GL rows with an advance reference
	(payment documents, never stock documents), so none may appear."""
	day = "2026-12-23"
	item = _g56.new_item(admin)
	_g56.receipt(s["ws"], setup, item, 10, day, "10:00:00")
	si = s["accountant"].insert({"doctype": "Sales Invoice", "company": COMPANY, "customer": "P Customer", "posting_date": day,
	                             "posting_time": "11:00:00", "set_posting_time": 1, "due_date": "2026-12-31", "update_stock": 1,
	                             "items": [{"item_code": item, "qty": 2, "rate": 15000, "warehouse": setup["stores"],
	                                        "cost_center": setup["cc"]}]})["name"]
	s["accountant"].submit("Sales Invoice", si)
	ple_sql = "select name, amount, delinked, against_voucher_no from `tabPayment Ledger Entry` where voucher_no=%s order by name"
	aple_sql = "select count(*) n from `tabAdvance Payment Ledger Entry` where voucher_no=%s"
	stock_gl = ("select coalesce(sum(g.debit-g.credit),0) v from `tabGL Entry` g join tabAccount a on a.name=g.account "
	            "where g.voucher_no=%s and g.is_cancelled=0 and a.account_type='Stock'")
	ple0, gl0 = sql(ple_sql, si), _g56.ledger(si)
	stock0 = float(sql(stock_gl, si)[0]["v"])
	out0 = float(sql("select outstanding_amount o from `tabSales Invoice` where name=%s", si)[0]["o"])
	start = sql("select coalesce(max(id), 0) m from twob_g56_archive")[0]["m"]
	late = _g56.receipt(s["ws"], setup, item, 5, day, "09:00:00", rate=20000)  # FIFO: the invoice now takes these units
	run = _g56.run_of(item)[0]["name"]
	runs = job_repost(item)

	ple1, gl1 = sql(ple_sql, si), _g56.ledger(si)
	stock1 = float(sql(stock_gl, si)[0]["v"])
	out1 = float(sql("select outstanding_amount o from `tabSales Invoice` where name=%s", si)[0]["o"])
	copies = archive_rows("id > %s and run = %s and voucher_no = %s", start, run, si)
	ple_del = [c for c in copies if c["src"] == "Payment Ledger Entry" and c["op"] == "DELETE"]
	gl_del = [c for c in copies if c["src"] == "GL Entry" and c["op"] == "DELETE"]
	refusals = sql("select count(*) n from `tabTwoB Approval Log` where action='Administrator Action Refused' and comment like %s",
	               f"%{si}%")[0]["n"]
	report = s["chief"].call("twob_core.ledger.runs.get_report", run=run)
	python("A.seal()\nprint(json.dumps(1))")
	v = verify()

	assert [r["status"] for r in runs] == ["Completed"], runs
	assert stock0 == -20000 and stock1 == -40000, (stock0, stock1)
	assert len(ple0) == 1 and len(ple1) == 1, "exactly one Payment Ledger row before and after: no duplicate"
	assert ple1[0]["name"] != ple0[0]["name"], "the row was deleted and submitted again by the run"
	assert float(ple1[0]["amount"]) == float(ple0[0]["amount"]) and not ple1[0]["delinked"] and out1 == out0
	assert len(ple_del) == 1 and ple_del[0]["row_name"] == ple0[0]["name"] and float(ple_del[0]["old"]["amount"]) == float(ple0[0]["amount"])
	assert len(gl_del) == len(gl0)
	assert sql(aple_sql, si)[0]["n"] == 0
	assert refusals == 0 and report["stock_differs_from_gl"] == [] and new_problems(v) == []
	record(before=f"item {item}: receipt 10 at 10,000; stock sales invoice {si} of 2 at 15,000 (stock GL {stock0}, one PLE row "
	              f"{ple0[0]['name']} amount {ple0[0]['amount']}, outstanding {out0})",
	       operation=f"late receipt {late} of 5 at 20,000 at 09:00; the hourly repost job run by a worker",
	       expected="run Completed; invoice stock GL -40,000; its PLE row deleted (copied under the run) and submitted again: still "
	                "exactly one row, same amount, outstanding unchanged; no Advance Payment Ledger row; no D18 refusal; verify clean",
	       actual=f"RIV {runs[0]['status']}; stock GL {stock0} -> {stock1}; PLE {[p['name'] for p in ple0]} -> {[p['name'] for p in ple1]} "
	              f"amount {ple1[0]['amount']}; outstanding {out0} -> {out1}; PLE copies {len(ple_del)}, GL copies {len(gl_del)} of "
	              f"{len(gl0)}; APLE {sql(aple_sql, si)[0]['n']}; refusals {refusals}; report differences {report['stock_differs_from_gl']}; "
	              f"verify new problems {new_problems(v)}",
	       db_evidence={"run": run, "ple_before": ple0, "ple_after": ple1,
	                    "ple_copy": {k: ple_del[0][k] for k in ("id", "row_name", "db_user", "run")}})
