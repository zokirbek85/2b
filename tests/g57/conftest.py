"""G57 tests. They recreate the audit-trail triggers as the database superuser, so they run only on a
throw-away site named twice: TWOB_SITE and TWOB_G57_SITE must be equal. On every other run they are not collected.

Each test records its evidence (state before, operation, expected, actual); if TWOB_G57_RESULTS names a file,
the records and PASS / FAIL are written there.
"""
import json
import os
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

if not os.environ.get("TWOB_SITE") or os.environ.get("TWOB_SITE") != os.environ.get("TWOB_G57_SITE"):
	collect_ignore_glob = ["test_*.py"]

_RECORDS = {}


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
	out = os.environ.get("TWOB_G57_RESULTS")
	if out and _RECORDS:
		pathlib.Path(out).write_text(json.dumps(_RECORDS, indent=1, default=str, ensure_ascii=False))
