"""VAT accounts of a company; activation creates its tax templates. Dual-controlled."""

from frappe.model.document import Document

from twob_uz.vat import setup


class TwoBVATSetup(Document):
	def validate(self):
		setup.validate(self)

	def on_update(self):
		setup.on_update(self)

	def on_trash(self):
		setup.protect_delete(self)
