"""Tamper evidence for the 2B audit trail (TwoB Approval Log).

Every entry stores prev_hash and entry_hash = SHA-256(prev_hash + canonical entry). Entries are never
updated or deleted (G55):
- the names in an entry are plain text, not links: Frappe rewrites every link when a document is
  renamed or merged, and history must keep the name of its time;
- two database triggers refuse every UPDATE and DELETE of the table, whoever asks (`protect`);
- a renaming or merge is an entry of its own (`record_rename`), with the old name as comment,
  written right after the renaming is saved.
  company_scope.py follows it, so the history stays readable for those who may read the document.
Whoever administers the database can still remove the triggers. That breaks the chain, which
verify_chain() reports; a daily job runs it and records the damage as a new entry.
"""

import hashlib
import json
from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import cstr, get_datetime, now_datetime

LOG = "TwoB Approval Log"
FIELDS = ("name", "request", "reference_doctype", "reference_name", "action", "level", "user", "timestamp",
          "doc_hash", "comment")
GENESIS = "0" * 64
RENAMED = ("Renamed", "Merged")
DAMAGED = "Audit Trail Damaged"
REFUSAL = "SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Entries of the 2B audit trail are never changed or deleted'"
TRIGGERS = {"twob_log_no_update": "UPDATE", "twob_log_no_delete": "DELETE"}


def entry_hash(row, prev_hash) -> str:
	payload = {f: ("" if row.get(f) is None else str(row.get(f))) for f in FIELDS}
	return hashlib.sha256((prev_hash + json.dumps(payload, sort_keys=True)).encode()).hexdigest()


def chain(doc):
	"""Called from TwoB Approval Log.validate: link the entry to the previous one.
	The row lock on the last entry serializes concurrent writers.

	`creation` is the order of the chain, so it is set here, under the lock, and is always later than
	the previous entry. Frappe sets it before the lock, and two simultaneous entries, or a clock that
	goes back, would look like a reordered trail. `timestamp` (part of the hash) keeps the real time."""
	last = frappe.db.sql(
		f"select entry_hash, creation from `tab{LOG}` where entry_hash is not null order by creation desc, name desc limit 1 for update"
	)
	doc.prev_hash = last[0][0] if last else GENESIS
	if last and get_datetime(doc.creation or now_datetime()) <= last[0][1]:
		doc.creation = str(last[0][1] + timedelta(microseconds=1))
	# Frappe cleans HTML out of the comment after this hook; the hash must be taken from what is stored,
	# or a comment like "<script>" typed by any approver looks like a changed entry
	doc._sanitize_content()
	doc.entry_hash = entry_hash(doc.as_dict(), doc.prev_hash)


def context() -> str:
	if getattr(frappe.local, "request", None):
		return "web"
	if getattr(frappe.local, "job", None):
		return "background job"
	return "console"


def log_when_settled(action, ref, user=None, comment=None, on_rollback=True):
	"""Write an entry after the caller's transaction ends. A refusal must survive the rollback it
	causes; a success (on_rollback=False) is written only if the change was really saved."""
	from twob_core.approvals.engine import log_event

	user = user or frappe.session.user
	done = []

	def write():
		if done:
			return
		done.append(1)
		log_event(action, ref, user=user, comment=comment)
		frappe.db.commit()

	if on_rollback:
		frappe.db.after_rollback.add(write)
	frappe.db.after_commit.add(write)


