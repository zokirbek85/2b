"""G56 M1-B': control layer on top of the ledger archive (M1-A').

ERPNext's scheduler reposts stock value as Administrator. When the repost has to rewrite GL rows it deletes
them by SQL (copied by the M1-A' triggers) and submits new GL, Payment Ledger and Advance Payment Ledger rows.
D18 refuses those submits, so the repost stops half way: stock changed, GL not (the G56 defect). This module
lets a *recorded* repost finish, and nothing else (PO decisions L1, L9, R1, R2, R3; D47).

- Run registry: every Repost Item Valuation (RIV) gets a cause row (source document and person) when it is
  submitted; an RIV without one is refused. Each run writes events (Started, Continued, Completed,
  Incomplete, Restart asked, Restarted) into an append-only table, with the database connection that wrote
  them. The archive's `run` column is filled through the session variable @twob_run.
- Preflight: a run starts only if the archive protection has no gap, parallel and separate GL reposting are
  off (R3) and the RIV neither recreates stock ledgers nor recalculates valuation (R2). Otherwise the run is
  refused (the RIV fails, nothing is rewritten).
- Before every commit of a run the protection is checked again. A gap raises inside the commit, so the
  whole transaction rolls back: a ledger row deleted while a trigger was missing is never committed. (A
  trigger cannot be dropped and re-created inside our transaction: our DELETE holds the table's metadata
  lock until we commit.)
- D18 exception (`ledger_row_allowed`, called by admin_policy): Administrator may only SUBMIT (insert) GL
  Entry, Payment Ledger Entry or Advance Payment Ledger Entry rows, inside a background repost job, for
  the run whose state *in the database* is In Progress, whose last event is Started / Continued written by
  this very database connection, which has a cause, of the run's company, without recreate / recalculate.
  Never a cancel, never a change after submission, never a Stock Ledger Entry or any other document.
- Restart: a failed run starts again only after two different persons (2B Chief Accountant or 2B Chief
  Financial Officer of the run's company) asked for it. Administrator is always refused. ERPNext's own
  restart paths (`restart_reposting`, `bulk_restart_reposting`) are closed while the archive is enabled;
  Administrator cannot force the repost job (`execute_repost_item_valuation`).
- Recovery: a run without progress for an hour is marked Incomplete (hourly). Closing an accounting or
  stock period is refused while runs of that company wait, run or failed.

Everything here is active only where the archive is enabled (site config `twob_g56_archive`). Elsewhere every
function behaves as ERPNext / D18 did before.

Limits (R1, dev only): the Python job check can be forged on the server console, and the database owner can
create a real run or drop triggers. Each such act leaves a RIV, a cause, run events with the connection,
archive rows and A5 log lines; it is detected, not prevented, until DB accounts are separated (G35).
"""

import json

import frappe
from frappe import _
from frappe.utils import add_to_date, flt, now_datetime

from twob_core.ledger import archive

RIV = "Repost Item Valuation"
ROWS = frozenset({"GL Entry", "Payment Ledger Entry", "Advance Payment Ledger Entry"})  # R2: no Stock Ledger Entry
EVENT, CAUSE = archive.RUN_EVENT, archive.CAUSE
ACTIVE = ("Started", "Continued")
REPOST_JOB = "erpnext.stock.doctype.repost_item_valuation.repost_item_valuation.repost_entries"
SCHEDULED_JOB = "frappe.core.doctype.scheduled_job_type.scheduled_job_type.run_scheduled_job"
CONFIRMERS = frozenset({"2B Chief Accountant", "2B Chief Financial Officer"})  # L4 (provisional)
READERS = CONFIRMERS | {"2B Auditor"}
ADMIN_USERS = ("Administrator", "Guest")
STALE_HOURS = 1


class RunRefused(frappe.ValidationError):
	pass


class ProtectionLost(frappe.ValidationError):
	pass


def _conn() -> int:
	return frappe.db.sql("select connection_id()")[0][0]


