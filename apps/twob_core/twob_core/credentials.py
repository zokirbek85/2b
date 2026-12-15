"""G45: nobody gets into the account of another person, so two approvals mean two persons.

Every maker-checker rule of 2B compares user names. It is worth nothing if one person can sign in
under the name of another. Therefore:

- Password, API key, reset key, external login and the redirect after a reset of an account with
  roles can be set only by its owner. Everyone else is refused, Administrator included. The check is
  on the User document, so REST, Desk, client API, bulk update, import and jobs meet the same rule.
- User accounts are not renamed or merged (the reset mail would go to the new name).
- Nobody is impersonated.
- A holder of an administrator role gets a reset link only through an account recovery that two other
  administrators request and approve (twob_core.access). An e-mailed login link is refused as well.
- When an account receives its first 2B role, or an administrator role, everything that was set
  before (a password its creator knows, keys, external logins, sessions) is removed. The owner sets a
  password through the link sent to the e-mail address of the account.

A link is only ever mailed to the address of the account. No function returns or prints it.

G50 adds the ways around the User document: a session over the web starts only from the login page, from
the own reset link or from an e-mailed login link (on_login); tokens and links to an external login are
not written for anybody (guard_token); LDAP and external login providers stay off until the Product
Owner decides otherwise (guard_external_login). The outgoing mail is in mail_control.py.
Successful and refused attempts go to the hash-chained audit trail.
"""

import frappe
from frappe import _

from twob_core.audit import context, log_when_settled

ACTION_CHANGED = "Credential Change"
ACTION_REFUSED = "Credential Change Refused"
SYSTEM_ADMIN = "2B System Administrator"
# besides new_password and social_logins; clearing them is harmless and part of Frappe's own reset
SECRET_FIELDS = ("api_key", "api_secret", "reset_password_key", "redirect_url")


def _setup() -> bool:
	fl = frappe.flags
	return bool(fl.in_install or fl.in_patch or fl.in_migrate or fl.in_setup_wizard)


def business_roles(user: str) -> set:
	"""Roles that give rights: all except the automatic and the technical ones."""
	from twob_core.access import technical_roles

	held = set(frappe.get_all("Has Role", {"parent": user, "parenttype": "User"}, pluck="role"))
	return held - {"All", "Guest"} - technical_roles()


def is_protected(user: str) -> bool:
	return user == "Administrator" or bool(business_roles(user))


def is_administrator_account(user: str) -> bool:
	from twob_core.access import PRIVILEGED_ROLES

	return user == "Administrator" or bool(business_roles(user) & PRIVILEGED_ROLES)


def refuse(user: str, what: str, reason: str | None = None):
	log_when_settled(ACTION_REFUSED, ("User", user), comment=f"{what} ({context()})")
	frappe.throw(reason or _("Only {0} can change the sign-in data of this account. If access is lost, request an account "
	                         "recovery; another administrator approves it.").format(user),
	             frappe.PermissionError, title=_("Separation of duties"))


# --------------------------------------------------------------------------- User document

def guard_credentials(doc, method=None):
	"""User.before_validate. Frappe hides new_password in validate, so this runs earlier."""
	if _setup() or doc.is_new():
		return  # a new account has no right yet; see revoke() for what happens when it gets one
	changed = _changed_credentials(doc)
	if not changed:
		return
	if doc.name != frappe.session.user and is_protected(doc.name):
		refuse(doc.name, "set " + ", ".join(changed))
	doc.flags.twob_credentials = changed


def _changed_credentials(doc) -> list:
	changed = ["password"] if doc.get("new_password") else []
	stored = frappe.db.get_value("User", doc.name, SECRET_FIELDS, as_dict=True) or {}
	for f in SECRET_FIELDS:
		value = doc.get(f)
		if value and value != stored.get(f) and not doc.is_dummy_password(value):
			changed.append(f)
	have = {(r.provider, r.userid, r.username) for r in frappe.get_all(
		"User Social Login", {"parent": doc.name, "parenttype": "User"}, ["provider", "userid", "username"])}
	if {(r.provider, r.userid, r.username) for r in doc.get("social_logins") or []} - have:
		changed.append("external login")
	return changed


def log_change(doc, method=None):
	"""User.on_update"""
	if changed := doc.flags.pop("twob_credentials", None):
		from twob_core.approvals.engine import log_event

		log_event(ACTION_CHANGED, ("User", doc.name), comment=f"{', '.join(changed)} set by {frappe.session.user} ({context()})")


def block_impersonation(doc, method=None):
	"""Activity Log.before_insert: Frappe writes this entry before it opens the other session."""
	if doc.get("operation") == "Impersonate":
		refuse(doc.user, "impersonate", _("Working under the name of another user is not allowed."))


EMAILED_LINK = "frappe.www.login.login_via_key"
# the only functions after which a session may start: each of them has checked a secret of the owner
SIGN_IN = ("login", "frappe.core.doctype.user.user.update_password", EMAILED_LINK)


def entry_point(request) -> str:
	"""The function this request calls. The path decides; `cmd` counts only without one."""
	path = request.path or ""
	return path.split("/method/", 1)[1].strip("/") if "/method/" in path else str(frappe.form_dict.get("cmd") or "")


