"""Tamper evidence for the 2B audit trail (TwoB Approval Log).

Every entry stores prev_hash and entry_hash = SHA-256(prev_hash + canonical entry). The app never
updates or deletes entries; anything that does so outside the application (direct SQL, a DB admin)
breaks the chain, which verify_chain() reports. A daily job runs the verification.
"""

import hashlib
import json
from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import get_datetime, now_datetime

LOG = "TwoB Approval Log"
FIELDS = ("name", "request", "reference_doctype", "reference_name", "action", "level", "user", "timestamp",
          "doc_hash", "comment")
GENESIS = "0" * 64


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
	return {"ok": not problems, "entries": len(rows), "problems": problems[:100]}


def daily_verify():
	res = verify_chain()
	from twob_core.emergency import open_windows

	if open_windows():
		frappe.log_error(title="2B emergency access window not finished", message=json.dumps(open_windows()))
	if not res["ok"]:
		frappe.log_error(title="2B audit trail integrity failure", message=json.dumps(res, indent=1))


def rebuild_chain_for_legacy_rows():
	"""One-off (patch): chain entries written before hashing existed, in creation order."""
	prev = GENESIS
	for r in frappe.db.sql(
		f"select {', '.join('`' + f + '`' for f in FIELDS)}, entry_hash from `tab{LOG}` order by creation, name", as_dict=True
	):
		h = entry_hash(r, prev)
		frappe.db.sql(f"update `tab{LOG}` set prev_hash=%s, entry_hash=%s where name=%s", (prev, h, r.name))
		prev = h
