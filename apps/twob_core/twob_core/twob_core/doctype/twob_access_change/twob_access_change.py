"""Dual-authorized access change (roles and user permissions). Written only by twob_core.access."""

import frappe
from frappe import _
from frappe.model.document import Document


class TwoBAccessChange(Document):
	def validate(self):
		if not self.flags.twob_engine:
			frappe.throw(_("Access changes are made through request / approve / reject only."), frappe.PermissionError)

	def on_trash(self):
		frappe.throw(_("Access changes are part of the audit trail and cannot be deleted."), frappe.PermissionError)
