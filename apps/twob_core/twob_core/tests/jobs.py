"""Background-job entry points used by test_bypass (enqueued server-side only; not whitelisted)."""

import frappe


def submit_doc(doctype, name):
	frappe.get_doc(doctype, name).submit()
	frappe.db.commit()
