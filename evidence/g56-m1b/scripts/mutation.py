"""Mutation check of the M1-B' protections: each protection is removed from ledger/runs.py, the named test is run on
g56-core-run1, the file is restored and compared byte for byte. Rounds marked restart need the bench processes reloaded."""
import filecmp, shutil, subprocess, sys, time, pathlib
ROOT = pathlib.Path(__file__).resolve().parents[3]
F = ROOT / "apps/twob_core/twob_core/ledger/runs.py"
BAK = pathlib.Path("/private/tmp/claude-501/s/566968045456/scratchpad/runs.py.orig")
MUT = [
	("condition 3 (repost job) removed", "if not run or not _in_repost_job():  # condition 3", "if not run:  # condition 3", "test_24", False),
	("condition 5 (event of this connection) removed", "or last.conn != _conn():", ":", "test_24", False),
	("condition 7 (company) removed", 'if doc.get("company") != riv[0].company:  # condition 7', "if False:  # condition 7", "test_24", False),
	("RIV without a person accepted", "		frappe.throw(_(\"A recalculation of stock value needs a source document and a named person.\"), RunRefused)",
	 "		cause = (RIV, doc.name, \"Created\", user)", "test_26", False),
	("preflight refuses nothing", "	if gaps := archive.protection_gaps():\n		return _(\"the ledger archive is not protected", "	if False:\n		return _(\"the ledger archive is not protected", "test_21", True),
	("ERPNext restart_reposting not closed", "if archive.enabled() and frappe.flags.twob_g56_restart != self.name:", "if False:", "test_23", True),
	("Payment Ledger Entry left out of the exception", 'ROWS = frozenset({"GL Entry", "Payment Ledger Entry", "Advance Payment Ledger Entry"})',
	 'ROWS = frozenset({"GL Entry", "Advance Payment Ledger Entry"})', "test_30", True),
]
import os
if os.environ.get("MUT_ONLY"):  # run only the mutations whose test is named
	MUT = [m for m in MUT if m[3] == os.environ["MUT_ONLY"]]
def restart():
	subprocess.run(["docker", "restart", "twob-dev-backend-1", "twob-dev-queue-long-1", "twob-dev-queue-short-1", "twob-dev-scheduler-1"], capture_output=True)
	time.sleep(25)
def pytest(k):
	r = subprocess.run([str(ROOT / ".venv/bin/python"), "-m", "pytest", "tests/g56_core/test_m1b_runs.py", "-q", "-p", "no:cacheprovider", "-k", k],
	                   cwd=ROOT, env={"TWOB_SITE": "g56-core-run1.localhost", "PATH": "/usr/bin:/bin:/usr/local/bin"}, capture_output=True, text=True)
	return r.stdout.strip().splitlines()[-1]
shutil.copy2(F, BAK)
for name, old, new, test, needs_restart in MUT:
	src = BAK.read_text(); assert src.count(old) == 1, name
	F.write_text(src.replace(old, new))
	if needs_restart: restart()
	try:
		res = pytest(test)
	finally:
		shutil.copy2(BAK, F)
		if needs_restart: restart()
	print(f"{name}\t{test}\t{res}\trestored identical: {filecmp.cmp(BAK, F, shallow=False)}", flush=True)
