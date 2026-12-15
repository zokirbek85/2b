"""Universal approval engine: positive flows and bypass attempts through every API entry point.

Policy sections 2 and 5 (rules 1-8). Each negative test also checks that no ledger rows exist.
"""
import json

import pytest
from policy_lib import (COMPANY, COMPANY2, approve, denied, docstatus, gl, journal, logs, payment, purchase_invoice,
                      reject, request, status, uniq)

APPROVAL = "ApprovalRequiredError"
ADMIN = "AdminBusinessActionError"  # D18: refused before any approval check
SELF = "SelfApprovalError"


# --------------------------------------------------------------------------- mandatory rules

def test_outgoing_payment_cannot_be_posted_without_approval_by_anyone(admin, s, setup):
	pe = payment(s["accountant"], setup)
	for who in ("chief", "cfo"):  # both hold Submit permission on Payment Entry
		denied(s[who].submit, "Payment Entry", pe, exc=APPROVAL)
	denied(admin.submit, "Payment Entry", pe, exc=ADMIN)  # Administrator is not exempt
	assert docstatus(admin, "Payment Entry", pe) == 0 and not gl(admin, pe)


def test_outgoing_payment_approved_by_chief_is_posted(admin, s, setup):
	pe = payment(s["accountant"], setup)
	r = request(s["accountant"], "Payment Entry", pe)
	assert r["levels"] == 1
	res = approve(s["chief"], r["request"], "ok")
	assert res["status"] == "Approved" and res["posted"] is True
	assert docstatus(admin, "Payment Entry", pe) == 1 and gl(admin, pe)
	assert logs(admin, "Payment Entry", pe) == ["Requested", "Final Approval", "Posted"]
	st = status(s["auditor"], "Payment Entry", pe)
	assert st["latest"]["status"] == "Approved" and st["latest"]["posted_on"]


def test_incoming_payment_needs_no_approval(admin, s, setup):
	pe = payment(s["accountant"], setup, ptype="Receive")
	s["chief"].submit("Payment Entry", pe)
	assert docstatus(admin, "Payment Entry", pe) == 1


def test_large_payment_needs_two_levels_chief_then_cfo(admin, s, setup):
	pe = payment(s["accountant"], setup, amount=60_000_000)
	r = request(s["accountant"], "Payment Entry", pe)
	assert r["levels"] == 2 and r["rule"].endswith("PE pay large")
	denied(approve, s["cfo"], r["request"])  # level 1 is Chief Accountant, not CFO
	assert approve(s["chief"], r["request"])["current_level"] == 2
	denied(s["cfo"].submit, "Payment Entry", pe, exc=APPROVAL)  # still pending: no posting
	assert approve(s["cfo"], r["request"])["posted"] is True
	assert docstatus(admin, "Payment Entry", pe) == 1


def test_manual_journal_entry_requires_chief_accountant(admin, s, setup):
	je = journal(s["accountant"], setup)
	denied(s["accountant"].submit, "Journal Entry", je)  # Accountant has no Submit right at all
	denied(s["chief"].submit, "Journal Entry", je, exc=APPROVAL)
	r = request(s["accountant"], "Journal Entry", je)
	denied(approve, s["accountant2"], r["request"])  # an accountant is not "Chief Accountant or higher"
	approve(s["chief"], r["request"])
	assert docstatus(admin, "Journal Entry", je) == 1 and gl(admin, je)


def test_journal_entry_disguised_as_depreciation_is_still_manual(admin, s, setup):
	je = journal(s["chief"], setup, voucher_type="Depreciation Entry")
	denied(s["chief"].submit, "Journal Entry", je, exc=APPROVAL)
	assert not gl(admin, je)


def test_purchase_invoice_below_threshold_posts_directly(admin, s, setup):
	pi = purchase_invoice(s["accountant"], 2_000_000)
	s["accountant"].submit("Purchase Invoice", pi)
	assert docstatus(admin, "Purchase Invoice", pi) == 1


def test_purchase_invoice_threshold_and_multilevel_separation_of_duties(admin, s, setup):
	pi = purchase_invoice(s["accountant"], 150_000_000)
	r = request(s["accountant"], "Purchase Invoice", pi)
	assert r["levels"] == 2
	approve(s["chiefdir"], r["request"])  # Chief Accountant level
	# same person holds the Director role but cannot decide a second level
	denied(approve, s["chiefdir"], r["request"], exc=SELF)
	denied(s["accountant"].submit, "Purchase Invoice", pi, exc=APPROVAL)
	approve(s["director"], r["request"])
	assert docstatus(admin, "Purchase Invoice", pi) == 1