def on_login(login_manager):
	"""Every new session passes here, whoever opens it: wizard, LDAP, external login, invitation, ..."""
	request, user = getattr(frappe.local, "request", None), login_manager.user
	if not request or user in (None, "", "Guest"):
		return  # server console; signing out
	called = entry_point(request)
	if called not in SIGN_IN:
		refuse(user, f"open a session through {called[:100] or 'an unknown way'}", _("Sign in on the login page with the own password."))
	# a login link from an e-mail is a password reset without the reset: not for administrators
	if called == EMAILED_LINK and is_administrator_account(user):
		refuse(user, "sign in with an e-mailed link", _("Administrators sign in with their password."))


def refuse_foreign_keys():
	"""auth_hooks. With this header Frappe takes the API key from any document type and signs in as the
	user named there. Keys of persons belong to their User record only."""
	source = frappe.get_request_header("Frappe-Authorization-Source")
	if source and source != "User":
		user = frappe.session.user
		frappe.set_user("Guest")
		refuse(user, f"sign in with an API key of document type {source[:100]}", _("API keys belong to a user account."))


def guard_token(doc, method=None, *args, **kwargs):
	"""OAuth Bearer Token, OAuth Authorization Code, User Social Login written on their own: each one is a
	way to sign in without the password. Rows of the own user record do not fire this."""
	from twob_core.policy_guard import installing

	if installing() or method == "on_trash":
		return
	owner = doc.parent if doc.doctype == "User Social Login" else doc.get("user")
	refuse(owner if owner and frappe.db.exists("User", owner) else frappe.session.user, f"write {doc.doctype}",
	       _("Tokens and external logins are not created for a user. External login is switched off."))


def guard_external_login(doc, method=None, *args, **kwargs):
	"""LDAP Settings and Social Login Key."""
	from twob_core.policy_guard import installing, refuse as refuse_policy

	if not installing() and (doc.get("enabled") or doc.get("enable_social_login")):
		refuse_policy(f"switch on external login: {doc.doctype} {doc.name or ''}",
		              _("Sign-in through LDAP or an external provider needs a decision of the Product Owner."))


class UserCredentialControl:
	"""Mixed into Frappe's User (hooks: extend_doctype_class)."""

	def check_permission(self, permtype="read", permlevel=None):
		try:
			return super().check_permission(permtype, permlevel)
		except frappe.PermissionError:
			if permtype == "write" and self.name != frappe.session.user:
				log_when_settled(ACTION_REFUSED, ("User", self.name), comment=f"write to the account, no right ({context()})")
			raise

	def before_rename(self, old, new, merge=False):
		"""A new name is a new e-mail address, and renaming or merging rewrites the names in the audit trail.
		Here and not in a hook, because Frappe's own method already deletes settings of the old account."""
		if not _setup():
			refuse(old, f"rename to {new}", _("User accounts are not renamed or merged. Create a new account and move the roles "
			                                  "with an access change."))
		return super().before_rename(old, new, merge)

	def validate_reset_password(self):
		super().validate_reset_password()
		if frappe.form_dict.get("new_password"):  # Frappe's update_password calls this after the change
			log_when_settled(ACTION_CHANGED, ("User", self.name), comment=f"password set by the owner ({context()})", on_rollback=False)

	def _reset_password(self, send_email=False, password_expired=False):
		approved = frappe.flags.twob_link_for == self.name
		# password_expired: the owner has just signed in with the old password
		if not (approved or password_expired or _setup()):
			if is_administrator_account(self.name):
				refuse(self.name, "password reset link without an approved recovery")
			if not send_email and is_protected(self.name):
				refuse(self.name, "password reset link to someone else than the owner")
		link = super()._reset_password(send_email=send_email, password_expired=password_expired)
		if send_email:
			log_when_settled(ACTION_CHANGED, ("User", self.name), comment=f"reset link sent to the account's address ({context()})",
			                 on_rollback=False)
		return link


# --------------------------------------------------------------------------- called by access / emergency

def mail_is_configured() -> bool:
	return bool(frappe.conf.get("mail_server")
	            or frappe.db.exists("Email Account", {"default_outgoing": 1, "enable_outgoing": 1, "awaiting_password": 0}))


def require_mail():
	if not mail_is_configured():
		frappe.throw(_("The link goes only to the e-mail address of the account, and this site has no outgoing e-mail account. "
		               "Nothing was changed."), title=_("E-mail not configured"))


def revoke(user: str):
	"""Remove every way to sign in. In the caller's transaction (Frappe's own functions commit)."""
	frappe.db.delete("__Auth", {"doctype": "User", "name": user, "fieldname": ["in", ["password", "api_secret"]]})
	frappe.db.set_value("User", user, {"api_key": None, "api_secret": None, "reset_password_key": None, "redirect_url": None})
	frappe.db.delete("User Social Login", {"parent": user, "parenttype": "User"})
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


def send_link(user: str):
	"""Mail the personal link. Last step of the caller: sending commits."""
	frappe.flags.twob_link_for = user
	try:
		frappe.get_doc("User", user)._reset_password(send_email=True)
	finally:
		frappe.flags.twob_link_for = None


def other_system_administrators(user: str) -> int:
	"""Enabled System Administrators besides `user`."""
	holders = frappe.get_all("Has Role", {"role": SYSTEM_ADMIN, "parenttype": "User", "parent": ["!=", user]}, pluck="parent")
	return frappe.db.count("User", {"name": ["in", holders or [""]], "enabled": 1})
