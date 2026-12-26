"""G56 M1-A' integration tests. They run only against the throw-away site g56-core-run1.localhost
(TWOB_SITE), where the archive is enabled; on every other site they are not collected.

Each test records its evidence (state before, operation, expected, actual, database evidence); the
result PASS / FAIL is taken from the test outcome and written to evidence/g56-m1a/integration-results.json.
"""
import json
import os
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from m1a_lib import ROOT, SITE  # noqa: E402

if os.environ.get("TWOB_SITE") != SITE:
	collect_ignore_glob = ["test_*.py"]

_RECORDS = {}
OUT = ROOT / "evidence" / "g56-m1a" / "integration-results.json"
OUT_M1B = ROOT / "evidence" / "g56-m1b" / "integration-results.json"  # tests of M1-B' (test_m1b_*)


@pytest.fixture
def record(request):
	def _record(**kw):
		_RECORDS.setdefault(request.node.nodeid, {}).update(kw)
	return _record


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
	outcome = yield
	rep = outcome.get_result()
	if rep.when == "call":
		entry = _RECORDS.setdefault(item.nodeid, {})
		entry["result"] = "PASS" if rep.passed else "FAIL"
		if rep.failed:
			entry["failure"] = str(rep.longrepr)[-1500:]


def pytest_sessionfinish(session, exitstatus):
	for out, records in ((OUT, {k: v for k, v in _RECORDS.items() if "test_m1b_" not in k}),
	                     (OUT_M1B, {k: v for k, v in _RECORDS.items() if "test_m1b_" in k})):
		if not records:
			continue
		out.parent.mkdir(parents=True, exist_ok=True)
		old = json.loads(out.read_text()) if out.exists() else {}
		old.update(records)
		out.write_text(json.dumps(old, indent=1, default=str, ensure_ascii=False))
