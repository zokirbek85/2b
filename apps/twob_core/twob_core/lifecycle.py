"""N1 (D38): the life of an account. Whether an account is enabled changes only here.

- Disabling is immediate: one administrator, a mandatory reason, an entry "Account Disabled" in the hash-chained audit
  trail. Sessions, API keys and OAuth tokens end at once; live messages stop because the websocket service checks the
  account at each message (G54).
- Enabling is always two persons: one administrator requests (twob_core.lifecycle.request_account_enable), a different
  one approves or rejects with the usual decision of access changes (twob_core.access.approve_access_change). Both must be
  allowed to handle the account and its companies (G42). A request is valid for 72 hours. No business role comes back:
  roles are given again by their own access change.
- At least two enabled 2B System Administrators remain, so that two persons can always decide. The check holds a lock on
  every System Administrator account, so parallel requests are decided one after another. Inside an emergency window of
  the server console (D18) one may remain, never none.
- Every other way to change `enabled` is refused, whoever asks and from wherever: REST, Desk, bulk update, data import,
  background jobs, the employee status of ERPNext, migrate and patches, Administrator, `bench disable-user`. The check
  runs in User.before_validate, which Frappe runs even when validation is skipped. Only a new site (install) is exempt.
"""

import frappe
from frappe import _
from frappe.utils import cint, get_datetime, now_datetime, strip_html, time_diff_in_hours

from twob_core import credentials
from twob_core.audit import context, log_when_settled

MIN_SYSTEM_ADMINISTRATORS = 2
MIN_IN_EMERGENCY = 1
REQUEST_HOURS = 72
DISABLED, ENABLED = "Account Disabled", "Account Enabled"
REFUSED = "Access Change Refused"
ACCESS = "TwoB Access Change"


def _installing() -> bool:
	return bool(frappe.flags.in_install)


def _refuse(user, what, message):
	log_when_settled(REFUSED, ("User", user), comment=f"{what} refused ({context()}): {strip_html(str(message))}"[:500])
	frappe.throw(message, frappe.PermissionError, title=_("Account lifecycle"))


# --------------------------------------------------------------------------- the guard on the User document

def guard_enabled(doc, method=None):
	"""User.before_validate"""
	if doc.is_new() or doc.name in ("Administrator", "Guest") or _installing():
		return
	stored = frappe.db.get_value("User", doc.name, "enabled")
	if stored is None or cint(stored) == cint(doc.enabled):
		return
	if cint(doc.enabled):
		if frappe.flags.twob_account_enable == doc.name:
			return
		if bad := _outside_policy(doc.name, doc):  # G47 names the reason first
			_refuse(doc.name, "enable directly", _("User {0} holds roles outside the 2B policy and is not enabled again: {1}").format(
				doc.name, ", ".join(bad[:10])))
		_refuse(doc.name, "enable directly", _("An account is enabled again only through a request that a second administrator "
		                                       "approves (Request account enable)."))
	if frappe.flags.twob_account_disable == doc.name:
		return
	_refuse(doc.name, "disable directly", _("An account is disabled with a reason through Disable account, so that it is recorded."))


# --------------------------------------------------------------------------- disable

def _emergency():
	from twob_core import emergency

	if frappe.session.user != "Administrator" or getattr(frappe.local, "request", None) or getattr(frappe.local, "job", None):
		return None
	return emergency.current()


def _system_administrators_locked() -> dict:
	"""Every holder of the role, locked in one order: of two parallel requests the second waits and then sees the first."""
	holders = sorted(set(frappe.get_all("Has Role", {"role": credentials.SYSTEM_ADMIN, "parenttype": "User"}, pluck="parent")))
	if not holders:
		return {}
	rows = frappe.db.sql("select name, enabled from `tabUser` where name in %(h)s order by name for update", {"h": holders})
	return {name: cint(on) for name, on in rows}


def end_access(user: str):
	"""Sessions, API key and OAuth tokens end; the password stays with its owner. In the caller's transaction."""
	frappe.db.delete("__Auth", {"doctype": "User", "name": user, "fieldname": "api_secret"})
	frappe.db.set_value("User", user, {"api_key": None, "api_secret": None}, update_modified=False)
	frappe.db.set_value("OAuth Bearer Token", {"user": user, "status": "Active"}, "status", "Revoked")
	frappe.db.delete("OAuth Authorization Code", {"user": user})
	sids = [r[0] for r in frappe.db.sql("select sid from `tabSessions` where user=%s", user)]
	frappe.db.delete("Sessions", {"user": user})

	def forget():
		for sid in sids:
			frappe.cache.hdel("session", sid)
		frappe.clear_cache(user=user)

	forget()
	frappe.db.after_commit.add(forget)


