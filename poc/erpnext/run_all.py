"""Run the full ERPNext PoC scenario suite in order against POC_SITE, logging to evidence/POC_RUN."""
import time, json, subprocess, sys, os
from client import EVID, SITE
steps = [["s1_setup.py"], ["s2_masters_opening.py"], ["s3_s7_transactions.py", "s3", "s6t", "s7", "s4"],
         ["s5_bank.py"], ["s6_s10_s11.py"], ["s11b_hardening.py"], ["s8_s9_reports.py"]]
t0 = time.time(); timings = []
for st in steps:
    t = time.time()
    rc = subprocess.call([sys.executable] + st)
    timings.append({"step": " ".join(st), "seconds": round(time.time() - t, 1), "rc": rc})
    if rc: break
json.dump({"site": SITE, "total_seconds": round(time.time() - t0, 1), "steps": timings},
          open(EVID / "timings.json", "w"), indent=1)
print(json.dumps(timings))