def event(run, name, detail=None):
	frappe.db.sql(f"insert into `{EVENT}` (at, run, event, user, conn, detail) values (%s, %s, %s, %s, connection_id(), %s)",
	              (now_datetime(), run, name, frappe.session.user, json.dumps(detail, default=str) if detail is not None else None))


def events(run) -> list:
	return frappe.db.sql(f"select id, event, user, conn, at, detail from `{EVENT}` where run=%s order by id", run, as_dict=True)


def _last(run):
	r = frappe.db.sql(f"select event, user, conn from `{EVENT}` where run=%s order by id desc limit 1", run, as_dict=True)
	return r[0] if r else None


def _audit(action, run, comment):
	from twob_core.approvals.engine import log_event

	log_event(action, (RIV, run), comment=json.dumps(comment, default=str, sort_keys=True)[:1000])


# --------------------------------------------------------------------------- cause (RIV before_submit)


def source_starts(doc, method=None):
	"""before_submit / before_cancel of a stock document: it is the source of the reposts it creates."""
	if archive.enabled() and not frappe.flags.twob_g56_source:
		frappe.flags.twob_g56_source = (doc.doctype, doc.name, "Cancel" if method == "before_cancel" else "Submit")
		# posting shifts later stock rows at once, before any repost: their archive copies name this document
		frappe.db.sql("set @twob_run = %s", (f"{doc.doctype} {doc.name}"[:140],))
		frappe.db.after_rollback.add(_forget_source)


def source_ends(doc, method=None):
	src = frappe.flags.twob_g56_source
	if src and src[:2] == (doc.doctype, doc.name):
		_forget_source()


def _forget_source():
	frappe.flags.twob_g56_source = None
	frappe.db.sql("set @twob_run = null")


def record_cause(doc, method=None):
	"""Every RIV names its source and the person behind it; an RIV without one is refused."""
	if not archive.enabled():
		return
	fl, user = frappe.flags, frappe.session.user
	if fl.in_install or fl.in_patch or fl.in_migrate:
		cause = (doc.voucher_type or RIV, doc.voucher_no or doc.name, "Framework", user)
	elif fl.through_repost_item_valuation and doc.reposting_reference:
		cause = (RIV, doc.reposting_reference, "Part of", user)
	elif user not in ADMIN_USERS and fl.twob_g56_source:
		cause = (*fl.twob_g56_source, user)  # posted or cancelled by a named user
	elif user not in ADMIN_USERS:
		cause = (doc.voucher_type or RIV, doc.voucher_no or doc.name, "Created", user)  # by hand
	else:
		frappe.throw(_("A recalculation of stock value needs a source document and a named person."), RunRefused)
	frappe.db.sql(f"insert into `{CAUSE}` (at, repost, voucher_type, voucher_no, action, user) values (%s, %s, %s, %s, %s, %s)",
	              (now_datetime(), doc.name, *cause))


def has_cause(run) -> bool:
	return bool(frappe.db.sql(f"select 1 from `{CAUSE}` where repost=%s limit 1", run))


# --------------------------------------------------------------------------- preflight and commit guard


def _refusal(doc) -> str | None:
	if gaps := archive.protection_gaps():
		return _("the ledger archive is not protected: {0}").format(gaps[0])
	settings = frappe.db.get_value("Stock Reposting Settings", None,
	                               ["enable_parallel_reposting", "enable_separate_reposting_for_gl"], as_dict=True) or {}
	if settings.get("enable_parallel_reposting") or settings.get("enable_separate_reposting_for_gl"):
		return _("parallel or separate GL reposting is switched on (R3: off until tested)")
	if doc.get("recreate_stock_ledgers") or doc.get("recalculate_valuation_rate"):
		return _("recreating stock ledgers or recalculating valuation is not allowed for scheduled runs (R2)")
	if not has_cause(doc.name):
		return _("the recalculation has no recorded source")
	return None


def _mark(run):
	frappe.flags.twob_g56_run = run
	frappe.db.sql("set @twob_run = %s", (run,))


def _guard():
	"""before_commit of every transaction of a run."""
	if gaps := archive.protection_gaps():
		raise ProtectionLost(_("Ledger archive protection lost during the run; this part is rolled back: {0}").format(gaps[0]))
	frappe.db.after_commit.add(_rearm)


