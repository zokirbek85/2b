"""Fault injection for failure tests (Sprint 1.3B / B2).

Inert unless the site config has `allow_tests` true (dev/test sites only; production must not) AND
a fault was armed from the server console (`set_fault`, refused in web requests). Faults are stored
in the site's Redis cache so a running web worker sees them without a restart.

Injection points:
  salary_slip.before_submit   a salary slip fails while it is being submitted (name = slip)
  payroll.accrual_on_submit   the payroll accrual entry fails after its ledger rows were written (name = payroll entry)
  payroll.before_mark_used    everything was posted, then a failure before the approval is consumed (name = payroll entry)
  payroll_cancel.after_slip   a payroll cancellation fails after this slip was cancelled (name = slip)
  payroll_cancel.journal_on_cancel  a payroll journal entry fails after its reversal rows were written (name = payroll entry)
  payroll_cancel.before_log   everything was cancelled and verified, then a failure (name = payroll entry)
"""

import frappe
from frappe import _

KEY = "twob_fault_injection"


class FaultInjected(frappe.ValidationError):
	pass


def _armed() -> dict:
	if not frappe.conf.get("allow_tests"):
		return {}
	return frappe.cache.get_value(KEY) or {}


def maybe_fail(point: str, name: str | None = None):
	target = _armed().get(point)
	if target and (target == "*" or target == name):
		frappe.throw(_("Injected test fault at {0} ({1})").format(point, name or "-"), FaultInjected)


def _console_only():
	if getattr(frappe.local, "request", None) or not frappe.conf.get("allow_tests"):
		frappe.throw(_("Fault injection is available only from the console of a test site."), frappe.PermissionError)


def set_fault(point: str, name: str = "*"):
	_console_only()
	faults = frappe.cache.get_value(KEY) or {}
	faults[point] = name
	frappe.cache.set_value(KEY, faults)
	print(faults)


def clear_faults():
	_console_only()
	frappe.cache.delete_value(KEY)
	print({})


def on_slip_before_submit(doc, method=None):
	maybe_fail("salary_slip.before_submit", doc.name)
