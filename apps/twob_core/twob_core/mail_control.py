"""G50: where the mail of this site leaves is decided by two persons.

A reset link goes to the right address, but it travels through the outgoing account. Whoever can change
that account alone can read every link. So an outgoing account (Email Account with outgoing mail, and
the Email Domain it uses) changes only like this: one System Administrator requests all values, another
one sees and approves them. Administrator does neither. The first account of a new site is entered from
the server console, while there are not yet two System Administrators (bootstrap_mail).

Mail with a personal sign-in link is not kept in the queue: it is sent at once or its text is erased.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, cstr, now_datetime

from twob_core import credentials
from twob_core.audit import context, log_when_settled
from twob_core.company_scope import user_companies
from twob_core.policy_guard import installing

CHANGE = "TwoB Mail Change"
ACTION_REFUSED = "Mail Change Refused"
CHECKS = ("login_id_is_different", "enable_outgoing", "default_outgoing", "use_tls", "use_ssl_for_outgoing", "no_smtp_authentication",
          "always_use_account_email_id_as_sender", "always_use_account_name_as_sender_name", "validate_ssl_certificate")
TEXTS = ("email_id", "login_id", "smtp_server", "smtp_port")
# not part of a request; emptied, because an old value would change where or how the mail goes
CLEARED = {"service": None, "domain": None, "always_bcc": None, "auth_method": "Basic", "connected_app": None, "connected_user": None,
           "backend_app_flow": 0, "awaiting_password": 0, "append_emails_to_sent_folder": 0, "add_reply_to_header": 0, "api_key": None,
           "frappe_mail_site": "",  # not None: Frappe would fill in its default
           "add_signature": 0, "signature": None, "footer": None}


# --------------------------------------------------------------------------- guards

def _is_outgoing(row) -> bool:
	return bool(row and (cint(row.get("enable_outgoing")) or cint(row.get("default_outgoing"))))


def guard_email_account(doc, method=None, *args, **kwargs):
	if installing() or frappe.flags.twob_mail_apply:
		return
	stored = None if doc.is_new() else frappe.db.get_value("Email Account", doc.name, ["enable_outgoing", "default_outgoing"], as_dict=True)
	if _is_outgoing(stored) or (method != "on_trash" and _is_outgoing(doc)):
		_refuse_direct(f"Email Account {doc.name or doc.get('email_account_name')}: server {doc.smtp_server}:{doc.smtp_port}")


def guard_email_domain(doc, method=None, *args, **kwargs):
	"""Saving a domain rewrites the accounts that use it."""
	if not installing() and frappe.db.exists("Email Account", {"domain": doc.name, "enable_outgoing": 1}):
		_refuse_direct(f"Email Domain {doc.name}, used by an outgoing Email Account")


def _refuse_direct(what):
	from twob_core.policy_guard import refuse

	refuse(what, _("The outgoing mail account is changed by two System Administrators (TwoB Mail Change): one requests, another one approves."))


class SecretMail:
	"""Mixed into Frappe's Email Queue. A mail with a personal sign-in link is readable for whoever may open
	the queue. If it cannot be sent now, its text is erased and the owner asks for a new link."""

	def before_insert(self):
		if hasattr(super(), "before_insert"):
			super().before_insert()
		if "login_via_key" in cstr(self.message):  # Frappe erases reset mails after sending, login links not
			self.redact_message_after_send = 1

	def send(self, *args, **kwargs):
		super().send(*args, **kwargs)
		# from the database: another worker may be sending it right now
		if cint(self.redact_message_after_send) and frappe.db.get_value("Email Queue", self.name, "status") in ("Not Sent", "Partially Sent"):
			self._erase()

	def update_status(self, status, commit=False, **kwargs):
		super().update_status(status, commit=commit, **kwargs)
		if cint(self.redact_message_after_send) and status in ("Not Sent", "Partially Sent", "Error"):
			self._erase()

	def _erase(self):
		self.redact_message()
		self.update_db(status="Error", commit=True)
		frappe.log_error(title="2B: a mail with a personal link could not be sent", message=f"Email Queue {self.name}: text erased, not repeated")


# --------------------------------------------------------------------------- two persons

def _refuse(what, reason):
	log_when_settled(ACTION_REFUSED, ("User", frappe.session.user), comment=f"{what}: {reason} ({context()})")
	frappe.throw(reason, frappe.PermissionError, title=_("Separation of duties"))


def _assert_administrator(what):
	me = frappe.session.user
	if me in ("Administrator", "Guest") or credentials.SYSTEM_ADMIN not in frappe.get_roles(me):
		_refuse(what, _("Only a named 2B System Administrator handles the outgoing mail."))
	if user_companies(me) is not None:
		_refuse(what, _("The outgoing mail serves all companies; an administrator limited to some companies cannot change it."))


def _clean(values) -> dict:
	values = frappe.parse_json(values) or {}
	unknown = sorted(set(values) - set(CHECKS) - set(TEXTS) - {"password"})
	if unknown:
		frappe.throw(_("These values cannot be requested: {0}").format(", ".join(unknown)))
	return values


def _full_values(account, values) -> dict:
	"""Everything the account will hold, so that the approver sees the whole result."""
	stored = frappe.db.get_value("Email Account", account, [*TEXTS, *CHECKS], as_dict=True) or {"validate_ssl_certificate": 1}
	out = {f: cstr(values.get(f, stored.get(f))).strip() for f in TEXTS}
	out.update({f: cint(values.get(f, stored.get(f))) for f in CHECKS})
	if not out["email_id"]:
		frappe.throw(_("The e-mail address of the account is mandatory."))
	if out["enable_outgoing"] and not out["smtp_server"]:
		frappe.throw(_("The outgoing server is mandatory."))
	return out


def _save(doc):
	frappe.flags.twob_mail_apply = True
	try:
		doc.flags.ignore_permissions = True
		return doc.save()
	finally:
		frappe.flags.twob_mail_apply = False


def _apply(account, values, password):
	doc = frappe.get_doc("Email Account", account) if frappe.db.exists("Email Account", account) else frappe.new_doc("Email Account")
	doc.update({"email_account_name": account, **CLEARED, **values})
	doc.set("reply_to_addresses", [])
	if password:
		doc.password = password
	_save(doc)


def _event(action, account, comment):
	from twob_core.approvals.engine import log_event

	log_event(action, ("User", frappe.session.user), comment=f"Email Account {account}: {comment}; company: all companies"[:1000])


@frappe.whitelist(methods=["POST"])
def request_mail_change(account: str, reason: str, values: str | dict):
	_assert_administrator("request")
	account, reason = cstr(account).strip(), cstr(reason).strip()
	if not account or not reason:
		frappe.throw(_("The account and a reason are mandatory."))
	values = _clean(values)
	password = values.pop("password", None)
	full = _full_values(account, values)
	doc = frappe.get_doc({"doctype": CHANGE, "email_account": account, "status": "Pending", "reason": reason,
	                      "requested_by": frappe.session.user, "requested_on": now_datetime(), "account_values": json.dumps(full, indent=1),
	                      "new_password": 1 if password else 0, "smtp_password": password})
	_save(doc)
	_event("Mail Change Requested", account, f"{doc.name}: {reason}; {_short(full)}")
	return {"name": doc.name}


def _short(full) -> str:
	return f"server {full['smtp_server']}:{full['smtp_port']}, sender {full['email_id']}, outgoing {full['enable_outgoing']}, default {full['default_outgoing']}"


def _decide(name, approve, comment):
	what = f"{'approval' if approve else 'rejection'} of {name}"
	_assert_administrator(what)
	# locked: of two simultaneous decisions the second one finds the change decided
	doc = frappe.get_doc(CHANGE, name, for_update=True)
	me = frappe.session.user
	if doc.status != "Pending":
		frappe.throw(_("{0} is {1}, not Pending.").format(name, doc.status))
	if me == doc.requested_by:
		_refuse(what, _("The requester cannot decide the own request."))
	if approve and credentials.SYSTEM_ADMIN not in credentials.business_roles(doc.requested_by):
		_refuse(what, _("The requester is no longer a System Administrator."))
	full = json.loads(doc.account_values)
	password = doc.get_password("smtp_password", raise_exception=False) if doc.new_password else None
	doc.status, doc.decided_by, doc.decided_on, doc.decision_comment = "Applied" if approve else "Rejected", me, now_datetime(), comment
	doc.smtp_password = ""
	_save(doc)
	frappe.db.delete("__Auth", {"doctype": CHANGE, "name": name})
	if approve:
		_apply(doc.email_account, full, password)
	_event("Mail Change Applied" if approve else "Mail Change Rejected", doc.email_account,
	       f"{name}, requested by {doc.requested_by}: {comment or ''}; {_short(full)}")
	return {"name": name, "status": doc.status}


@frappe.whitelist(methods=["POST"])
def approve_mail_change(name: str, comment: str | None = None):
	return _decide(name, True, comment)


@frappe.whitelist(methods=["POST"])
def reject_mail_change(name: str, comment: str):
	if not cstr(comment).strip():
		frappe.throw(_("A reason is required to reject."))
	return _decide(name, False, comment)


def bootstrap_mail(account: str, values: dict):
	"""Console only (bench execute): the first outgoing account of a new site, so that the first
	administrators can receive their links. Refused as soon as two System Administrators exist."""
	if frappe.session.user != "Administrator" or getattr(frappe.local, "request", None) or getattr(frappe.local, "job", None):
		frappe.throw(_("Bootstrap runs from the server console only."), frappe.PermissionError)
	if credentials.other_system_administrators("") >= 2:
		_event(ACTION_REFUSED, account, "bootstrap refused: two System Administrators exist")
		frappe.db.commit()
		frappe.throw(_("Two System Administrators exist. One of them requests the change, the other one approves it."), frappe.PermissionError)
	values = _clean(values)
	password = values.pop("password", None)
	full = _full_values(account, values)
	_apply(account, full, password)
	# recorded like a decided change: the drift report compares the account with these values from now on
	now, me = now_datetime(), frappe.session.user
	_save(frappe.get_doc({"doctype": CHANGE, "email_account": account, "status": "Applied", "reason": "first account of a new site",
	                      "requested_by": me, "requested_on": now, "decided_by": me, "decided_on": now,
	                      "decision_comment": "server console, before two System Administrators existed (bootstrap)",
	                      "account_values": json.dumps(full, indent=1), "new_password": 1 if password else 0}))
	_event("Bootstrap", account, f"outgoing mail from the server console; {_short(full)}")
	frappe.db.commit()