@frappe.whitelist(methods=["POST"])
def disable_account(user: str, reason: str):
	from twob_core.access import _refusals_logged

	with _refusals_logged("disable account", user):
		return _disable(user, reason)


def _disable(user, reason):
	from twob_core.access import _assert_access_admin, _assert_company_scope, _stored_name
	from twob_core.approvals.engine import log_event

	me, window = frappe.session.user, _emergency()
	if not window:
		_assert_access_admin(me)  # Administrator only inside an emergency window
	reason = (reason or "").strip() if isinstance(reason, str) else ""
	if not reason:
		frappe.throw(_("A reason is mandatory."))
	user = _stored_name("User", user) or user
	if user in ("Administrator", "Guest") or not frappe.db.exists("User", user):
		frappe.throw(_("Unknown user {0}").format(user))
	if not window:
		_assert_access_admin(me, credentials.business_roles(user))
		_assert_company_scope(me, user, [], [])
	admins = _system_administrators_locked()
	pair = dict(frappe.db.sql("select name, enabled from `tabUser` where name in %(p)s order by name for update", {"p": sorted({user, me})}))
	if not cint(pair.get(user)):
		frappe.throw(_("{0} is disabled already.").format(user))
	if not window and not cint(pair.get(me)):
		frappe.throw(_("Your account was disabled in the meantime."), frappe.PermissionError)
	if admins.get(user):
		remaining = sum(on for name, on in admins.items() if name != user)
		if window and remaining < MIN_IN_EMERGENCY:
			frappe.throw(_("The last enabled 2B System Administrator is never disabled."), frappe.PermissionError)
		if not window and remaining < MIN_SYSTEM_ADMINISTRATORS:
			frappe.throw(_("At least two enabled 2B System Administrators must remain, so that two persons can decide; disabling {0} "
			               "would leave {1}.").format(user, remaining), frappe.PermissionError)
	# Frappe's own logout in User.validate commits (sessions.delete_session), which would release the locks above before
	# the account is written: parallel requests then saw the old state (found by test_parallel_disabling_never_goes_below_two).
	# The sessions end here instead, in this transaction; Frappe finds none left and is kept from logging out.
	end_access(user)
	login_manager = getattr(frappe.local, "login_manager", None)
	frappe.local.login_manager = None
	frappe.flags.twob_account_disable = user
	try:
		doc = frappe.get_doc("User", user)
		doc.enabled = 0
		doc.flags.ignore_permissions = True
		doc.save()
	finally:
		frappe.flags.twob_account_disable = None
		frappe.local.login_manager = login_manager
	where = f"emergency window {window['id']}" if window else context()
	if window:
		window["actions"] = window.get("actions", 0) + 1
	log_event(DISABLED, ("User", user), comment=f"disabled by {me} ({where}): {reason}"[:1000])
	return {"user": user, "enabled": 0}


# --------------------------------------------------------------------------- enable: request and decision

def _expire_old(user):
	for name, requested in frappe.db.sql(f"select name, requested_on from `tab{ACCESS}` where user=%s and enable_account=1 "
	                                     "and status='Pending' for update", user):
		if time_diff_in_hours(now_datetime(), get_datetime(requested)) > REQUEST_HOURS:
			frappe.db.set_value(ACCESS, name, "status", "Expired", update_modified=False)


@frappe.whitelist(methods=["POST"])
def request_account_enable(user: str, reason: str):
	from twob_core.access import _refusals_logged

	with _refusals_logged("account enable request", user):
		return _request_enable(user, reason)


def _outside_policy(user, doc=None) -> list:
	from twob_core.access import ROLE_PREFIX, technical_roles

	held = {r.role for r in doc.roles} if doc else set(frappe.get_all("Has Role", {"parent": user, "parenttype": "User"}, pluck="role"))
	return sorted(r for r in held - {"All", "Guest", "Desk User"} - technical_roles() if not r.startswith(ROLE_PREFIX))