def _rearm():
	if frappe.flags.twob_g56_run:
		frappe.db.before_commit.add(_guard)


class RecordedRepost:
	"""Extends ERPNext's RepostItemValuation (hooks: extend_doctype_class). repost() calls these itself."""

	def set_status(self, status=None, write=True):
		if not (archive.enabled() and write and status in ("In Progress", "Completed")):
			return super().set_status(status, write)
		if status == "In Progress":
			if reason := _refusal(self):
				event(self.name, "Refused", {"reason": reason})
				frappe.db.commit()  # the refusal stays even though repost() rolls back
				frappe.throw(_("Stock value is not recalculated: {0}").format(reason), RunRefused)
			_mark(self.name)
			event(self.name, "Continued" if events(self.name) else "Started")
			frappe.db.before_commit.add(_guard)
			return super().set_status(status, write)
		super().set_status(status, write)
		event(self.name, "Completed", {"merged": [r.repost_item_valuation for r in self.get_item_reposts()[1:]
		                                          if r.get("repost_item_valuation")]})
		_mark(None)  # the commit that follows is still guarded once

	def log_error(self, title=None, message=None, **kw):
		if archive.enabled() and title == "Unable to repost item valuation" and frappe.flags.twob_g56_run == self.name:
			# called by repost() after its rollback: nothing of the failed part is in the database
			_mark(None)
			detail = {"stock_differs_from_gl": ledger_differences(self.name)}
			event(self.name, "Incomplete", detail)
			_audit("Ledger Run Incomplete", self.name, detail)
		return super().log_error(title, message, **kw)

	@frappe.whitelist(methods=["POST"])
	def restart_reposting(self):
		if archive.enabled() and frappe.flags.twob_g56_restart != self.name:
			frappe.throw(_("A failed recalculation is restarted only by the 2B two-person restart "
			               "(twob_core.ledger.runs.restart)."), frappe.PermissionError)
		return super().restart_reposting()


# --------------------------------------------------------------------------- D18 exception


def _in_repost_job() -> bool:
	"""Python only (R1): keeps Desk, REST and the plain console out; forgeable on the console."""
	job = getattr(frappe.local, "job", None)
	if not job or getattr(frappe.local, "request", None) or not frappe.flags.through_repost_item_valuation:
		return False
	method = job.get("method")
	if method == SCHEDULED_JOB:
		name = (job.get("kwargs") or {}).get("scheduled_job_type")
		method = frappe.db.get_value("Scheduled Job Type", name, "method") if name else None
	return method == REPOST_JOB


def ledger_row_allowed(doc, method) -> bool:
	"""All conditions of plan §3.2; any doubt refuses (D18 then refuses as before)."""
	if doc.doctype not in ROWS or method != "before_submit" or not archive.enabled():  # conditions 1, 2
		return False
	run = frappe.flags.twob_g56_run
	if not run or not _in_repost_job():  # condition 3
		return False
	riv = frappe.db.sql(f"select status, docstatus, company, recreate_stock_ledgers, recalculate_valuation_rate "
	                    f"from `tab{RIV}` where name=%s", run, as_dict=True)
	if not riv or riv[0].docstatus != 1 or riv[0].status != "In Progress":  # condition 4
		return False
	last = _last(run)
	if not last or last.event not in ACTIVE or last.conn != _conn():  # condition 5 (+ guard before each commit)
		return False
	if not has_cause(run):  # condition 6
		return False
	if doc.get("company") != riv[0].company:  # condition 7
		return False
	return not (riv[0].recreate_stock_ledgers or riv[0].recalculate_valuation_rate)  # condition 8


# --------------------------------------------------------------------------- restart (two persons)


def _company_of(run) -> str | None:
	return frappe.db.get_value(RIV, run, "company")


def _check_person(run, roles):
	from twob_core.company_scope import user_companies

	user = frappe.session.user
	company, companies = _company_of(run), user_companies(user)
	if user in ADMIN_USERS or not roles & set(frappe.get_roles(user)) or not company or (
			companies is not None and company not in companies):
		frappe.throw(_("Not permitted"), frappe.PermissionError)


