"""Who may receive a live message (G54).

Frappe sends live messages to rooms and checks a right only when a person enters the room, for some
rooms not at all. 2B asks at the moment of sending: realtime/handlers.js calls `check` for every
receiver, with the sign-in of that receiver, and passes on only what is allowed. The rights are the
ones of the document itself (frappe.has_permission, with company limits and all 2B rules); there is
no second list of rights and nobody receives more than they may open.
"""

import json

import frappe

from twob_core.company_scope import visible_users

MOST = 200  # documents in one question


def _may_open(doctype, name, user):
	"""False for everything that cannot be decided: unknown type or name, deleted, error in a check."""
	try:
		return bool(doctype and name and frappe.db.exists("DocType", doctype) and frappe.db.exists(doctype, name)
		            and frappe.has_permission(doctype, "read", doc=name, user=user))
	except Exception:
		frappe.clear_messages()
		return False


@frappe.whitelist(allow_guest=True, methods=["GET"])  # a guest (also: an ended session) gets an empty answer
def check(documents: str = "[]", users: str = "[]") -> dict:
	"""For the signed-in person: which of `documents` ([type, name] pairs) they may open, and which of
	`users` they may see (G46). `user` is empty when nobody active is signed in."""
	# a question of the websocket service is no activity of the person: it must not keep a session alive
	frappe.flags.read_only = True
	user = frappe.session.user
	if user == "Guest" or not frappe.db.get_value("User", user, "enabled"):
		return {"user": None}
	asked = json.loads(documents)[:MOST]
	names = json.loads(users)
	visible = visible_users(user) if names else None
	return {
		"user": user,
		"documents": [_may_open(str(d), str(n), user) for d, n in asked],
		"users": [u for u in names if visible is None or u in visible],
	}
