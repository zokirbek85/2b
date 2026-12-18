"""D18 (PO, 2026-12-12) over the web/REST paths: Administrator never performs business actions.

Console and background-job paths, the full document-type sweep and emergency access are covered by
the in-bench tests (apps/twob_core/twob_core/tests/test_admin_policy.py).
"""
import json

from policy_lib import approve, denied, docstatus, logs, payment, request

ADMIN = "AdminBusinessActionError"


def savedocs(sess, doctype, name, action):
	doc = sess.get(doctype, name)
	return sess.call("frappe.desk.form.save.savedocs", doc=json.dumps(doc), action=action)


def test_administrator_cannot_submit_cancel_or_change_on_any_web_path(admin, s, setup):
	pe = payment(s["accountant"], setup, ptype="Receive")  # no approval rule applies to receipts
	denied(admin.submit, "Payment Entry", pe, exc=ADMIN)                       # REST / frappe.client.submit
	denied(savedocs, admin, "Payment Entry", pe, "Submit", exc=ADMIN)         # Desk form "Submit"
	assert docstatus(admin, "Payment Entry", pe) == 0
	s["chief"].submit("Payment Entry", pe)                                    # positive control: a named user posts it
	assert docstatus(admin, "Payment Entry", pe) == 1
	denied(admin.call, "frappe.client.cancel", doctype="Payment Entry", name=pe, exc=ADMIN)
	denied(savedocs, admin, "Payment Entry", pe, "Cancel", exc=ADMIN)
	denied(savedocs, admin, "Payment Entry", pe, "Update", exc=ADMIN)         # change after submission
	assert docstatus(admin, "Payment Entry", pe) == 1
	# entries from before this document: a number of a payment rolled back by an earlier test is given again,
	# and refusals are kept beyond the rollback (seen in evidence/sprint-1.3/g55-full-run1.log)
	created = admin.get("Payment Entry", pe)["creation"]
	trail = admin.get_list("TwoB Approval Log", [["reference_name", "=", pe], ["action", "=", "Administrator Action Refused"],
	                                             ["creation", ">=", created]],
	                       ["comment", "user"], limit=0)
	assert len(trail) == 5 and all(t["user"] == "Administrator" and "(web)" in t["comment"] for t in trail), trail


def test_administrator_cannot_request_approve_or_execute(admin, s, setup):
	pe = payment(s["accountant"], setup)  # outgoing payment: approval required
	denied(request, admin, "Payment Entry", pe)
	r = request(s["accountant"], "Payment Entry", pe)
	denied(approve, admin, r["request"])
	assert approve(s["chief"], r["request"])["posted"] is True
	assert logs(admin, "Payment Entry", pe)[:3] == ["Requested", "Final Approval", "Posted"]


def test_emergency_access_cannot_be_opened_over_the_web(admin, s):
	for sess in (admin, s["sysadmin"]):
		denied(sess.call, "twob_core.emergency.start", operator="x", reason="x" * 30, ticket="INC-W")
		denied(sess.call, "twob_core.emergency.finish", summary="x")


def test_administrator_web_writes_are_recorded(admin):
	note = admin.insert({"doctype": "Note", "title": "D18 web write"})["name"]
	rows = admin.get_list("TwoB Approval Log", [["reference_name", "=", note], ["action", "=", "Administrator Action"]],
	                      ["comment"], limit=0)
	assert rows and all("(web)" in r["comment"] for r in rows)
