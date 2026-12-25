"""The case of dev.localhost repeated: a count is approved and posted, then late documents change it."""
from g56_lib import *  # noqa: F403
from policy_lib import denied


def test_every_replaced_row_is_kept_and_reported(admin, s, setup):
	item = new_item(admin)
	receipt(s["ws"], setup, item, 10, "2026-12-15", "10:00:00")
	issue(s, setup, item, 1, "2026-12-15", "10:10:00")
	sr = count(admin, s, setup, item, 3, "2026-12-15", "11:00:00")
	before = ledger(sr)
	assert sorted((float(r["debit"]), float(r["credit"])) for r in before) == [(0, 60000), (60000, 0)]
	assert not archived(sr) and not run_of(item), "documents in the right order replace nothing"

	receipt(s["ws"], setup, item, 3, "2026-12-15", "09:00:00")  # late: before everything else
	assert [r["status"] for r in run_of(item)] == ["Queued"]
	run_reposts()
	runs = run_of(item)
	assert [r["status"] for r in runs] == ["Completed"]

	after = ledger(sr)
	assert sorted((float(r["debit"]), float(r["credit"])) for r in after) == [(0, 90000), (90000, 0)]
	assert {str(r["posting_date"]) for r in after} == {"2026-12-15"}
	copies = [r for r in archived(sr) if r["op"] == "DELETE"]
	assert {r["row_name"] for r in copies} == {r["name"] for r in before}
	assert sorted((float(r["old"]["debit"]), float(r["old"]["credit"])) for r in copies) == [(0, 60000), (60000, 0)]
	assert {r["run"] for r in copies} == {runs[0]["name"]}
	stock = [r for r in archived(sr, "Stock Ledger Entry") if r["run"] == runs[0]["name"]]
	assert float(stock[0]["old"]["stock_value_difference"]) == -60000 and float(stock[-1]["new"]["stock_value_difference"]) == -90000

	rep = report(s["chief"], runs[0]["name"])
	doc = next(d for d in rep["documents"] if d["document"] == sr)
	assert doc["amounts_changed"] and doc["approved_amount"] == 60000 and doc["amount_now"] == 90000 and doc["matches_approval"] is False
	assert sorted(x["difference"] for x in doc["lines"]) == [-30000, 30000]
	assert rep["stock_differs_from_gl"] == [] and rep["causes"][0]["user"] == "ws@policy.test" and rep["causes"][0]["action"] == "Submit"
	res = verify()
	assert res["ok"] and res["unsealed"] == 0, res


def test_run_is_confirmed_by_another_person(admin, s, setup):
	item = new_item(admin)
	receipt(s["ws"], setup, item, 5, "2026-12-15", "10:00:00")
	receipt(s["ws"], setup, item, 5, "2026-12-15", "09:00:00")
	run_reposts()
	run = run_of(item)[0]["name"]
	for who in ("ws", "wm", "accountant", "auditor", "auditor_tb2", "chief_nas", "cfo_nas"):
		denied(s[who].call, "twob_ledger.runs.confirm", run=run, comment="ok")
	for who in ("ws", "wm", "auditor_tb2", "chief_nas"):
		denied(s[who].call, "twob_ledger.runs.get_report", run=run)
	denied(admin.call, "twob_ledger.runs.confirm", run=run, comment="ok")
	s["chief"].call("twob_ledger.runs.confirm", run=run, comment="checked")
	assert report(s["auditor"], run)["events"][-1]["event"] == "Confirmed"