def _request_enable(user, reason):
	from twob_core.access import _assert_access_admin, _assert_company_scope, _stored_name
	from twob_core.approvals.engine import log_event

	me = frappe.session.user
	_assert_access_admin(me)
	reason = (reason or "").strip() if isinstance(reason, str) else ""
	if not reason:
		frappe.throw(_("A reason is mandatory."))
	user = _stored_name("User", user) or user
	if user == me:
		frappe.throw(_("Nobody enables the own account."), frappe.PermissionError)
	if user in ("Administrator", "Guest") or not frappe.db.exists("User", user):
		frappe.throw(_("Unknown user {0}").format(user))
	if cint(frappe.db.get_value("User", user, "enabled", for_update=True)):
		frappe.throw(_("{0} is enabled already.").format(user))
	_assert_access_admin(me, credentials.business_roles(user))
	_assert_company_scope(me, user, [], [])
	if bad := _outside_policy(user):
		frappe.throw(_("User {0} holds roles outside the 2B policy and is not enabled again: {1}").format(user, ", ".join(bad[:10])),
		             frappe.PermissionError, title=_("Least privilege"))
	_expire_old(user)
	if frappe.db.exists(ACCESS, {"user": user, "enable_account": 1, "status": "Pending"}):
		frappe.throw(_("A request to enable {0} is already waiting for a decision.").format(user))
	doc = frappe.get_doc({"doctype": ACCESS, "user": user, "status": "Pending", "reason": reason, "requested_by": me,
	                      "requested_on": now_datetime(), "enable_account": 1, "add_permissions": "[]", "remove_permissions": "[]"})
	doc.flags.twob_engine = True
	doc.insert(ignore_permissions=True)
	log_event("Access Change Requested", ("User", user), comment=f"{doc.name}: enable account: {reason}"[:1000])
	return {"name": doc.name, "valid_until_hours": REQUEST_HOURS}


def decide_enable(doc, approve: bool, comment):
	"""Called by twob_core.access._decide after its checks: the change is locked and Pending, the decider is an access
	administrator and neither the requester nor the person."""
	from twob_core.access import _assert_access_admin, _assert_company_scope
	from twob_core.approvals.engine import log_event

	me = frappe.session.user
	if approve and time_diff_in_hours(now_datetime(), get_datetime(doc.requested_on)) > REQUEST_HOURS:
		doc.status, doc.decided_by, doc.decided_on = "Expired", me, now_datetime()
		doc.decision_comment = f"not decided within {REQUEST_HOURS} hours"
		doc.flags.twob_engine = True
		doc.save(ignore_permissions=True)
		log_event("Access Change Rejected", ("User", doc.user), comment=f"{doc.name}: enable account: expired after {REQUEST_HOURS} hours")
		frappe.db.commit()
		frappe.throw(_("{0} was not decided within {1} hours and has expired. Request again.").format(doc.name, REQUEST_HOURS))
	if approve:
		if cint(frappe.db.get_value("User", doc.user, "enabled", for_update=True)):
			frappe.throw(_("{0} is enabled already.").format(doc.user))
		if bad := _outside_policy(doc.user):
			frappe.throw(_("User {0} holds roles outside the 2B policy and is not enabled again: {1}").format(doc.user, ", ".join(bad[:10])),
			             frappe.PermissionError, title=_("Least privilege"))
	touched = list(credentials.business_roles(doc.user))
	for admin in (me, doc.requested_by) if approve else (me,):
		_assert_access_admin(admin, touched)
		_assert_company_scope(admin, doc.user, [], [])
	doc.status = "Applied" if approve else "Rejected"
	doc.decided_by, doc.decided_on, doc.decision_comment = me, now_datetime(), comment
	doc.flags.twob_engine = True
	doc.save(ignore_permissions=True)
	if not approve:
		log_event("Access Change Rejected", ("User", doc.user), comment=f"{doc.name}: enable account: {comment or ''}")
		return {"name": doc.name, "status": doc.status}
	removed = apply_enable(doc.user)
	log_event("Access Change Approved", ("User", doc.user), comment=f"{doc.name}: enable account: {comment or ''}")
	log_event(ENABLED, ("User", doc.user), comment=f"{doc.name}: requested by {doc.requested_by}, approved by {me}; "
	                                                f"roles not given back: {sorted(removed)}"[:1000])
	return {"name": doc.name, "status": doc.status, "roles_not_given_back": sorted(removed)}


def apply_enable(user: str) -> set:
	"""Enable without the business roles; returns the roles that were removed. Only for an approved request."""
	from twob_core.access import technical_roles

	keep = technical_roles() | {"All", "Guest", "Desk User"}
	frappe.flags.twob_access_apply, frappe.flags.twob_account_enable = True, user
	try:
		doc = frappe.get_doc("User", user)
		removed = {r.role for r in doc.roles if r.role not in keep}
		doc.set("roles", [r for r in doc.roles if r.role in keep])
		doc.enabled = 1
		doc.flags.ignore_permissions = True
		doc.save()
	finally:
		frappe.flags.twob_access_apply, frappe.flags.twob_account_enable = False, None
	return removed
