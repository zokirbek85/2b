"""Which framework a company applies in which period (primary or parallel). Dual-controlled."""

from frappe.model.document import Document

from twob_uz.frameworks import registry


class TwoBFrameworkAssignment(Document):
	def validate(self):
		registry.validate_assignment(self)

	def on_update(self):
		registry.on_update(self)

	def on_trash(self):
		registry.protect_delete(self)
