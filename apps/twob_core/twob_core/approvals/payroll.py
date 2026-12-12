"""Atomic payroll posting (Sprint 1.3B / B1, PO decision 2026-12-12).

Frappe HR's own path (`Payroll Entry.submit_salary_slips` → `submit_salary_slips_for_employees`)
submits slips one by one behind savepoints, silently skips slips that fail validation or have a
negative net pay, posts the accrual entry for the rest, and commits. That allows partial posting.

For 2B companies that path is refused (overrides/payroll.py). Payroll is posted only here, under an
approved, unused, unchanged "Post Payroll" request, in the caller's single transaction:

  lock every slip of the payroll → verify the approval and its slip fingerprint → submit every draft
  slip → create and submit the accrual Journal Entry (and the employer-contribution entry, if any)
  → verify that every slip is submitted and linked to a submitted entry → mark the request used.

Any error at any step raises, so the whole operation (slips, journal entries, ledger rows, request,
log) is rolled back with the transaction. Frappe HR code is used unmodified.
"""

import frappe
from frappe import _
from frappe.utils import flt, now_datetime


def posting_in_progress(payroll_entry: str | None) -> bool:
	"""True while post_payroll() is posting this Payroll Entry (server-side flag; clients cannot set it)."""
	return bool(payroll_entry) and frappe.flags.twob_posting_payroll == payroll_entry


def payroll_journal_entries(payroll_entry: str) -> list[str]:
	return sorted(set(frappe.get_all(
		"Journal Entry Account",
		filters={"reference_type": "Payroll Entry", "reference_name": payroll_entry, "docstatus": ["<", 2]},
		pluck="parent",
	)))


def post_payroll(payroll_entry: str, request: str) -> dict:
	"""Post all salary slips and the accrual entry of an approved payroll, all or nothing.

	Runs with the permissions of the current session user (the engine switches to the requester).
	Never commits; the caller's transaction decides."""
	from twob_core.approvals import engine

	pe = frappe.get_doc("Payroll Entry", payroll_entry)
	pe.check_permission("write")
	if pe.docstatus != 1:
		frappe.throw(_("Payroll Entry {0} is not submitted.").format(pe.name))

	# lock the slips first, then check the approval against exactly what will be posted
	drafts = pe.get_sal_slip_list(ss_status=0, as_dict=True, for_update=True)
	already = pe.get_sal_slip_list(ss_status=1, as_dict=True, for_update=True)  # approved individually, not yet accrued
	req = engine.payroll_posting_request(pe.name)
	if req.name != request:
		frappe.throw(_("Approval {0} is not the current payroll posting approval of {1}.").format(request, pe.name),
		             engine.ApprovalRequiredError)
	if not drafts and not already:
		frappe.throw(_("Payroll {0} has no salary slips to post.").format(pe.name))

	negative = [s.name for s in drafts if flt(frappe.db.get_value("Salary Slip", s.name, "net_pay")) < 0]
	if negative:
		frappe.throw(_("Payroll {0} was not posted: net pay is negative on {1}. Nothing was posted.").format(
			pe.name, ", ".join(negative)), title=_("Payroll not posted"))

	prev_flag, prev_via = frappe.flags.twob_posting_payroll, frappe.flags.via_payroll_entry
	frappe.flags.twob_posting_payroll = pe.name
	frappe.flags.via_payroll_entry = True  # what Frappe HR sets for slips posted by a payroll run
	try:
		submitted = []
		for row in drafts:
			slip = frappe.get_doc("Salary Slip", row.name)
			slip.submit()  # no savepoint: one failure aborts the whole posting
			submitted.append(slip)
		pe.make_accrual_jv_entry(submitted + already)
	finally:
		frappe.flags.twob_posting_payroll, frappe.flags.via_payroll_entry = prev_flag, prev_via

	# verify the result before the approval is consumed
	slips = frappe.get_all("Salary Slip", filters={"payroll_entry": pe.name, "docstatus": ["<", 2]},
	                       fields=["name", "docstatus", "journal_entry"])
	not_posted = [s.name for s in slips if s.docstatus != 1 or not s.journal_entry]
	jes = payroll_journal_entries(pe.name)
	unposted_jes = [j for j in jes if frappe.db.get_value("Journal Entry", j, "docstatus") != 1]
	if not_posted or not jes or unposted_jes:
		frappe.throw(_("Payroll {0} was not posted completely (slips: {1}; journal entries: {2}). Nothing was posted.").format(
			pe.name, ", ".join(not_posted) or "-", ", ".join(unposted_jes) or ("-" if jes else _("none"))),
			title=_("Payroll not posted"))

	pe.db_set({"salary_slips_submitted": 1, "status": "Submitted", "error_message": ""})
	req.posted_on = now_datetime()
	engine._save_request(req)
	engine._log("Posted", req, comment=_("Payroll posted atomically: {0} salary slips, journal entries {1}").format(
		len(slips), ", ".join(jes)))
	pe.email_salary_slip(submitted)
	return {"payroll_entry": pe.name, "salary_slips": [s.name for s in slips], "journal_entries": jes}


@frappe.whitelist(methods=["POST"])
def post_approved_payroll(payroll_entry: str):
	"""For Post Payroll rules without auto-post: the requester posts an approved payroll later."""
	from twob_core.approvals import engine

	user = frappe.session.user
	if user in ("Administrator", "Guest"):
		frappe.throw(_("Payroll is posted by a named user."), frappe.PermissionError)
	pe = frappe.get_doc("Payroll Entry", payroll_entry)
	req = engine.payroll_posting_request(pe.name)
	engine.assert_requester_can_execute(user, pe, "Post Payroll")
	return post_payroll(pe.name, req.name)
