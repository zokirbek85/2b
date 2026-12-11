"""Approval request state. Created and advanced only by twob_core.approvals.engine."""

import frappe
from frappe import _
from frappe.model.document import Document


class TwoBApprovalRequest(Document):
	def validate(self):
		if not self.flags.twob_engine:
			frappe.throw(
				_("Approval requests can only be changed through the approval actions (request, approve, reject)."),
				frappe.PermissionError,
			)

	def on_trash(self):
		frappe.throw(_("Approval requests are part of the audit trail and cannot be deleted."), frappe.PermissionError)