@frappe.whitelist()
def verify_chain():
	"""Recompute the chain. Returns {"ok", "entries", "problems": [...]}."""
	if not frappe.has_permission(LOG, "read"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	entries, problems = _verify()
	return {"ok": not problems, "entries": entries, "problems": problems[:100]}


def _verify():
	rows = frappe.db.sql(
		f"select {', '.join('`' + f + '`' for f in FIELDS)}, prev_hash, entry_hash from `tab{LOG}` order by creation, name",
		as_dict=True,
	)
	problems, prev = [], GENESIS
	for r in rows:
		if r.prev_hash != prev:
			problems.append({"entry": r.name, "problem": "chain broken before this entry (entry deleted or reordered)"})
		if entry_hash(r, r.prev_hash or "") != r.entry_hash:
			problems.append({"entry": r.name, "problem": "entry content changed after it was written"})
		prev = r.entry_hash
	return len(rows), problems


def daily_verify():
	res = verify_chain()
	from twob_core.emergency import open_windows

	if open_windows():
		frappe.log_error(title="2B emergency access window not finished", message=json.dumps(open_windows()))
	if not res["ok"]:
		frappe.log_error(title="2B audit trail integrity failure", message=json.dumps(res, indent=1))
	record_damage()


def record_damage():
	"""A broken chain or a missing trigger is an event of its own, written once for the same state. The
	damaged entries stay as they are."""
	from twob_core.approvals.engine import log_event

	_entries, problems = _verify()
	found = [f"{p['entry']}: {p['problem']}" for p in problems] + protection_gaps()
	if not found:
		return
	mark = hashlib.sha256(json.dumps(found).encode()).hexdigest()[:12]
	last = frappe.get_all(LOG, {"action": DAMAGED}, pluck="comment", order_by="creation desc", limit=1)
	if not last or f"[{mark}]" not in last[0]:
		log_event(DAMAGED, ("User", "Administrator"), user="Administrator",
		          comment=(f"[{mark}] {len(found)} findings; " + " | ".join(found[:5]))[:1000])
		frappe.db.commit()


# --------------------------------------------------------------------------- entries are never changed


def _installed_triggers() -> dict:
	return {r[0]: r[1:] for r in frappe.db.sql(
		"select trigger_name, event_manipulation, action_timing, action_statement, definer from information_schema.triggers "
		"where trigger_schema = database() and event_object_table = %s", f"tab{LOG}")}


def _me() -> str:
	"""The account this site works as, in the form information_schema gives a trigger's owner."""
	return frappe.db.sql("select current_user()")[0][0]


def _trigger_state(installed: dict, me: str) -> dict:
	"""name -> None (as it must be), "missing" (absent or different), or the foreign owner (G57)."""
	out = {}
	for name, event in TRIGGERS.items():
		got = installed.get(name)
		if not got or got[:3] != (event, "BEFORE", REFUSAL):
			out[name] = "missing"
		elif got[3] != me:
			out[name] = got[3]
		else:
			out[name] = None
	return out


def protection_gaps() -> list[str]:
	"""G55, and G57: a refusal trigger that belongs to another database account (after a restore under
	another account, a renamed or replaced account, triggers recreated by hand, or a dropped owner) is
	not counted as protection. Without its owner a trigger fails with a database error instead of the
	2B refusal, and nothing would say why."""
	me = _me()
	gaps = []
	for name, state in _trigger_state(_installed_triggers(), me).items():
		if state == "missing":
			gaps.append(f"the database does not refuse {TRIGGERS[name]} of the audit trail (trigger {name}): run migrate")
		elif state:
			gaps.append(f"the audit trail trigger {name} belongs to {state}, not to {me}: run migrate")
	return gaps


def protect():
	"""After install and every migrate. Writes only what is missing, different or owned by another
	account; the trigger is then created again under the site's own account (G57)."""
	for name, state in _trigger_state(_installed_triggers(), _me()).items():
		if state:
			frappe.db.sql_ddl(f"create or replace trigger `{name}` before {TRIGGERS[name]} on `tab{LOG}` for each row {REFUSAL}")


def record_rename(doc, method=None, old=None, new=None, merge=False):
	"""doc_events '*' after_rename. The entry is written right after the renaming is saved, in a short
	transaction of its own: a renaming locks rows in many tables, and taking the end of the chain inside
	it made renamings and approvals wait for each other (deadlock). If it cannot be written, the old
	entries stay hidden from the readers of the document (never shown to others) and an error is logged."""
	if merge:
		frappe.flags.twob_merged = (doc.doctype, old)  # Frappe deletes the old document next
	if not frappe.db.exists(LOG, {"reference_doctype": doc.doctype, "reference_name": cstr(old)}):
		return
	action, ref, user = "Merged" if merge else "Renamed", (doc.doctype, new), frappe.session.user

	def write():
		from twob_core.approvals.engine import log_event

		for attempt in range(3):
			try:
				log_event(action, ref, user=user, comment=cstr(old))
				frappe.db.commit()
				return
			except frappe.QueryDeadlockError:
				frappe.db.rollback()
		frappe.log_error(title="2B audit trail: a renaming was not recorded", message=f"{ref[0]}: {old} -> {new}")
		frappe.db.commit()

	frappe.db.after_commit.add(write)


def keep_documents_with_history(doc, method=None):
	"""doc_events '*' on_trash. Frappe refuses to delete a document that others link to. The entries are
	no links any more, so this keeps the rule for them (forced deletion and merge as before)."""
	if doc.flags.force_delete or frappe.flags.twob_merged == (doc.doctype, doc.name):
		return
	entry = frappe.db.exists(LOG, {"reference_doctype": doc.doctype, "reference_name": cstr(doc.name)})
	if not entry and doc.doctype == "User":
		entry = frappe.db.exists(LOG, {"user": doc.name})
	if entry:
		from frappe.model.delete_doc import raise_link_exists_exception

		raise_link_exists_exception(doc, LOG, entry)


def rebuild_chain_for_legacy_rows():
	"""One-off (patch): chain entries written before hashing existed, in creation order. Never for a
	trail that has a chain already."""
	if frappe.db.sql(f"select 1 from `tab{LOG}` where entry_hash is not null limit 1"):
		return
	prev = GENESIS
	for r in frappe.db.sql(
		f"select {', '.join('`' + f + '`' for f in FIELDS)}, entry_hash from `tab{LOG}` order by creation, name", as_dict=True
	):
		h = entry_hash(r, prev)
		frappe.db.sql(f"update `tab{LOG}` set prev_hash=%s, entry_hash=%s where name=%s", (prev, h, r.name))
		prev = h
