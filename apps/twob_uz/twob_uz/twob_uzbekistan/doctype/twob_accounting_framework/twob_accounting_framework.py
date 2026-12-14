"""Accounting framework (NAS/BHMS, NFRS, IFRS). Dual-controlled; see twob_uz.frameworks."""

from frappe.model.document import Document

from twob_uz.frameworks import registry


class TwoBAccountingFramework(Document):
	def validate(self):
		registry.validate_framework(self)

	def on_update(self):
		registry.on_update(self)

	def on_trash(self):
		registry.protect_delete(self)