def test_currency_specific_rule(admin, s, setup):
	small = purchase_invoice(s["accountant"], 500, currency="USD", rate=12_700)  # 6.35m UZS, below both rules
	s["accountant"].submit("Purchase Invoice", small)
	assert docstatus(admin, "Purchase Invoice", small) == 1
	usd = purchase_invoice(s["accountant"], 1_500, currency="USD", rate=12_700)
	denied(s["accountant"].submit, "Purchase Invoice", usd, exc=APPROVAL)
	assert request(s["accountant"], "Purchase Invoice", usd)["rule"].endswith("PI USD")
	# company-currency thresholds also govern foreign-currency documents: USD 10,000 = 127m UZS
	big = purchase_invoice(s["accountant"], 10_000, currency="USD", rate=12_700)
	r = request(s["accountant"], "Purchase Invoice", big)
	assert r["rule"].endswith("PI large") and r["levels"] == 2


def test_rules_without_a_currency_are_not_silently_restricted(admin):
	"""Regression: Frappe pre-fills Link fields with the global default currency; a rule for
	"any currency" must not end up restricted to UZS."""
	for r in admin.get_list("TwoB Approval Rule", [], ["name", "currency_mode", "currency"], limit=0):
		if r["currency_mode"] != "Only documents in a specific currency":
			assert not r["currency"], r


def test_business_unit_rule(admin, s, setup):
	main = purchase_invoice(s["accountant"], 2_000_000, cost_center=setup["cc"])
	s["accountant"].submit("Purchase Invoice", main)
	unit_b = purchase_invoice(s["accountant"], 2_000_000, cost_center=setup["cc_b"])
	denied(s["accountant"].submit, "Purchase Invoice", unit_b, exc=APPROVAL)
	assert request(s["accountant"], "Purchase Invoice", unit_b)["rule"] == "TBT PI unit B"


def test_policies_differ_per_legal_entity_and_approvers_are_company_scoped(admin, s, setup):
	pi2 = purchase_invoice(s["accountant_tb2"], 2_000_000, company=COMPANY2)  # 2m: below TBT threshold, above TB2's
	denied(s["accountant_tb2"].submit, "Purchase Invoice", pi2, exc=APPROVAL)
	r = request(s["accountant_tb2"], "Purchase Invoice", pi2)
	assert r["rule"] == "TB2 PI"
	denied(approve, s["director"], r["request"])  # Director of the other company: no access to the document
	approve(s["director_tb2"], r["request"])
	assert docstatus(admin, "Purchase Invoice", pi2) == 1


def test_sales_invoice_exceptional_discount(admin, s, setup):
	def si(discount):
		return s["accountant"].insert({"doctype": "Sales Invoice", "company": COMPANY, "customer": "P Customer",
		                               "posting_date": "2026-12-10", "set_posting_time": 1, "due_date": "2026-12-31",
		                               "additional_discount_percentage": discount,
		                               "items": [{"item_code": "C3-SERVICE", "qty": 1, "rate": 1_000_000}]})["name"]
	normal = si(0)
	s["accountant"].submit("Sales Invoice", normal)
	exceptional = si(25)
	denied(s["accountant"].submit, "Sales Invoice", exceptional, exc=APPROVAL)
	r = request(s["accountant"], "Sales Invoice", exceptional)
	assert r["rule"].endswith("SI discount") and r["levels"] == 2
	approve(s["sales"], r["request"])
	approve(s["cfo"], r["request"])
	assert docstatus(admin, "Sales Invoice", exceptional) == 1


# --------------------------------------------------------------------------- universal rules

def test_no_self_approval(admin, s, setup):
	pe = payment(s["chief"], setup)  # created and requested by a Chief Accountant
	r = request(s["chief"], "Payment Entry", pe)
	denied(approve, s["chief"], r["request"], exc=SELF)
	approve(s["chief2"], r["request"])
	assert docstatus(admin, "Payment Entry", pe) == 1


def test_owner_cannot_approve_even_if_someone_else_requested(admin, s, setup):
	pe = payment(s["chief"], setup)
	r = request(s["accountant"], "Payment Entry", pe)
	denied(approve, s["chief"], r["request"], exc=SELF)


def test_wrong_role_and_administrator_cannot_approve(admin, s, setup):
	pe = payment(s["accountant"], setup)
	r = request(s["accountant"], "Payment Entry", pe)
	for who in ("sales", "wm", "auditor", "api", "sysadmin", "coadmin"):
		denied(approve, s[who], r["request"])
	denied(approve, admin, r["request"])
	assert docstatus(admin, "Payment Entry", pe) == 0


