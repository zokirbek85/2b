"""Background-job entry points used by test_bypass (enqueued server-side only; not whitelisted)."""

import frappe


def submit_doc(doctype, name):
	frappe.get_doc(doctype, name).submit()
	frappe.db.commit()


def approve_request(request):
	"""Runs as the enqueuing user (Administrator for scheduler/system jobs)."""
	from twob_core.approvals.engine import approve

	approve(request, "from a background job")
	frappe.db.commit()
