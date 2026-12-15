"""D18: emergency technical access, recorded separately and immutably; never a business bypass.

An emergency technical action (repairing configuration, data fixes that are not business postings,
diagnosing a failure) is done from the server console as Administrator inside an emergency window:

    bench --site <site> console
    >>> from twob_core import emergency
    >>> emergency.start(operator="Full Name", reason="why, at least 20 characters", ticket="INC-123")
    ... technical work ...
    >>> emergency.finish("what was done")

- start / finish only from the server console as Administrator (refused in web requests and jobs);
  operator, reason and ticket are mandatory; one window per console process.
- "Emergency Access Started" / "Emergency Access Finished" and one "Emergency Action" entry per
  document written (insert, update, delete, submit, cancel) inside the window go to the hash-chained
  audit trail (TwoB Approval Log), which cannot be edited or deleted through the application and
  whose integrity is verified daily. A window that was never finished is reported by the daily check.
- The window grants nothing. Every business control stays in force: Administrator still cannot
  submit, post or cancel business documents, approve, activate configuration or change access
  (admin_policy, engine, dual_control, access). Refused attempts are logged as well.

- Account recovery in an emergency: emergency.recover_account(user) when fewer than two other System
  Administrators are left to do it the normal way. It opens nothing for the operator: the link goes
  to the address of the account and is never shown (G45).

Outside a window, every document write by Administrator from the console or the web is recorded as
"Administrator Action" (scheduled jobs and install / migrate are not).
"""

import json

import frappe
from frappe import _
from frappe.utils import now_datetime

NOISE = {
	"TwoB Approval Log", "Version", "Activity Log", "Access Log", "Error Log", "Route History", "Scheduled Job Log",
	"Comment", "Deleted Document", "Prepared Report", "Data Import Log", "Success Action", "Notification Log",
}
MIN_REASON = 20


def _skip() -> bool:
	fl = frappe.flags
	return bool(fl.in_install or fl.in_patch or fl.in_migrate)


def _console_admin():
	if getattr(frappe.local, "request", None) or getattr(frappe.local, "job", None) or frappe.session.user != "Administrator":
		frappe.throw(_("Emergency access is opened only from the server console as Administrator."), frappe.PermissionError)


def current() -> dict | None:
	return frappe.local.flags.get("twob_emergency")


def start(operator: str, reason: str, ticket: str) -> dict:
	from twob_core.approvals.engine import log_event

	_console_admin()
	if current():
		frappe.throw(_("An emergency window is already open in this console: {0}").format(current()["id"]))
	operator, reason, ticket = (operator or "").strip(), (reason or "").strip(), (ticket or "").strip()
	if not operator or not ticket or len(reason) < MIN_REASON:
		frappe.throw(_("Operator, ticket and a reason of at least {0} characters are mandatory.").format(MIN_REASON))
	w = {"id": f"EMG-{now_datetime():%Y%m%d%H%M%S}-{frappe.generate_hash(length=6)}", "operator": operator,
	     "reason": reason, "ticket": ticket, "started": str(now_datetime()), "actions": 0}
	log_event("Emergency Access Started", ("User", "Administrator"), user="Administrator", comment=json.dumps(
		{k: w[k] for k in ("id", "operator", "ticket", "reason")}, ensure_ascii=False))
	frappe.db.commit()
	frappe.local.flags.twob_emergency = w
	print(w["id"])
	return w


def finish(summary: str) -> dict:
	from twob_core.approvals.engine import log_event

	_console_admin()
	w = current()
	if not w:
		frappe.throw(_("No emergency window is open in this console."))
	if not (summary or "").strip():
		frappe.throw(_("A summary of what was done is mandatory."))
	log_event("Emergency Access Finished", ("User", "Administrator"), user="Administrator", comment=json.dumps(
		{"id": w["id"], "operator": w["operator"], "actions": w["actions"], "summary": summary.strip()}, ensure_ascii=False))
	frappe.db.commit()
	frappe.local.flags.twob_emergency = None
	print(w["id"], "closed")
	return w


def recover_account(user: str) -> None:
	from twob_core import credentials
	from twob_core.approvals.engine import log_event

	_console_admin()
	w = current()
	if not w:
		frappe.throw(_("Open an emergency window first."), frappe.PermissionError)

	def refuse(reason):
		log_event(credentials.ACTION_REFUSED, ("User", user), user="Administrator", comment=f"{w['id']}: emergency recovery: {reason}")
		frappe.db.commit()
		frappe.throw(reason, frappe.PermissionError)

	if user in ("Administrator", "Guest") or not frappe.db.get_value("User", user, "enabled"):
		frappe.throw(_("Unknown or disabled user {0}").format(user))
	if credentials.other_system_administrators(user) >= 2:
		refuse(_("Two other System Administrators can request and approve this recovery."))
	credentials.require_mail()
	credentials.revoke(user)
	w["actions"] += 1
	log_event("Emergency Action", ("User", user), user="Administrator", comment=f"{w['id']}: account recovery, link to the account's address")
	frappe.db.commit()
	credentials.send_link(user)
	frappe.db.commit()


def audit_admin_write(doc, method=None):
	"""doc_events '*' on_update / on_trash / on_submit / on_cancel / on_update_after_submit."""
	if frappe.session.user != "Administrator" or _skip() or doc.doctype in NOISE or getattr(frappe.local, "job", None):
		return
	from twob_core.approvals.engine import log_event

	w = current()
	if w:
		w["actions"] += 1
		log_event("Emergency Action", (doc.doctype, doc.name), user="Administrator", comment=f"{w['id']}: {method}")
	else:
		where = "web" if getattr(frappe.local, "request", None) else "console"
		log_event("Administrator Action", (doc.doctype, doc.name), user="Administrator", comment=f"{method} ({where})")


def open_windows() -> list[str]:
	"""Emergency windows started but never finished (for the daily integrity check)."""
	started = frappe.get_all("TwoB Approval Log", filters={"action": "Emergency Access Started"}, pluck="comment")
	finished = frappe.get_all("TwoB Approval Log", filters={"action": "Emergency Access Finished"}, pluck="comment")
	ids = lambda rows: {json.loads(c).get("id") for c in rows if c and c.startswith("{")}  # noqa: E731
	return sorted(ids(started) - ids(finished))