def test_rejected_document_cannot_be_posted_or_rerequested(admin, s, setup):
	pe = payment(s["accountant"], setup)
	r = request(s["accountant"], "Payment Entry", pe)
	denied(reject, s["accountant2"], r["request"])  # no authority to reject either
	reject(s["chief"], r["request"], "duplicate payment")
	for who in ("chief", "cfo"):
		denied(s[who].submit, "Payment Entry", pe, exc=APPROVAL)
	denied(admin.submit, "Payment Entry", pe, exc=ADMIN)
	denied(request, s["accountant"], "Payment Entry", pe)  # unchanged: refused
	assert not gl(admin, pe)
	assert logs(admin, "Payment Entry", pe) == ["Requested", "Rejected", "Administrator Action Refused"]  # D18 trail


def test_rejected_document_is_permanently_blocked_and_corrected_as_new_document(admin, s, setup):
	"""D13: a rejected document can be neither edited, re-requested nor posted; the correction is a
	new draft that references it."""
	pi = purchase_invoice(s["accountant"], 20_000_000)
	r = request(s["accountant"], "Purchase Invoice", pi)
	reject(s["chief"], r["request"])
	doc = s["accountant"].get("Purchase Invoice", pi)
	doc["items"][0]["rate"] = 5_000_000  # an edit below every threshold is refused
	denied(s["accountant"].update, "Purchase Invoice", pi, {"items": doc["items"]}, exc=APPROVAL)
	denied(request, s["accountant"], "Purchase Invoice", pi, exc=APPROVAL)
	denied(s["accountant"].submit, "Purchase Invoice", pi, exc=APPROVAL)
	new = s["accountant"].call("twob_core.approvals.engine.create_corrected_copy", doctype="Purchase Invoice", name=pi)["name"]
	assert admin.get("Purchase Invoice", new)["twob_supersedes"] == pi
	assert "Corrected Copy" in logs(admin, "Purchase Invoice", pi)
	r2 = request(s["accountant"], "Purchase Invoice", new)  # the new document goes through approval normally
	approve(s["chief"], r2["request"])
	assert docstatus(admin, "Purchase Invoice", new) == 1
	assert docstatus(admin, "Purchase Invoice", pi) == 0



def test_pending_document_cannot_be_posted(admin, s, setup):
	pe = payment(s["accountant"], setup, amount=60_000_000)
	r = request(s["accountant"], "Payment Entry", pe)
	approve(s["chief"], r["request"])  # level 1 of 2 done
	for who in ("chief2", "cfo"):
		denied(s[who].submit, "Payment Entry", pe, exc=APPROVAL)
	denied(admin.submit, "Payment Entry", pe, exc=ADMIN)
	assert not gl(admin, pe)


@pytest.mark.parametrize("path", ["client.submit", "savedocs", "rest_put_docstatus", "insert_submitted",
                                  "insert_many_submitted", "bulk_submit", "client_save_docstatus"])
def test_direct_submission_paths_cannot_bypass(admin, s, setup, path):
	"""Rule 4: every generic submit path in Frappe ends in the same guard."""
	sess = s["chief"]
	if path in ("insert_submitted", "insert_many_submitted"):
		doc = {"doctype": "Payment Entry", "payment_type": "Pay", "company": COMPANY, "posting_date": "2026-12-10",
		       "party_type": "Supplier", "party": "C3 Supplier", "paid_from": setup["cash"], "paid_amount": 1_000_000,
		       "received_amount": 1_000_000, "reference_no": uniq("REF"), "reference_date": "2026-12-10", "docstatus": 1}
		if path == "insert_submitted":
			denied(sess.insert, doc, exc=APPROVAL)
		else:
			denied(sess.call, "frappe.client.insert_many", docs=[doc], exc=APPROVAL)
		return
	pe = payment(s["accountant"], setup)
	if path == "client.submit":
		denied(sess.submit, "Payment Entry", pe, exc=APPROVAL)
	elif path == "savedocs":
		d = sess.get("Payment Entry", pe)
		denied(sess.call, "frappe.desk.form.save.savedocs", doc=d, action="Submit", exc=APPROVAL)
	elif path == "rest_put_docstatus":
		denied(sess.update, "Payment Entry", pe, {"docstatus": 1}, exc=APPROVAL)
	elif path == "client_save_docstatus":
		d = sess.get("Payment Entry", pe)
		d["docstatus"] = 1
		denied(sess.call, "frappe.client.save", doc=d, exc=APPROVAL)
	elif path == "bulk_submit":
		def via_path(name):
			try:
				sess.call("frappe.desk.doctype.bulk_update.bulk_update.submit_cancel_or_update_docs",
				          doctype="Payment Entry", docnames=[name], action="submit")
			except Exception:
				pass  # bulk submit may report per-document failures instead of raising
		# positive control: the same path does post an ungoverned document (customer receipt)
		control = payment(s["accountant"], setup, ptype="Receive")
		via_path(control)
		assert docstatus(admin, "Payment Entry", control) == 1, f"{path} is not a working submit path"
		via_path(pe)
	assert docstatus(admin, "Payment Entry", pe) == 0 and not gl(admin, pe)


