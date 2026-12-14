"""A version of the statutory chart of accounts. Dual-controlled; activated versions are history."""

from frappe.model.document import Document

from twob_uz.charts import template


class TwoBChartTemplate(Document):
	def validate(self):
		template.validate(self)

	def on_update(self):
		template.on_update(self)

	def on_trash(self):
		template.protect_delete(self)
