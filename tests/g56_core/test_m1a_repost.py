"""G56 M1-A' with ERPNext's real repost (Repost Item Valuation, run as Administrator like the scheduler).

D18 refuses a repost run from the console (no background repost job; M1-B' exception condition 3). So
this repost still fails when it must write new GL rows (the defect found by the proof). Since M1-B' every
copy carries the run identifier (the RIV). What M1-A' must show: every stock row the repost changed before the
failure is copied, and the GL deletions that were rolled back with the failing chunk leave no copy
and no change. Users, roles and rules are those of tests/policy.
"""
import importlib.util
import json
import pathlib

_HERE = pathlib.Path(__file__).resolve()


def _load(name, path):
	spec = importlib.util.spec_from_file_location(name, path)
	mod = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(mod)
	return mod


_policy = _load("policy_conftest_m1a", _HERE.parents[1] / "policy" / "conftest.py")
admin, setup, users, s, rules = _policy.admin, _policy.setup, _policy.users, _policy.s, _policy.rules
_g56 = _load("stock_lib_m1a", _HERE.parent / "stock_lib.py")  # stock helpers, moved from the proof library

from m1a_lib import archive_rows, new_problems, sql, verify  # noqa: E402


def test_17_real_repost_copies_what_it_changed(record, admin, s, setup):
	item = _g56.new_item(admin)
	_g56.receipt(s["ws"], setup, item, 10, "2026-12-15", "10:00:00")
	_g56.issue(s, setup, item, 1, "2026-12-15", "10:10:00")
	sr = _g56.count(admin, s, setup, item, 3, "2026-12-15", "11:00:00")
	before = _g56.ledger(sr)
	assert sorted((float(r["debit"]), float(r["credit"])) for r in before) == [(0, 60000), (60000, 0)]
	start = sql("select coalesce(max(id), 0) m from twob_g56_archive")[0]["m"]
	assert not archive_rows("id > %s and voucher_no = %s", start, sr), "documents in the right order replace nothing"

	late = _g56.receipt(s["ws"], setup, item, 3, "2026-12-15", "09:00:00")  # late: before everything else
	queued = _g56.run_of(item)
	_g56.run_reposts()
	runs = _g56.run_of(item)
	riv = sql("select name, status, error_log from `tabRepost Item Valuation` where name=%s", runs[0]["name"])[0]
	after = _g56.ledger(sr)
	stock = sql("select name, stock_value_difference from `tabStock Ledger Entry` where voucher_no=%s and is_cancelled=0", sr)
	copies = archive_rows("id > %s", start)
	sle_copies = [c for c in copies if c["src"] == "Stock Ledger Entry" and c["op"] == "UPDATE"]
	sr_sle = [c for c in sle_copies if c["voucher_no"] == sr]
	gl_copies = [c for c in copies if c["src"] in ("GL Entry", "Payment Ledger Entry")]
	refused = sql("select count(*) n from `tabTwoB Approval Log` where action='Administrator Action Refused' and comment like %s",
	              "%GL Entry%")
	v = verify()

	assert [r["status"] for r in queued] == ["Queued"]
	assert riv["status"] == "Failed" and "Administrator cannot submit business documents" in (riv["error_log"] or "")
	# GL untouched: same rows, same amounts (the GL chunk was rolled back, with its copies)
	assert {r["name"] for r in after} == {r["name"] for r in before}
	assert sorted((float(r["debit"]), float(r["credit"])) for r in after) == [(0, 60000), (60000, 0)]
	assert not gl_copies
	# stock changed and committed before the GL phase: every change copied, old and new value kept
	assert float(stock[0]["stock_value_difference"]) == -90000
	# since D50 the stock copy keeps the full old row only; the new value is the live row (asserted above)
	assert len(sr_sle) == 1 and float(sr_sle[0]["old"]["stock_value_difference"]) == -60000 and sr_sle[0]["new"] is None
	# since M1-B' (D47) every copy names its cause: the repost run, or the late receipt whose posting shifted later
	# stock rows before the repost. The console repost itself is still refused by D18 (no repost job)
	# (only this item's documents: repost_entries() also takes up other runs still queued on the site)
	mine = {r["voucher_no"] for r in sql("select distinct voucher_no from `tabStock Ledger Entry` where item_code=%s", item)}
	assert {c["run"] for c in copies if c["voucher_no"] in mine} == {riv["name"], f"Purchase Receipt {late}"}, \
		{(c["voucher_no"], c["run"]) for c in copies}
	assert all(c["run"] == riv["name"] for c in sr_sle), "the count's stock row was changed by the repost run"
	assert new_problems(v) == []
	record(before=f"item {item}: receipt 10, issue 1, count {sr} to 3 (GL 60,000); archive max id {start}",
	       operation=f"late receipt {late} at 09:00; repost_entries() as Administrator (what the hourly job does)",
	       expected="RIV Failed by D18 (unchanged in M1-A'); GL of the count unchanged and no GL copy (rolled back together); "
	                "stock rows changed before the failure are all copied with the full old row (new value: the live row, D50)",
	       actual=f"RIV {riv['status']}; GL rows same, amounts {[(float(r['debit']), float(r['credit'])) for r in after]}; "
	              f"GL/PLE copies {len(gl_copies)}; SLE UPDATE copies {len(sle_copies)}, of the count: old "
	              f"{sr_sle[0]['old']['stock_value_difference']}, new row stored {sr_sle[0]['new'] is not None}; "
	              f"stock now {stock[0]['stock_value_difference']}; D18 refusals logged {refused[0]['n']}; new verify problems "
	              f"{new_problems(v)}",
	       db_evidence={"riv": riv["name"], "error": (riv["error_log"] or "")[-300:],
	                    "sle_copies": [{k: c[k] for k in ("id", "row_name", "voucher_no", "op", "db_user", "trg_version")}
	                                   for c in sle_copies]})
	print(json.dumps({"riv": riv["name"], "sle_copies": len(sle_copies)}))
