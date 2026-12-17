"""Who may receive a live message (G54).

Frappe sends live messages to rooms and checks a right only when a person enters the room, for some
rooms not at all. 2B asks at the moment of sending: realtime/handlers.js calls `check` for every
receiver, with the sign-in of that receiver, and passes on only what is allowed. The rights are the
ones of the document itself (frappe.has_permission, with company limits and all 2B rules); there is
no second list of rights and nobody receives more than they may open.

Every fault means "not sent" (fail closed):
- realtime/server.js is the websocket service. Frappe's own way of sending to a whole room does not
  exist in it, and a connection without the 2B rule is in no room.
- `emit` sends on a channel of its own. Frappe's service listens to another one, so it has nothing to
  pass on if somebody starts it instead of server.js.
- `problems` says whether the rule is in force (readiness, every ten minutes `scheduled_check`).
"""

import hashlib
import json
from contextlib import suppress
from pathlib import Path

import frappe
import frappe.realtime
import redis

from twob_core.company_scope import user_companies, visible_users

MOST = 200  # documents in one question
CHANNEL = "twob:events"
STATUS = "twob:live:status"  # written by realtime/status.js
RULE_FILES = ("handlers.js", "health.js", "server.js", "status.js")
TITLE = "2B live messages: the protection is not in force"


# --------------------------------------------------------------------------- sending

_frappe_emit = frappe.realtime.emit_via_redis


def emit(event, message, room):
	"""In place of frappe.realtime.emit_via_redis on a site with 2B. The same message, another channel."""
	if not _has_2b():
		return _frappe_emit(event, message, room)
	from frappe.utils.background_jobs import get_redis_connection_without_auth

	with suppress(redis.exceptions.ConnectionError):
		get_redis_connection_without_auth().publish(CHANNEL, frappe.as_json(
			{"event": event, "message": message, "room": room, "namespace": frappe.local.site}))


def _has_2b():
	try:
		return "twob_core" in frappe.get_installed_apps()
	except Exception:
		return True  # not known: the channel with the check


def use_own_channel(**_kwargs):
	"""When twob_core is loaded, and before every request and job: a worker may take the list of hooks
	from the cache and send a message without having loaded any 2B code."""
	frappe.realtime.emit_via_redis = emit


# --------------------------------------------------------------------------- the question before sending


def _may_open(doctype, name, user):
	"""True, False, or None if the right could not be checked (an error). Only True is sent."""
	try:
		return bool(doctype and name and frappe.db.exists("DocType", doctype) and frappe.db.exists(doctype, name)
		            and frappe.has_permission(doctype, "read", doc=name, user=user))
	except (frappe.PermissionError, frappe.DoesNotExistError):
		return False
	except Exception as e:
		_log("the right to a document could not be checked", e)
		return None
	finally:
		frappe.clear_messages()


def _log(what, error):
	# without the text of the error, the document and the person: this log is read by the technical team
	frappe.logger("twob_live").error(f"live message not sent: {what} ({type(error).__name__})")


def _check_company_scope(user):
	"""A user without company limits sees all companies. Make sure that "no limit" is a fact and not a
	list that could not be read or is out of date."""
	if user_companies(user) is None and user != "Administrator" and frappe.db.exists("User Permission", {"user": user, "allow": "Company"}):
		raise RuntimeError("company scope not known")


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
	try:
		_check_company_scope(user)
		visible = visible_users(user) if names else None
	except Exception as e:
		_log("the companies of a person are not known", e)
		return {"user": user, "documents": [False] * len(asked), "users": [], "faults": 1}
	answers = [_may_open(str(d), str(n), user) for d, n in asked]
	answer = {
		"user": user,
		"documents": [a is True for a in answers],
		"users": [u for u in names if visible is None or u in visible],
	}
	if faults := answers.count(None):
		answer["faults"] = faults
	return answer


# --------------------------------------------------------------------------- is the rule in force?


def rule_version() -> str:
	folder = Path(frappe.get_app_path("twob_core")).parent / "realtime"
	return hashlib.sha256(b"".join((folder / f).read_bytes() for f in RULE_FILES)).hexdigest()


def read_status() -> dict:
	from frappe.utils.background_jobs import get_redis_connection_without_auth

	try:
		return json.loads(get_redis_connection_without_auth().get(STATUS) or b"{}")
	except Exception:
		return {}


def problems(status: dict | None = None) -> list[str]:
	"""Empty only if the websocket service runs with the present 2B rule and no check has failed lately."""
	status = read_status() if status is None else status
	out = []
	if frappe.realtime.emit_via_redis is not emit:
		out.append("live messages use the channel of Frappe's own service")
	if not status.get("started"):
		out.append("no signal from the websocket service of 2B: it does not run, or it is Frappe's own service")
		return out
	if not status.get("guarded"):
		out.append("the websocket service was not started with realtime/server.js")
	if not status.get("rule"):
		out.append("the websocket service could not load the 2B rule: no live messages are sent")
	elif status.get("version") != rule_version():
		out.append("the websocket service runs with other rules than installed: restart it")
	for site in (frappe.local.site, "-"):  # "-": concerns every site
		if fault := (status.get("failures") or {}).get(site):
			out.append(f"{fault['count']} checks of live messages failed in the last 15 minutes, last reason: {fault['last']}; not sent")
	return out


def scheduled_check():
	"""Every ten minutes. The same state is written to the Error Log once, and again after it was good."""
	found = problems()
	state = sorted({p.lstrip("0123456789 ") for p in found})
	cache = frappe.cache
	if state and state != cache.get_value("twob_live_reported"):
		frappe.log_error(title=TITLE, message="\n".join(found))
		frappe.db.commit()
	cache.set_value("twob_live_reported", state)
	return found
