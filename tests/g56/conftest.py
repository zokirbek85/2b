"""G56 proof: only ui-run1.localhost. Users, roles and rules are those of tests/policy."""
import importlib.util
import pathlib

import pytest
from frappe_client import SITE

if SITE != "ui-run1.localhost":  # the app is installed nowhere else
	collect_ignore_glob = ["test_*.py"]

_spec = importlib.util.spec_from_file_location("policy_conftest", pathlib.Path(__file__).parents[1] / "policy" / "conftest.py")
_policy = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_policy)
admin, setup, users, s, rules = _policy.admin, _policy.setup, _policy.users, _policy.s, _policy.rules


@pytest.fixture(scope="session", autouse=True)
def late_control_off_afterwards():
	from g56_lib import late_control

	late_control(None)
	yield
	late_control(None)
