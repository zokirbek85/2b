"""Change of the outgoing mail account by two persons. Written only by twob_core.mail_control."""

import frappe
from frappe import _
from frappe.model.document import Document


class TwoBMailChange(Document):
	def before_validate(self):
		if not frappe.flags.twob_mail_apply:
			frappe.throw(_("Changes of the outgoing mail are made through request / approve / reject only."), frappe.PermissionError)

	def on_trash(self):
		frappe.throw(_("Mail changes are part of the audit trail and cannot be deleted."), frappe.PermissionError)
