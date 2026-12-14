"""Which chart a company uses; activation creates its accounts. Dual-controlled."""

from frappe.model.document import Document

from twob_uz.charts import company_chart


class TwoBCompanyChart(Document):
	def validate(self):
		company_chart.validate(self)

	def on_update(self):
		company_chart.on_update(self)

	def on_trash(self):
		company_chart.protect_delete(self)
