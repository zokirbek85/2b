"""Dual authorization for access changes, protection of the permission policy, and
Administrator hardening (PO priorities 2 and 3 before any pilot).

- Role assignments on User and every User Permission change go through a TwoB Access Change:
  one authorized person requests, a different authorized person approves, and the engine applies
  it. Direct changes are refused for everyone, Administrator included (except install/migrate and
  the logged console bootstrap of the first administrators).
- G41: only 2B roles and the technical roles of the policy can be granted, to any user.
- G42: an administrator with Company User Permissions handles only users and permissions inside
  those companies; a Company Administrator without any company handles nobody.
- G45: regaining access to an account (account recovery) is an access change like any other: one
  administrator requests, another approves, the owner gets a link by e-mail. See credentials.py.
- Rights of every role change only through reviewed code (G44, policy_guard.py).
- Administrator: cannot approve, activate configuration or decide access changes. Web and API access as
  Administrator is refused (G50) unless the site config says `twob_admin_web_access = "allow"`, which
  is meant for development and test sites only; every such session is written to the audit trail.
"""

import json
from contextlib import contextmanager

import frappe
from frappe import _
from frappe.utils import cint, now_datetime, strip_html

from twob_core import credentials
from twob_core.audit import context, log_when_settled

ACCESS = "TwoB Access Change"
ROLE_PREFIX = "2B "
ACCESS_ADMIN_ROLES = {"2B System Administrator", "2B Company Administrator"}
# Only a System Administrator may request or approve granting these
PRIVILEGED_ROLES = {"2B System Administrator", "2B Company Administrator"}


def _skip():
	fl = frappe.flags
	return bool(fl.in_install or fl.in_patch or fl.in_migrate or fl.in_setup_wizard or fl.twob_access_apply)


def _policy():
	from twob_core.setup.policy import load_policy

	return load_policy()


def technical_roles() -> set[str]:
	return set(_policy().get("technical_roles") or [])


def accounts_outside_policy() -> dict[str, list]:
	"""Enabled accounts with roles that 2B does not grant (System Manager, Accounts User, ...)."""
	allowed = technical_roles() | {"All", "Guest", "Desk User"}
	users = frappe.get_all("User", {"enabled": 1, "name": ["not in", ("Administrator", "Guest")]}, pluck="name", limit=0)
	out = {}
	for r in frappe.get_all("Has Role", {"parenttype": "User", "parent": ["in", users or [""]]}, ["parent", "role"], order_by="parent, role", limit=0):
		if r.role not in allowed and not r.role.startswith(ROLE_PREFIX):
			out.setdefault(r.parent, []).append(r.role)
	return out


# --------------------------------------------------------------------------- guards

def guard_user_roles(doc, method=None):
	"""User.validate: (1) 2B users hold only 2B + technical roles; (2) role changes need an approved
	access change."""
	if doc.name in ("Administrator", "Guest"):
		return
	roles = {r.role for r in doc.get("roles") or []}
	if any(r.startswith(ROLE_PREFIX) for r in roles):
		allowed_extra = technical_roles() | {"All", "Guest"}
		extra = sorted(r for r in roles if not r.startswith(ROLE_PREFIX) and r not in allowed_extra)
		if extra:
			frappe.throw(
				_("User {0} has 2B business roles and may not also hold standard business roles: {1}. "
				  "Allowed technical roles: {2}").format(doc.name, ", ".join(extra), ", ".join(sorted(technical_roles()))),
				frappe.PermissionError, title=_("Least privilege"),
			)
	if _skip():
		return
	before = doc.get_doc_before_save()
	old = {r.role for r in before.get("roles")} if before else set()
	ignore = {"All", "Guest", "Desk User"}
	if before and cint(doc.enabled) and not cint(before.enabled):
		extra = sorted(r for r in roles - ignore - technical_roles() if not r.startswith(ROLE_PREFIX))
		if extra:  # G47: an account that was disabled because of these roles does not come back with them
			frappe.throw(_("User {0} holds roles outside the 2B policy and is not enabled again: {1}").format(doc.name, ", ".join(extra[:10])),
			             frappe.PermissionError, title=_("Least privilege"))
	if (roles ^ old) - ignore:
		frappe.throw(
			_("Role changes require an approved access change (TwoB Access Change), requested and approved by two different administrators."),
			frappe.PermissionError, title=_("Dual authorization required"),
		)


def guard_user_permission(doc, method=None):
	if _skip():
		return
	frappe.throw(
		_("User Permission changes require an approved access change (TwoB Access Change)."),
		frappe.PermissionError, title=_("Dual authorization required"),
	)