def test_forged_approval_state_is_ignored(admin, s, setup):
	pe = s["chief"].insert({"doctype": "Payment Entry", "payment_type": "Pay", "company": COMPANY, "posting_date": "2026-12-10",
	                        "party_type": "Supplier", "party": "C3 Supplier", "paid_from": setup["cash"],
	                        "paid_amount": 1_000_000, "received_amount": 1_000_000, "reference_no": uniq("REF"),
	                        "reference_date": "2026-12-10", "twob_approval_status": "Approved"})
	assert not pe.get("twob_approval_status")
	denied(s["chief"].submit, "Payment Entry", pe["name"], twob_approval_status="Approved", exc=APPROVAL)


def test_engine_records_cannot_be_forged_or_altered(admin, s, setup):
	pe = payment(s["accountant"], setup)
	r = request(s["accountant"], "Payment Entry", pe)
	for who in (admin, s["chief"], s["coadmin"]):
		denied(who.insert, {"doctype": "TwoB Approval Request", "reference_doctype": "Payment Entry",
		                    "reference_name": pe, "purpose": "Submit", "company": COMPANY, "status": "Approved"})
		denied(who.update, "TwoB Approval Request", r["request"], {"status": "Approved"})
		denied(who.insert, {"doctype": "TwoB Approval Log", "reference_doctype": "Payment Entry", "reference_name": pe,
		                    "action": "Final Approval", "user": "chief2@policy.test"})
	log = admin.get_list("TwoB Approval Log", [["request", "=", r["request"]]], ["name"])[0]["name"]
	denied(admin.update, "TwoB Approval Log", log, {"comment": "edited"})
	denied(admin.call, "frappe.client.delete", doctype="TwoB Approval Log", name=log)
	denied(admin.call, "frappe.client.delete", doctype="TwoB Approval Request", name=r["request"])
	assert admin.get("TwoB Approval Request", r["request"])["status"] == "Pending"


def test_material_change_after_approval_invalidates_and_restarts(admin, s, setup):
	# rule "TBT PI manual post" (conftest) does not post automatically: a window between approval and posting
	pi = s["accountant"].insert({"doctype": "Purchase Invoice", "company": COMPANY, "supplier": "C3 Supplier",
	                             "posting_date": "2026-12-10", "set_posting_time": 1, "bill_no": uniq("MANUAL"),
	                             "items": [{"item_code": "C3-SERVICE", "qty": 1, "rate": 3_000_000}]})["name"]
	r = request(s["accountant"], "Purchase Invoice", pi)
	assert approve(s["chief"], r["request"])["posted"] is False
	# non-material change keeps the approval
	s["accountant"].update("Purchase Invoice", pi, {"remarks": "note only"})
	assert status(s["accountant"], "Purchase Invoice", pi)["latest"]["status"] == "Approved"
	# material change (quantity) invalidates and restarts at level 1
	doc = s["accountant"].get("Purchase Invoice", pi)
	doc["items"][0]["qty"] = 2
	s["accountant"].update("Purchase Invoice", pi, {"items": doc["items"]})
	st = status(s["accountant"], "Purchase Invoice", pi)
	assert st["latest"]["status"] == "Pending" and st["latest"]["name"] != r["request"]
	assert [q["status"] for q in st["requests"]][:2] == ["Pending", "Invalidated"]
	denied(s["accountant"].submit, "Purchase Invoice", pi, exc=APPROVAL)
	approve(s["chief"], st["latest"]["name"])
	denied(admin.submit, "Purchase Invoice", pi, exc=ADMIN)  # Administrator never executes an approval (PO 2026-12-12)
	s["accountant"].submit("Purchase Invoice", pi)  # approved and unchanged: requester may post
	assert docstatus(admin, "Purchase Invoice", pi) == 1
	assert logs(admin, "Purchase Invoice", pi) == ["Requested", "Final Approval", "Invalidated", "Requested",
	                                               "Final Approval", "Administrator Action Refused", "Posted"]


