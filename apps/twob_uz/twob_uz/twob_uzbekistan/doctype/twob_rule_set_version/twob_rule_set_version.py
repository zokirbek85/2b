"""One effective-dated version of a standard's rules, with its legal source. Dual-controlled."""

from frappe.model.document import Document

from twob_uz.frameworks import registry


class TwoBRuleSetVersion(Document):
	def validate(self):
		registry.validate_rule_version(self)

	def on_update(self):
		registry.on_update(self)

	def on_trash(self):
		registry.protect_delete(self)
