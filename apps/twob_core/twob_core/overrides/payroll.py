"""Frappe HR's bulk slip submission is refused on 2B sites (B1, PO decision 2026-12-12).

`Payroll Entry.submit_salary_slips` (the "Submit Salary Slip" button, also reachable through
run_doc_method / the REST API, and its >30-slip background-job variant) posts slips one by one
and can leave a payroll partially posted. On a 2B site payroll is posted only by
twob_core.approvals.payroll.post_payroll under an approved "Post Payroll" request.

Registered through the `override_doctype_class` hook (a supported Frappe extension point);
Frappe HR's code is not modified. Every other Payroll Entry behaviour is inherited unchanged.
"""

import frappe
from frappe import _
from hrms.payroll.doctype.payroll_entry.payroll_entry import PayrollEntry

from twob_core.approvals.engine import ApprovalRequiredError


class TwoBPayrollEntry(PayrollEntry):
	@frappe.whitelist(methods=["POST"])
	def submit_salary_slips(self) -> None:
		frappe.throw(
			_("On 2B, salary slips of {0} are posted together with the accrual entry only through an approved "
			  "payroll posting request (Approval → Request payroll posting approval). Nothing was posted.").format(self.name),
			ApprovalRequiredError, title=_("Approval required"),
		)
