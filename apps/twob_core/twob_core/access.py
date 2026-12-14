"""Dual authorization for access changes, protection of the permission policy, and
Administrator hardening (PO priorities 2 and 3 before any pilot).

- Role assignments on User and every User Permission change go through a TwoB Access Change:
  one authorized person requests, a different authorized person approves, and the engine applies
  it. Direct changes are refused for everyone, Administrator included (except install/migrate and
  the logged console bootstrap of the first administrators).
- G41: only 2B roles and the technical roles of the policy can be granted, to any user.
- G42: an administrator with Company User Permissions handles only users and permissions inside
  those companies; a Company Administrator without any company handles nobody.
- Rights of 2B roles (Custom DocPerm) can change only through the reviewed policy file, applied
  on migrate. The Role Permission Manager cannot change them at runtime.
- Administrator: cannot approve, activate configuration or decide access changes; every
  Administrator web session is written to the audit trail; with site config
  `twob_admin_web_access = "deny"` web/API access as Administrator is refused (production setting).
"""

import json

import frappe
from frappe import _
from frappe.utils import now_datetime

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


def guard_policy_perms(doc, method=None):
	"""Custom DocPerm / Role: rights of 2B roles change only through the reviewed policy file."""
	if frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.twob_policy_apply:
		return
	role = doc.get("role") if doc.doctype == "Custom DocPerm" else doc.name
	if role and str(role).startswith(ROLE_PREFIX):
		frappe.throw(
			_("Rights of 2B roles are defined by the reviewed permission policy (policy.json) and applied on migrate; they cannot be changed here."),
			frappe.PermissionError, title=_("Not allowed"),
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


@frappe.whitelist(methods=["POST"])
def request_access_change(user: str, reason: str, add_roles=None, remove_roles=None, add_permissions=None,
                          remove_permissions=None):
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
	doc = frappe.get_doc({
		"doctype": ACCESS, "user": user, "status": "Pending", "reason": reason, "requested_by": me,
		"requested_on": now_datetime(), "add_roles": "\n".join(add_roles), "remove_roles": "\n".join(remove_roles),
		"add_permissions": json.dumps(add_permissions), "remove_permissions": json.dumps(remove_permissions),
	})
	doc.flags.twob_engine = True
	doc.insert(ignore_permissions=True)
	from twob_core.approvals.engine import log_event

	log_event("Access Change Requested", ("User", user), comment=f"{doc.name}: {reason}")
	return {"name": doc.name}


def _apply(doc):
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


def _decide(name, approve, comment):
	me = frappe.session.user
	doc = frappe.get_doc(ACCESS, name)
	_assert_access_admin(me)
	if doc.status != "Pending":
		frappe.throw(_("{0} is {1}, not Pending.").format(name, doc.status))
	if me in (doc.requested_by, doc.user):
		frappe.throw(_("The requester or the affected user cannot decide this access change (dual authorization)."),
		             frappe.PermissionError, title=_("Separation of duties"))
	add_permissions, remove_permissions = _lines(doc.add_permissions), _lines(doc.remove_permissions)
	if approve:
		# checked again: roles, companies and administrators may have changed since the request
		doc.add_roles = "\n".join(_stored_roles(_lines(doc.add_roles)))
		doc.remove_roles = "\n".join(_stored_roles(_lines(doc.remove_roles)))
		add_permissions, remove_permissions = _stored_permissions(add_permissions), _stored_permissions(remove_permissions)
		doc.add_permissions, doc.remove_permissions = json.dumps(add_permissions), json.dumps(remove_permissions)
		_assert_grantable(_lines(doc.add_roles))
	for admin in (me, doc.requested_by) if approve else (me,):
		_assert_access_admin(admin, _lines(doc.add_roles) + _lines(doc.remove_roles))
		_assert_company_scope(admin, doc.user, add_permissions, remove_permissions)
	from twob_core.approvals.engine import log_event

	doc.status = "Applied" if approve else "Rejected"
	doc.decided_by, doc.decided_on, doc.decision_comment = me, now_datetime(), comment
	doc.flags.twob_engine = True
	doc.save(ignore_permissions=True)
	if approve:
		_apply(doc)
		log_event("Access Change Approved", ("User", doc.user), comment=f"{name}: {comment or ''}")
		log_event("Access Change Applied", ("User", doc.user),
		          comment=f"{name}: +roles {_lines(doc.add_roles)} -roles {_lines(doc.remove_roles)} "
		                  f"+perms {_lines(doc.add_permissions)} -perms {_lines(doc.remove_permissions)}")
	else:
		log_event("Access Change Rejected", ("User", doc.user), comment=f"{name}: {comment or ''}")
	return {"name": name, "status": doc.status}


@frappe.whitelist(methods=["POST"])
def approve_access_change(name: str, comment: str | None = None):
	return _decide(name, True, comment)


@frappe.whitelist(methods=["POST"])
def reject_access_change(name: str, comment: str):
	if not (comment or "").strip():
		frappe.throw(_("A reason is required to reject."))
	return _decide(name, False, comment)


def bootstrap_admin(email: str, first_name: str = "Admin", password: str | None = None):
	"""Console only (bench execute): create or grant a 2B System Administrator without a second
	person. Used for the first two administrators of a new site; always logged as Bootstrap."""
	if frappe.session.user != "Administrator" or getattr(frappe.local, "request", None):
		frappe.throw(_("Bootstrap runs from the server console only."), frappe.PermissionError)
	frappe.flags.twob_access_apply = True
	try:
		if not frappe.db.exists("User", email):
			u = frappe.get_doc({"doctype": "User", "email": email, "first_name": first_name, "send_welcome_email": 0,
			                    "user_type": "System User"})
			if password:
				u.new_password = password
			u.insert(ignore_permissions=True)
		u = frappe.get_doc("User", email)
		if "2B System Administrator" not in {r.role for r in u.roles}:
			u.append("roles", {"role": "2B System Administrator"})
			u.save(ignore_permissions=True)
	finally:
		frappe.flags.twob_access_apply = False
	from twob_core.approvals.engine import log_event

	log_event("Bootstrap", ("User", email), comment="2B System Administrator granted from the server console")
	frappe.db.commit()


# --------------------------------------------------------------------------- Administrator hardening

def on_session_creation(login_manager=None):
	user = frappe.session.user
	if user != "Administrator":
		return
	from twob_core.approvals.engine import log_event

	ip = getattr(frappe.local, "request_ip", None)
	if frappe.conf.get("twob_admin_web_access") == "deny":
		log_event("Administrator Session Refused", ("User", "Administrator"), user="Administrator", comment=f"ip={ip}")
		frappe.db.commit()
		frappe.throw(_("Administrator web/API access is disabled on this site. Use a named account."),
		             frappe.AuthenticationError)
	log_event("Administrator Session", ("User", "Administrator"), user="Administrator", comment=f"ip={ip}")


def deny_admin_requests():
	"""auth_hooks: refuse every web/API request as Administrator (session or token) when disabled."""
	if frappe.session.user == "Administrator" and frappe.conf.get("twob_admin_web_access") == "deny":
		frappe.throw(_("Administrator web/API access is disabled on this site."), frappe.AuthenticationError)
