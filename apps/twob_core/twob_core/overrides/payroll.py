"""Frappe HR's bulk slip submission is refused on 2B sites (B1, PO decision 2026-12-12).

`Payroll Entry.submit_salary_slips` (the "Submit Salary Slip" button, also reachable through
run_doc_method / the REST API, and its >30-slip background-job variant) posts slips one by one
and can leave a payroll partially posted. On a 2B site payroll is posted only by
twob_core.approvals.payroll.post_payroll under an approved "Post Payroll" request.

Cancellation (B3): a Payroll Entry is cancelled only by twob_core.approvals.payroll.cancel_payroll
under an approved cancellation request, always synchronously in one transaction (Frappe HR would
queue payrolls with more than 50 slips as a background job), and posted salary slips are kept as
cancelled records instead of being deleted (posted records are never deleted on 2B).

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

	def cancel(self):
		from twob_core.approvals.payroll import run_cancellation

		self.check_permission("cancel")
		return run_cancellation(self)

	def delete_linked_salary_slips(self):
		"""2B: posted slips are cancelled (reversed) and kept; only never-posted drafts are deleted."""
		from twob_core.testing import maybe_fail

		for slip in sorted(self.get_linked_salary_slips(), key=lambda r: r.name):
			if slip.docstatus == 1:
				frappe.get_doc("Salary Slip", slip.name).cancel()
				maybe_fail("payroll_cancel.after_slip", slip.name)
			elif slip.docstatus == 0:
				frappe.delete_doc("Salary Slip", slip.name)
