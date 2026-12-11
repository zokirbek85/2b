"""Pending-approvals dashboard: requests the current user is authorized to decide now."""

from frappe import _

from twob_core.approvals.engine import get_my_pending_approvals


def execute(filters=None):
	columns = [
		{"fieldname": "request", "label": _("Request"), "fieldtype": "Link", "options": "TwoB Approval Request", "width": 140},
		{"fieldname": "reference_doctype", "label": _("Document Type"), "fieldtype": "Link", "options": "DocType", "width": 140},
		{"fieldname": "reference_name", "label": _("Document"), "fieldtype": "Dynamic Link", "options": "reference_doctype", "width": 170},
		{"fieldname": "purpose", "label": _("Action"), "fieldtype": "Data", "width": 80},
		{"fieldname": "company", "label": _("Company"), "fieldtype": "Link", "options": "Company", "width": 140},
		{"fieldname": "amount", "label": _("Amount"), "fieldtype": "Float", "width": 140},
		{"fieldname": "currency", "label": _("Currency"), "fieldtype": "Link", "options": "Currency", "width": 70},
		{"fieldname": "level", "label": _("Level"), "fieldtype": "Int", "width": 60},
		{"fieldname": "total_levels", "label": _("of"), "fieldtype": "Int", "width": 50},
		{"fieldname": "approver_role", "label": _("Your Role"), "fieldtype": "Data", "width": 170},
		{"fieldname": "requested_by", "label": _("Requested By"), "fieldtype": "Link", "options": "User", "width": 160},
		{"fieldname": "requested_on", "label": _("Requested On"), "fieldtype": "Datetime", "width": 150},
		{"fieldname": "rule", "label": _("Rule"), "fieldtype": "Link", "options": "TwoB Approval Rule", "width": 160},
	]
	data = get_my_pending_approvals()
	if filters and filters.get("company"):
		data = [d for d in data if d["company"] == filters["company"]]
	return columns, data
