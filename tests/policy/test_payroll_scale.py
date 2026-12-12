"""Large-payroll measurement (Sprint 1.3B), not part of the regular suite.

    TWOB_PERF_SLIPS=50,100,200 .venv/bin/python -m pytest tests/policy/test_payroll_scale.py -s -p no:cacheprovider

For each size: hire N employees (salary assignments approved), approve and submit the Payroll Entry
(Frappe HR creates the slips; above 30 it uses a background job), then time the final approval
that posts every slip and the accrual atomically in one web request, and the approved cancellation.
Container CPU / memory are sampled during each timed call. Results go to $TWOB_PERF_OUT (JSON lines).
"""
import json
import os
import subprocess
import threading
import time

import pytest
from policy_lib import COMPANY, approve, request, uniq
from test_payroll import hire, masters, slips  # noqa: F401

SIZES = [int(x) for x in os.environ.get("TWOB_PERF_SLIPS", "").split(",") if x.strip()]
OUT = os.environ.get("TWOB_PERF_OUT", "tests/.artifacts/perf/payroll-scale.jsonl")
CONTAINERS = os.environ.get("TWOB_PERF_CONTAINERS", "twob-dev-backend-1,twob-dev-db-1,twob-dev-queue-long-1").split(",")
pytestmark = pytest.mark.skipif(not SIZES, reason="set TWOB_PERF_SLIPS to run the payroll measurement")


class Sampler(threading.Thread):
	def __init__(self):
		super().__init__(daemon=True)
		self.stop, self.peak = threading.Event(), {}

	def run(self):
		while not self.stop.is_set():
			out = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{.Name}} {{.CPUPerc}} {{.MemUsage}}", *CONTAINERS],
			                     capture_output=True, text=True).stdout
			for line in out.splitlines():
				name, cpu, mem = line.split(" ", 2)
				cpu = float(cpu.rstrip("%"))
				mib = mem.split(" / ")[0]
				mib = float(mib[:-3]) * (1024 if mib.endswith("GiB") else 1) if mib.endswith("iB") else 0
				p = self.peak.setdefault(name, {"cpu_pct": 0, "mem_mib": 0})
				p["cpu_pct"], p["mem_mib"] = max(p["cpu_pct"], cpu), max(p["mem_mib"], mib)


def timed(fn):
	s = Sampler()
	s.start()
	t = time.monotonic()
	try:
		res = fn()
		elapsed = time.monotonic() - t  # before waiting for the sampler's last `docker stats` call
	finally:
		s.stop.set()
		s.join()
	return elapsed, res, s.peak


@pytest.mark.parametrize("n", SIZES)
def test_payroll_scale(admin, s, masters, n):
	branch = uniq("TB Perf")
	admin.insert({"doctype": "Branch", "branch": branch})
	t0 = time.monotonic()
	emps = [hire(s, admin, masters, branch, 3_000_000 + i * 1000) for i in range(n)]
	hire_s = time.monotonic() - t0
	pe = s["hrm"].insert({"doctype": "Payroll Entry", "company": COMPANY, "start_date": "2026-12-01",
	                      "end_date": "2026-12-31", "posting_date": "2026-12-10", "payroll_frequency": "Monthly",
	                      "currency": "UZS", "exchange_rate": 1, "payroll_payable_account": masters["payable"],
	                      "cost_center": masters["cost_center"], "branch": branch,
	                      "employees": [{"employee": e} for e in emps]})["name"]
	r = request(s["hrm"], "Payroll Entry", pe)
	t0 = time.monotonic()
	approve(s["hrm2"], r["request"])
	while len(slips(admin, pe)) < n:  # above 30 employees Frappe HR creates the slips in a background job
		assert time.monotonic() - t0 < 1800, "slip creation did not finish"
		time.sleep(2)
	create_s = time.monotonic() - t0
	rp = request(s["hrm"], "Payroll Entry", pe, "Post Payroll")
	approve(s["hrm2"], rp["request"])
	post_s, res, post_peak = timed(lambda: approve(s["cfo"], rp["request"]))
	assert res["posted"] is True and all(x["docstatus"] == 1 for x in slips(admin, pe))
	rc = request(s["hrm"], "Payroll Entry", pe, "Cancel", "perf measurement")
	approve(s["hrm2"], rc["request"])
	cancel_s, res, cancel_peak = timed(lambda: approve(s["cfo"], rc["request"]))
	assert res["posted"] is True and all(x["docstatus"] == 2 for x in slips(admin, pe))
	row = {"slips": n, "payroll_entry": pe, "hire_s": round(hire_s, 1), "slip_creation_s": round(create_s, 1),
	       "post_request_s": round(post_s, 2), "post_ms_per_slip": round(post_s * 1000 / n),
	       "cancel_request_s": round(cancel_s, 2), "cancel_ms_per_slip": round(cancel_s * 1000 / n),
	       "post_peak": post_peak, "cancel_peak": cancel_peak}
	print(json.dumps(row))
	os.makedirs(os.path.dirname(OUT), exist_ok=True)
	with open(OUT, "a") as f:
		f.write(json.dumps(row) + "\n")
