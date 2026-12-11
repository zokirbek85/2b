"""Configurable approval rule (company x document type x amount band x currency x business unit)."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt


class TwoBApprovalRule(Document):
	def validate(self):
		if self.currency_mode != "Only documents in a specific currency":
			self.currency = None  # Frappe pre-fills Link defaults; "any currency" must stay empty
		if not frappe.get_meta(self.document_type).is_submittable:
			frappe.throw(_("{0} is not a submittable document type.").format(self.document_type))
		if self.purpose == "Dispose" and self.document_type != "Asset":
			frappe.throw(_("Purpose Dispose applies only to Asset."))
		if self.purpose == "Post Payroll" and self.document_type != "Payroll Entry":
			frappe.throw(_("Purpose Post Payroll applies only to Payroll Entry."))
		if flt(self.max_amount) and flt(self.max_amount) <= flt(self.min_amount):
			frappe.throw(_("Maximum amount must be greater than minimum amount (or 0 for no limit)."))
		if not self.levels:
			frappe.throw(_("At least one approval level is required."))
		seen = set()
		for i, row in enumerate(sorted(self.levels, key=lambda r: cint(r.level)), start=1):
			row.level = i
			if row.approver_role in ("Guest", "All") or not row.approver_role:
				frappe.throw(_("Level {0}: choose a specific approver role.").format(i))
			key = (row.approver_role, row.approver_user)
			if row.approver_user and key in seen:
				frappe.throw(_("The same user cannot be required at two levels (separation of duties)."))
			seen.add(key)
		if self.cost_center and frappe.db.get_value("Cost Center", self.cost_center, "company") != self.company:
			frappe.throw(_("Cost center {0} does not belong to {1}.").format(self.cost_center, self.company))
		if self.amount_field and not frappe.get_meta(self.document_type).has_field(self.amount_field):
			frappe.throw(_("{0} has no field {1}.").format(self.document_type, self.amount_field))
		if (self.condition or "").strip():
			compile(self.condition.strip(), "<condition>", "eval")
		from twob_core import dual_control

		dual_control.on_validate(self)

	def on_update(self):
		from twob_core import dual_control
		from twob_core.approvals.engine import clear_rule_cache
		from twob_core.setup.policy import ensure_approval_fields

		dual_control.on_update(self)
		clear_rule_cache()
		ensure_approval_fields(self.document_type)

	def on_trash(self):
		if self.active_config or frappe.db.exists("TwoB Approval Request", {"rule": self.name}):
			frappe.throw(_("Rule {0} has been in force; disable it (with dual control) instead of deleting.").format(self.name),
			             frappe.PermissionError)
		from twob_core.approvals.engine import clear_rule_cache

		clear_rule_cache()
