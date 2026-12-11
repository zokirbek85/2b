"""Immutable, hash-chained audit trail. Written only by twob_core (engine, dual control, access)."""

import frappe
from frappe import _
from frappe.model.document import Document

from twob_core.audit import chain


class TwoBApprovalLog(Document):
	def validate(self):
		if not self.is_new():
			frappe.throw(_("Approval log entries are immutable."), frappe.PermissionError)
		if not self.flags.twob_engine:
			frappe.throw(_("Approval log entries are written only by the approval engine."), frappe.PermissionError)
		chain(self)  # name is set by now; it is part of the hashed content

	def on_trash(self):
		frappe.throw(_("Approval log entries cannot be deleted."), frappe.PermissionError)