@frappe.whitelist(methods=["POST"])
def restart(run: str, reason: str):
	"""Person 1 asks for the restart of a failed run with a reason; a different person 2 executes it."""
	if not archive.enabled():
		frappe.throw(_("The 2B ledger archive is not enabled on this site."))
	_check_person(run, CONFIRMERS)
	reason = (reason or "").strip()
	if len(reason) < 5:
		frappe.throw(_("A restart needs a reason."))
	status, docstatus = frappe.db.get_value(RIV, run, ["status", "docstatus"])
	if docstatus != 1 or status != "Failed":
		frappe.throw(_("Only a failed recalculation can be restarted."))
	user, last = frappe.session.user, _last(run)
	if last and last.event == "Restart asked":
		if last.user == user:
			frappe.throw(_("A second, different person must agree to the restart."), frappe.PermissionError)
		doc = frappe.get_doc(RIV, run)
		doc.flags.ignore_permissions = True
		frappe.flags.twob_g56_restart = run
		try:
			doc.restart_reposting()
		finally:
			frappe.flags.twob_g56_restart = None
		event(run, "Restarted", {"reason": reason, "asked_by": last.user})
		_audit("Ledger Run Restarted", run, {"reason": reason, "asked_by": last.user})
		return "Restarted"
	event(run, "Restart asked", {"reason": reason})
	_audit("Ledger Run Restart Requested", run, {"reason": reason})
	return "Restart asked"


@frappe.whitelist(methods=["POST"])
def bulk_restart_reposting(names):
	"""Replaces ERPNext's bulk restart (hooks: override_whitelisted_methods)."""
	if archive.enabled():
		frappe.throw(_("Failed recalculations are restarted one by one with the 2B two-person restart."), frappe.PermissionError)
	from erpnext.stock.doctype.repost_item_valuation.repost_item_valuation import bulk_restart_reposting as original

	return original(names)


@frappe.whitelist(methods=["POST"])
def execute_repost_item_valuation():
	"""Replaces ERPNext's 'start reposting now' (hooks): Administrator cannot force the repost job."""
	if archive.enabled() and frappe.session.user in ADMIN_USERS:
		frappe.throw(_("Administrator cannot start a recalculation of stock value."), frappe.PermissionError)
	from erpnext.stock.doctype.repost_item_valuation.repost_item_valuation import execute_repost_item_valuation as original

	return original()


# --------------------------------------------------------------------------- recovery and period closing


def settle():
	"""Hourly: a run whose RIV has made no progress for an hour while its last event is Started / Continued
	was killed (worker restart, timeout in the error handler): mark it Incomplete."""
	if not archive.enabled():
		return
	limit = add_to_date(now_datetime(), hours=-STALE_HOURS)
	for run, status in frappe.db.sql(f"""select e.run, r.status from `{EVENT}` e join `tab{RIV}` r on r.name = e.run
		where e.id = (select max(id) from `{EVENT}` x where x.run = e.run) and e.event in %s
		and r.status <> 'Completed' and r.modified < %s and e.at < %s""", (ACTIVE, limit, limit)):
		detail = {"status": status, "no_progress_since": str(limit), "stock_differs_from_gl": ledger_differences(run)}
		event(run, "Incomplete", detail)
		_audit("Ledger Run Incomplete", run, detail)
	frappe.db.commit()


def block_closing(doc, method=None):
	"""before_submit of Period Closing Voucher and Stock Closing Entry."""
	if not archive.enabled():
		return
	waiting = frappe.get_all(RIV, filters={"company": doc.company, "docstatus": 1,
	                                       "status": ("in", ("Queued", "In Progress", "Failed"))}, pluck="name", limit=5)
	if waiting:
		frappe.throw(_("A period cannot be closed while stock value recalculations of {0} wait, run or failed: {1}")
		             .format(doc.company, ", ".join(waiting)), RunRefused)


# --------------------------------------------------------------------------- report


