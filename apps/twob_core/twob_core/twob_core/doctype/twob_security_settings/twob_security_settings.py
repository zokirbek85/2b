"""2B security settings (stock operations per role, chart-of-accounts authority). Dual-controlled."""

import json

import frappe
from frappe.model.document import Document


class TwoBSecuritySettings(Document):
	def validate(self):
		from twob_core import dual_control

		dual_control.on_validate(self)

	def on_update(self):
		from twob_core import dual_control

		dual_control.on_update(self)


def active_settings() -> dict:
	"""The activated settings (what the guards enforce)."""
	raw = frappe.db.get_single_value("TwoB Security Settings", "active_config")
	return json.loads(raw) if raw else {"stock_operations": [], "chart_authority_roles": []}
