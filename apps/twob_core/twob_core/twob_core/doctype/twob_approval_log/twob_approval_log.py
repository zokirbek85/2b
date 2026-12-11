"""Immutable audit trail of approval events. Written only by the approval engine."""

import frappe
from frappe import _
from frappe.model.document import Document


class TwoBApprovalLog(Document):
	def validate(self):
		if not self.is_new():
			frappe.throw(_("Approval log entries are immutable."), frappe.PermissionError)
		if not self.flags.twob_engine:
			frappe.throw(_("Approval log entries are written only by the approval engine."), frappe.PermissionError)

	def on_trash(self):
		frappe.throw(_("Approval log entries cannot be deleted."), frappe.PermissionError)