def _vouchers(run) -> list:
	return frappe.db.sql(f"select distinct voucher_type, voucher_no from `{archive.ARCHIVE}` where run=%s and voucher_no is not null "
	                     "order by voucher_type, voucher_no", run)


def _stock_side(voucher_type, voucher_no) -> tuple[float, float]:
	sle = frappe.db.sql("select coalesce(sum(stock_value_difference),0) from `tabStock Ledger Entry` where voucher_type=%s "
	                    "and voucher_no=%s and is_cancelled=0", (voucher_type, voucher_no))[0][0]
	gl = frappe.db.sql("""select coalesce(sum(g.debit-g.credit),0) from `tabGL Entry` g join tabAccount a on a.name=g.account
		where g.voucher_type=%s and g.voucher_no=%s and g.is_cancelled=0 and a.account_type='Stock'""", (voucher_type, voucher_no))[0][0]
	return flt(sle, 2), flt(gl, 2)


def ledger_differences(run) -> list:
	"""Posted documents reached by the run whose stock ledger and stock GL do not agree."""
	out, reached = [], set(_vouchers(run))
	if frappe.db.exists(RIV, run):
		for r in frappe.get_doc(RIV, run).get_item_reposts():
			if r.get("item_code") and r.get("warehouse"):
				reached |= set(frappe.db.sql("""select distinct voucher_type, voucher_no from `tabStock Ledger Entry`
					where item_code=%s and warehouse=%s and is_cancelled=0 and posting_date >= %s""",
					(r.item_code, r.warehouse, r.posting_date)))
	for vt, vn in sorted(reached):
		if frappe.db.get_value(vt, vn, "docstatus") == 1:
			sle, gl = _stock_side(vt, vn)
			if abs(sle - gl) >= 0.01:
				out.append({"document": vn, "stock": sle, "gl": gl})
	return out


def build_report(run) -> dict:
	documents = []
	for vt, vn in _vouchers(run):
		copies = frappe.db.sql(f"""select src, op, count(*) n, count(distinct row_name) rows_ from `{archive.ARCHIVE}`
			where run=%s and voucher_type=%s and voucher_no=%s group by src, op order by src, op""", (run, vt, vn), as_dict=True)
		old = {}
		for name, raw in frappe.db.sql(f"""select row_name, old_row from `{archive.ARCHIVE}` where run=%s and voucher_type=%s
			and voucher_no=%s and src='GL Entry' and op='DELETE' order by id""", (run, vt, vn)):
			old.setdefault(name, json.loads(raw))  # a part done twice counts once
		new = frappe.db.sql("select account, debit, credit from `tabGL Entry` where voucher_type=%s and voucher_no=%s and is_cancelled=0",
		                    (vt, vn), as_dict=True)
		accounts = {}
		for row in old.values():
			accounts.setdefault(row["account"], [0, 0])[0] += flt(row["debit"]) - flt(row["credit"])
		for row in new if old else ():
			accounts.setdefault(row.account, [0, 0])[1] += flt(row.debit) - flt(row.credit)
		lines = [{"account": a, "old": flt(o, 2), "new": flt(n, 2), "difference": flt(n - o, 2)} for a, (o, n) in sorted(accounts.items())]
		documents.append({"document_type": vt, "document": vn, "copies": copies, "gl_rows_replaced": len(old), "lines": lines,
		                  "amounts_changed": any(abs(x["difference"]) >= 0.01 for x in lines)})
	return {
		"run": run, "company": _company_of(run), "status": frappe.db.get_value(RIV, run, "status"),
		"events": [{"event": e.event, "user": e.user, "at": str(e.at), "detail": json.loads(e.detail) if e.detail else None}
		           for e in events(run)],
		"causes": frappe.db.sql(f"select voucher_type, voucher_no, action, user, at from `{CAUSE}` where repost=%s order by id",
		                        run, as_dict=True),
		"documents": documents, "stock_differs_from_gl": ledger_differences(run),
	}


@frappe.whitelist()
def get_report(run: str):
	if not archive.enabled():
		frappe.throw(_("The 2B ledger archive is not enabled on this site."))
	_check_person(run, READERS)
	return build_report(run)