def guard_role_row(doc, method=None):
	"""Has Role written on its own (REST, client.insert, delete) instead of through the User document."""
	if _skip() or doc.parenttype != "User":
		return
	frappe.throw(
		_("Role changes require an approved access change (TwoB Access Change), requested and approved by two different administrators."),
		frappe.PermissionError, title=_("Dual authorization required"),
	)


# --------------------------------------------------------------------------- access change API

def _lines(v):
	if isinstance(v, str):
		try:
			v = json.loads(v)
		except ValueError:
			v = [x.strip() for x in v.splitlines()]
	return [x for x in (v or []) if x]


def _assert_access_admin(user, roles_touched=()):
	if user in ("Administrator", "Guest"):
		frappe.throw(_("Administrator cannot request or approve access changes; named administrators are required."),
		             frappe.PermissionError)
	mine = set(frappe.get_roles(user))
	if not ACCESS_ADMIN_ROLES & mine:
		frappe.throw(_("Access changes are handled by 2B System / Company Administrators."), frappe.PermissionError)
	if set(roles_touched) & PRIVILEGED_ROLES and "2B System Administrator" not in mine:
		frappe.throw(_("Only a 2B System Administrator may handle administrator roles."), frappe.PermissionError)


def _stored_name(doctype, name):
	"""The name as stored. MariaDB compares names without regard to case and trailing spaces, Python
	does not: without this "2B system administrator" would pass every check and still be granted."""
	return frappe.db.get_value(doctype, {"name": str(name)}, "name")


def _stored_roles(roles):
	out = []
	for r in roles:
		name = _stored_name("Role", r)
		if not name:
			frappe.throw(_("Unknown role {0}").format(r))
		out.append(name)
	return out


def _stored_permissions(permissions):
	out = []
	for p in permissions:
		if not (isinstance(p, dict) and p.get("allow") and p.get("for_value")):
			frappe.throw(_("User permissions must be given as {allow, for_value}."))
		allow = _stored_name("DocType", p["allow"])
		meta = frappe.get_meta(allow) if allow else None
		value = _stored_name(allow, p["for_value"]) if meta and not (meta.issingle or meta.istable) else None
		if not value:
			frappe.throw(_("Unknown value {0} {1}").format(p["allow"], p["for_value"]))
		out.append({"allow": allow, "for_value": value})
	return out


def _assert_grantable(add_roles):
	"""G41: ERPNext, HR and system roles are not granted to anyone, with or without 2B roles."""
	bad = sorted(r for r in add_roles if not r.startswith(ROLE_PREFIX) and r not in technical_roles())
	if bad:
		frappe.throw(_("Only 2B roles and technical roles can be granted; standard business roles are refused: {0}").format(", ".join(bad)),
		             frappe.PermissionError, title=_("Least privilege"))


def _assert_company_scope(admin, user, add_permissions, remove_permissions):
	"""G42: everything the change touches lies inside the administrator's own companies."""
	from twob_core.company_scope import user_companies

	mine = user_companies(admin)
	if mine is None:
		if "2B System Administrator" in frappe.get_roles(admin):
			return
		mine = set()  # a Company Administrator always needs a company

	def refuse(reason):
		frappe.throw(_("{0} may handle access only inside their own companies: {1}").format(admin, reason),
		             frappe.PermissionError, title=_("Company limit"))

	def with_children(companies):
		return companies | {d for c in companies for d in frappe.db.get_descendants("Company", c)}

	rows = frappe.get_all("User Permission", {"user": user, "allow": "Company"}, ["for_value", "applicable_for"])
	if rows and all(r.applicable_for for r in rows):
		refuse(_("{0} has access to all companies").format(user))  # limited for some doctypes only
	current = {r.for_value for r in rows}
	added = {p["for_value"] for p in add_permissions if p["allow"] == "Company"}
	removed = {p["for_value"] for p in remove_permissions if p["allow"] == "Company"}
	if not current:
		roles = set(frappe.get_all("Has Role", {"parent": user, "parenttype": "User"}, pluck="role"))
		if roles - technical_roles() - {"All", "Guest"}:
			refuse(_("{0} has access to all companies").format(user))
	if not (current - removed) | added:
		refuse(_("{0} would have access to all companies").format(user))
	outside = with_children(current | added | removed) - mine
	if outside:
		# the names of companies the administrator cannot see are not repeated
		refuse(_("the user or the change also concerns another company"))
	for p in add_permissions + remove_permissions:
		if p["allow"] != "Company" and frappe.get_meta(p["allow"]).has_field("company"):
			company = frappe.db.get_value(p["allow"], p["for_value"], "company")
			if company and company not in mine:
				refuse(_("{0} {1} belongs to another company").format(p["allow"], p["for_value"]))