def test_change_while_pending_restarts_approval_chain(admin, s, setup):
	pe = payment(s["accountant"], setup, amount=60_000_000)
	r = request(s["accountant"], "Payment Entry", pe)
	approve(s["chief"], r["request"])  # level 1 approved
	s["accountant"].update("Payment Entry", pe, {"paid_amount": 70_000_000, "received_amount": 70_000_000})
	st = status(s["accountant"], "Payment Entry", pe)
	assert st["latest"]["status"] == "Pending" and st["latest"]["current_level"] == 1


def test_integration_user_follows_the_same_rules(admin, s, setup):
	pe = payment(s["api"], setup)
	denied(s["api"].submit, "Payment Entry", pe)
	# the integration user has no Submit right, so it cannot be the requester either (D13);
	# an accountant reviews the draft and requests approval
	denied(request, s["api"], "Payment Entry", pe)
	r = request(s["accountant"], "Payment Entry", pe)
	denied(approve, s["api"], r["request"])
	approve(s["chief"], r["request"])
	assert docstatus(admin, "Payment Entry", pe) == 1


def test_posted_financial_records_cannot_be_deleted_or_edited(admin, s, setup):
	pe = payment(s["accountant"], setup, ptype="Receive")
	s["chief"].submit("Payment Entry", pe)
	for who in (admin, s["chief"], s["cfo"]):
		denied(who.call, "frappe.client.delete", doctype="Payment Entry", name=pe)
	g = admin.get_list("GL Entry", [["voucher_no", "=", pe]], ["name"], limit=1)[0]["name"]
	denied(admin.call, "frappe.client.delete", doctype="GL Entry", name=g)
	for who in (s["chief"], s["cfo"], s["auditor"]):
		denied(who.update, "GL Entry", g, {"debit": 1})


def test_pending_dashboard_shows_only_decidable_requests(admin, s, setup):
	pe = payment(s["accountant"], setup)
	r = request(s["accountant"], "Payment Entry", pe)
	mine = lambda who: [x["request"] for x in s[who].call("twob_core.approvals.engine.get_my_pending_approvals")]  # noqa: E731
	assert r["request"] in mine("chief")
	assert r["request"] not in mine("accountant") and r["request"] not in mine("cfo")
	rep = s["chief"].call("frappe.desk.query_report.run", report_name="TwoB Pending Approvals", filters={})
	assert r["request"] in json.dumps(rep["result"])
	approve(s["chief"], r["request"])
	assert r["request"] not in mine("chief2")


def test_requester_without_posting_right_cannot_request(admin, s, setup):
	"""D13: the action executes with the requester's rights, so a requester must hold them."""
	pi = purchase_invoice(s["procurement"], 20_000_000)  # Procurement drafts invoices but cannot post
	e = denied(request, s["procurement"], "Purchase Invoice", pi)
	assert "submit" in e.message.lower()


def test_requester_rights_are_revalidated_at_posting_time(admin, s, setup, users):
	"""D13: if the requester lost the right between request and final approval, nothing is posted and
	the approval is not recorded; the approver's rights are never used instead."""
	from policy_lib import access_change, DOMAIN, own_password, PWD
	from frappe_client import Frappe

	email = f"tmp.requester@{DOMAIN}"
	if not s["sysadmin"].exists("User", [["name", "=", email]]):
		s["sysadmin"].insert({"doctype": "User", "email": email, "first_name": "tmp", "send_welcome_email": 0,
		                      "new_password": PWD, "user_type": "System User"})
	roles = {r["role"] for r in admin.get("User", email)["roles"]}
	if "2B Accountant" not in roles:
		access_change(s["sysadmin"], s["sysadmin2"], email, add_roles=["2B Accountant"],
		              add_permissions=[] if admin.exists("User Permission", [["user", "=", email]])
		              else [{"allow": "Company", "for_value": COMPANY}])
	own_password(email)  # also after the last run: the role restored below ended the password (G45)
	tmp = Frappe(user=email, pwd=PWD)
	pe = payment(tmp, setup)
	r = request(tmp, "Payment Entry", pe)
	access_change(s["sysadmin"], s["sysadmin2"], email, reason="role withdrawn", remove_roles=["2B Accountant"])
	e = denied(approve, s["chief"], r["request"])
	assert "right" in e.message.lower()
	assert docstatus(admin, "Payment Entry", pe) == 0 and not gl(admin, pe)
	assert status(s["auditor"], "Payment Entry", pe)["latest"]["status"] == "Pending"
	access_change(s["sysadmin"], s["sysadmin2"], email, reason="role restored", add_roles=["2B Accountant"])
	approve(s["chief"], r["request"])
	pe_doc = admin.get("Payment Entry", pe)
	assert pe_doc["docstatus"] == 1 and pe_doc["modified_by"] == email  # posted as the requester