@contextmanager
def _refusals_logged(what, user=None):
	"""Every refused request or decision is recorded, although its transaction is rolled back."""
	try:
		yield
	except frappe.PermissionError as e:
		ref = user if user and frappe.db.exists("User", user) else frappe.session.user
		log_when_settled("Access Change Refused", ("User", ref), comment=f"{what} refused ({context()}): {strip_html(str(e))}"[:500])
		raise


@frappe.whitelist(methods=["POST"])
def request_access_change(user: str, reason: str, add_roles=None, remove_roles=None, add_permissions=None,
                          remove_permissions=None):
	with _refusals_logged("request", user):
		return _request(user, reason, add_roles, remove_roles, add_permissions, remove_permissions)


def _request(user, reason, add_roles, remove_roles, add_permissions, remove_permissions):
	me = frappe.session.user
	add_roles, remove_roles = _lines(add_roles), _lines(remove_roles)
	add_permissions, remove_permissions = _lines(add_permissions), _lines(remove_permissions)
	_assert_access_admin(me)
	if not (reason or "").strip():
		frappe.throw(_("A reason is mandatory."))
	user = _stored_name("User", user) or user
	if user == me:
		frappe.throw(_("You cannot request access changes for yourself."), frappe.PermissionError)
	if not frappe.db.exists("User", user) or user in ("Administrator", "Guest"):
		frappe.throw(_("Unknown user {0}").format(user))
	add_roles, remove_roles = _stored_roles(add_roles), _stored_roles(remove_roles)
	add_permissions, remove_permissions = _stored_permissions(add_permissions), _stored_permissions(remove_permissions)
	_assert_access_admin(me, add_roles + remove_roles)
	if not (add_roles or remove_roles or add_permissions or remove_permissions):
		frappe.throw(_("Nothing to change."))
	_assert_grantable(add_roles)
	_assert_company_scope(me, user, add_permissions, remove_permissions)
	# the resulting role set must satisfy the least-privilege rule (checked again when applied)
	current = set(frappe.get_all("Has Role", filters={"parent": user, "parenttype": "User"}, pluck="role"))
	result = (current - set(remove_roles)) | set(add_roles)
	if any(r.startswith(ROLE_PREFIX) for r in result):
		bad = sorted(r for r in result if not r.startswith(ROLE_PREFIX) and r not in technical_roles() | {"All", "Guest"})
		if bad:
			frappe.throw(_("A user with 2B business roles may not hold standard business roles: {0}").format(", ".join(bad)),
			             frappe.PermissionError, title=_("Least privilege"))
	return _new_change(user, reason, add_roles=add_roles, remove_roles=remove_roles, add_permissions=add_permissions,
	                   remove_permissions=remove_permissions)


def _new_change(user, reason, add_roles=(), remove_roles=(), add_permissions=(), remove_permissions=(), account_recovery=0):
	doc = frappe.get_doc({
		"doctype": ACCESS, "user": user, "status": "Pending", "reason": reason, "requested_by": frappe.session.user,
		"requested_on": now_datetime(), "add_roles": "\n".join(add_roles), "remove_roles": "\n".join(remove_roles),
		"add_permissions": json.dumps(list(add_permissions)), "remove_permissions": json.dumps(list(remove_permissions)),
		"account_recovery": account_recovery,
	})
	doc.flags.twob_engine = True
	doc.insert(ignore_permissions=True)
	from twob_core.approvals.engine import log_event

	what = "account recovery: " if account_recovery else ""
	log_event("Access Change Requested", ("User", user), comment=f"{doc.name}: {what}{reason}")
	return {"name": doc.name}


@frappe.whitelist(methods=["POST"])
def request_account_recovery(user: str, reason: str):
	"""Ask that the owner of an account gets a new sign-in link. Approval by a second administrator
	removes the old password, keys and sessions and mails the link to the address of the account."""
	with _refusals_logged("account recovery request", user):
		me = frappe.session.user
		_assert_access_admin(me)
		if not (reason or "").strip():
			frappe.throw(_("A reason is mandatory."))
		user = _stored_name("User", user) or user
		if user == me:
			frappe.throw(_("You cannot request access changes for yourself."), frappe.PermissionError)
		# the lock makes a second, simultaneous request wait and then see the first one
		if user in ("Administrator", "Guest") or not cint(frappe.db.get_value("User", user, "enabled", for_update=True)):
			frappe.throw(_("Unknown or disabled user {0}").format(user))
		_assert_access_admin(me, credentials.business_roles(user))
		_assert_company_scope(me, user, [], [])
		if frappe.db.get_value(ACCESS, {"user": user, "account_recovery": 1, "status": "Pending"}, for_update=True):
			frappe.throw(_("An account recovery for {0} is already waiting for a decision.").format(user))
		return _new_change(user, reason, account_recovery=1)


def _apply(doc):
	"""Apply the change. Returns True if the old sign-in data was removed and the owner needs a link."""
	before = credentials.business_roles(doc.user)
	frappe.flags.twob_access_apply = True
	try:
		user = frappe.get_doc("User", doc.user)
		add, remove = _lines(doc.add_roles), set(_lines(doc.remove_roles))
		user.set("roles", [r for r in user.roles if r.role not in remove])
		have = {r.role for r in user.roles}
		for r in add:
			if r not in have:
				user.append("roles", {"role": r})
		user.flags.ignore_permissions = True
		user.save()
		for p in _lines(doc.add_permissions):
			if not frappe.db.exists("User Permission", {"user": doc.user, "allow": p["allow"], "for_value": p["for_value"]}):
				frappe.get_doc({"doctype": "User Permission", "user": doc.user, "allow": p["allow"], "for_value": p["for_value"],
				                "apply_to_all_doctypes": 1}).insert(ignore_permissions=True)
		for p in _lines(doc.remove_permissions):
			for n in frappe.get_all("User Permission", {"user": doc.user, "allow": p["allow"], "for_value": p["for_value"]}, pluck="name"):
				frappe.delete_doc("User Permission", n, ignore_permissions=True)
	finally:
		frappe.flags.twob_access_apply = False
	gained = credentials.business_roles(doc.user) - before
	# G45: whoever created the account may know its password, so it must not carry over to the first
	# role or to an administrator role
	if not (doc.account_recovery or (gained and not before) or gained & PRIVILEGED_ROLES):
		return False
	credentials.revoke(doc.user)
	return True


def _decide(name, approve, comment):
	me = frappe.session.user
	# locked: of two simultaneous decisions the second waits and then finds the change decided
	doc = frappe.get_doc(ACCESS, name, for_update=True)
	_assert_access_admin(me)
	if doc.status != "Pending":
		frappe.throw(_("{0} is {1}, not Pending.").format(name, doc.status))
	if me in (doc.requested_by, doc.user):
		frappe.throw(_("The requester or the affected user cannot decide this access change (dual authorization)."),
		             frappe.PermissionError, title=_("Separation of duties"))
	if doc.get("enable_account"):  # N1: enabling an account, see lifecycle.py
		from twob_core import lifecycle

		return lifecycle.decide_enable(doc, approve, comment)
	add_permissions, remove_permissions = _lines(doc.add_permissions), _lines(doc.remove_permissions)
	if approve:
		# checked again: roles, companies and administrators may have changed since the request
		doc.add_roles = "\n".join(_stored_roles(_lines(doc.add_roles)))
		doc.remove_roles = "\n".join(_stored_roles(_lines(doc.remove_roles)))
		add_permissions, remove_permissions = _stored_permissions(add_permissions), _stored_permissions(remove_permissions)
		doc.add_permissions, doc.remove_permissions = json.dumps(add_permissions), json.dumps(remove_permissions)
		_assert_grantable(_lines(doc.add_roles))
	touched = _lines(doc.add_roles) + _lines(doc.remove_roles)
	if doc.account_recovery:
		touched += credentials.business_roles(doc.user)  # whoever opens an account reaches its roles
		if approve:
			credentials.require_mail()
	for admin in (me, doc.requested_by) if approve else (me,):
		_assert_access_admin(admin, touched)
		_assert_company_scope(admin, doc.user, add_permissions, remove_permissions)
	from twob_core.approvals.engine import log_event

	doc.status = "Applied" if approve else "Rejected"
	doc.decided_by, doc.decided_on, doc.decision_comment = me, now_datetime(), comment
	doc.flags.twob_engine = True
	doc.save(ignore_permissions=True)
	needs_link = False
	if approve:
		needs_link = _apply(doc)
		log_event("Access Change Approved", ("User", doc.user), comment=f"{name}: {comment or ''}")
		log_event("Access Change Applied", ("User", doc.user),
		          comment=f"{name}: +roles {_lines(doc.add_roles)} -roles {_lines(doc.remove_roles)} "
		                  f"+perms {_lines(doc.add_permissions)} -perms {_lines(doc.remove_permissions)}"
		                  + (" account recovery" if doc.account_recovery else "")
		                  + (" old sign-in data removed" if needs_link else ""))
	else:
		log_event("Access Change Rejected", ("User", doc.user), comment=f"{name}: {comment or ''}")
	link_sent = needs_link and credentials.mail_is_configured()
	if link_sent:
		credentials.send_link(doc.user)  # last: sending commits
	return {"name": name, "status": doc.status, "credentials_removed": needs_link, "link_sent": link_sent}


@frappe.whitelist(methods=["POST"])
def approve_access_change(name: str, comment: str | None = None):
	with _refusals_logged(f"approval of {name}", frappe.db.get_value(ACCESS, name, "user")):
		return _decide(name, True, comment)


@frappe.whitelist(methods=["POST"])
def reject_access_change(name: str, comment: str):
	if not (comment or "").strip():
		frappe.throw(_("A reason is required to reject."))
	with _refusals_logged(f"rejection of {name}", frappe.db.get_value(ACCESS, name, "user")):
		return _decide(name, False, comment)


def bootstrap_admin(email: str, first_name: str = "Admin", password: str | None = None):
	"""Console only (bench execute): create or grant a 2B System Administrator without a second
	person, for the first two administrators of a site. Refused as soon as two others exist: then the
	normal two-person access change is possible. Always logged.

	`password` is for test sites only. Elsewhere the person sets it through the link sent to their
	address; otherwise the operator of the console would hold both first accounts (G45)."""
	if frappe.session.user != "Administrator" or getattr(frappe.local, "request", None):
		frappe.throw(_("Bootstrap runs from the server console only."), frappe.PermissionError)
	from twob_core.approvals.engine import log_event

	if frappe.db.exists("User", email) and credentials.SYSTEM_ADMIN in credentials.business_roles(email):
		return
	if credentials.other_system_administrators(email) >= 2:
		log_event("Access Change Refused", ("User", "Administrator"), comment=f"bootstrap of {email} refused: two System Administrators exist")
		frappe.db.commit()
		frappe.throw(_("Two System Administrators exist. Use an access change, requested and approved by them."), frappe.PermissionError)
	if password and not frappe.conf.allow_tests:
		frappe.throw(_("A password may be given only on a test site."), frappe.PermissionError)
	frappe.flags.twob_access_apply = True
	try:
		new = not frappe.db.exists("User", email)
		if new:
			u = frappe.get_doc({"doctype": "User", "email": email, "first_name": first_name, "send_welcome_email": 0,
			                    "user_type": "System User"})
			if password:
				u.new_password = password
			u.insert(ignore_permissions=True)
		u = frappe.get_doc("User", email)
		u.append("roles", {"role": credentials.SYSTEM_ADMIN})
		u.save(ignore_permissions=True)
	finally:
		frappe.flags.twob_access_apply = False
	if not new:
		credentials.revoke(u.name)
	log_event("Bootstrap", ("User", u.name), comment="2B System Administrator granted from the server console")
	frappe.db.commit()
	if not password and credentials.mail_is_configured():
		credentials.send_link(u.name)
		frappe.db.commit()


# --------------------------------------------------------------------------- Administrator hardening

def admin_web_access() -> bool:
	"""A missing or misspelled setting means no."""
	return frappe.conf.get("twob_admin_web_access") == "allow"


def on_session_creation(login_manager=None):
	user = frappe.session.user
	if user != "Administrator":
		return
	from twob_core.approvals.engine import log_event

	ip = getattr(frappe.local, "request_ip", None)
	if not admin_web_access():
		log_event("Administrator Session Refused", ("User", "Administrator"), user="Administrator", comment=f"ip={ip}")
		frappe.db.commit()
		frappe.throw(_("Administrator web/API access is disabled on this site. Use a named account."),
		             frappe.AuthenticationError)
	log_event("Administrator Session", ("User", "Administrator"), user="Administrator", comment=f"ip={ip}")


def deny_admin_requests():
	"""auth_hooks: refuse every web/API request as Administrator (session or token) unless allowed."""
	if frappe.session.user == "Administrator" and not admin_web_access():
		frappe.throw(_("Administrator web/API access is disabled on this site."), frappe.AuthenticationError)
