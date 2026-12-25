"""One run per Repost Item Valuation: state, report, recovery and confirmation."""

import json

import frappe
from frappe import _
from frappe.utils import add_to_date, flt, now_datetime

from twob_ledger import archive

READERS = {"2B Chief Accountant", "2B Chief Financial Officer", "2B Auditor"}
CONFIRMERS = {"2B Chief Accountant", "2B Chief Financial Officer"}


def event(run, name, detail=None):
	frappe.db.sql("insert into twob_ledger_event (at, run, event, user, detail) values (%s, %s, %s, %s, %s)",
	              (now_datetime(), run, name, frappe.session.user, json.dumps(detail, default=str) if detail is not None else None))


def events(run) -> list:
	return frappe.db.sql("select event, user, at, detail from twob_ledger_event where run=%s order by id", run, as_dict=True)


# D18 refuses every business document written by Administrator. ERPNext's scheduler runs reposts as
# Administrator, so a repost that has to rewrite GL rows stops half way: stock changed, GL not. D18 lists
# the repost itself as technical but not the rows it writes. The proof adds exactly these, and only while
# a recorded run is in progress. `twob_core` is not changed; whether D18 gets this exception is decision L9.
_LEDGER_ROWS = {*archive.LEDGERS}


def _allow_ledger_rows_of_a_run():
	from twob_core import admin_policy

	if getattr(admin_policy.is_business_doctype, "twob_ledger", False):
		return
	original = admin_policy.is_business_doctype

	def is_business_doctype(doctype):
		if doctype in _LEDGER_ROWS and frappe.flags.twob_ledger_run and frappe.flags.through_repost_item_valuation:
			return False
		return original(doctype)

	is_business_doctype.twob_ledger = True
	admin_policy.is_business_doctype = is_business_doctype


def _mark(run):
	frappe.flags.twob_ledger_run = run
	frappe.db.sql("set @twob_run = %s", run)


class RecordedRepost:
	"""In front of ERPNext's RepostItemValuation. `repost()` calls these methods itself."""

	def set_status(self, status=None, write=True):
		if status == "In Progress" and write:
			if gaps := archive.protection_gaps():
				frappe.throw(_("Stock value is not recalculated while the ledger archive is not protected: {0}").format(gaps[0]))
			_allow_ledger_rows_of_a_run()
			_mark(self.name)
			event(self.name, "Continued" if events(self.name) else "Started")
		super().set_status(status, write)
		if status == "Completed" and write:
			event(self.name, "Completed", {"merged": [r.repost_item_valuation for r in self.get_item_reposts()[1:]]})
			_mark(None)
			frappe.db.after_commit.add(lambda: _seal(self.name))

	def log_error(self, title=None, message=None, **kw):
		if title == "Unable to repost item valuation":  # called after the rollback of the failed part
			event(self.name, "Incomplete", {"stock_differs_from_gl": ledger_differences(self.name)})
			_mark(None)
		return super().log_error(title, message, **kw)


@frappe.whitelist(methods=["POST"])
def restart(run: str, reason: str):
	"""A failed run starts again after two different persons asked for it."""
	_may_read(run)
	user, done = frappe.session.user, events(run)
	if user == "Administrator" or not CONFIRMERS & set(frappe.get_roles()):
		frappe.throw(_("You cannot restart this run."), frappe.PermissionError)
	if done[-1].event == "Restart asked" and done[-1].user != user:
		doc = frappe.get_doc("Repost Item Valuation", run)
		doc.flags.ignore_permissions = True
		doc.restart_reposting()
		event(run, "Restarted", {"reason": reason})
		return "Restarted"
	if done[-1].event != "Incomplete":
		frappe.throw(_("Only an incomplete run can be restarted, and a second person must agree."))
	event(run, "Restart asked", {"reason": reason})
	return "Restart asked"


def _seal(run=None):
	try:
		archive.seal(run)
		frappe.db.commit()
	except Exception:
		frappe.db.rollback()  # the hourly job tries again
		frappe.log_error(title="G56 ledger archive: seal failed")
		frappe.db.commit()


def settle():
	"""Hourly: seal what is left and name the runs that were killed or stay failed."""
	for run, status in frappe.db.sql("""select e.run, r.status from twob_ledger_event e join `tabRepost Item Valuation` r on r.name = e.run
		where e.id = (select max(id) from twob_ledger_event x where x.run = e.run) and e.event in ('Started', 'Continued')
		and r.status <> 'Completed' and e.at < %s""", add_to_date(now_datetime(), hours=-1)):
		event(run, "Incomplete", {"status": status, "stock_differs_from_gl": ledger_differences(run)})
	_seal()


# --------------------------------------------------------------------------- report


def _vouchers(run) -> list:
	return frappe.db.sql("select distinct voucher_type, voucher_no from twob_ledger_archive where run=%s order by voucher_type, voucher_no", run)


def _stock_side(voucher_type, voucher_no) -> tuple[float, float]:
	sle = frappe.db.sql("select coalesce(sum(stock_value_difference),0) from `tabStock Ledger Entry` where voucher_type=%s and voucher_no=%s "
	                    "and is_cancelled=0", (voucher_type, voucher_no))[0][0]
	gl = frappe.db.sql("""select coalesce(sum(g.debit-g.credit),0) from `tabGL Entry` g join tabAccount a on a.name=g.account
		where g.voucher_type=%s and g.voucher_no=%s and g.is_cancelled=0 and a.account_type='Stock'""", (voucher_type, voucher_no))[0][0]
	return flt(sle, 2), flt(gl, 2)


def ledger_differences(run) -> list:
	"""Documents reached by the run whose stock ledger and GL do not agree. Looks at every later movement of
	its items, not only at archived rows: an earlier run may have changed the stock rows and then failed."""
	out, reached = [], set(_vouchers(run))
	if frappe.db.exists("Repost Item Valuation", run):
		for r in frappe.get_doc("Repost Item Valuation", run).get_item_reposts():
			reached |= set(frappe.db.sql("""select distinct voucher_type, voucher_no from `tabStock Ledger Entry`
				where item_code=%s and warehouse=%s and is_cancelled=0 and posting_date >= %s""", (r.item_code, r.warehouse, r.posting_date)))
	for vt, vn in sorted(reached):
		if frappe.db.get_value(vt, vn, "docstatus") == 1:
			sle, gl = _stock_side(vt, vn)
			if abs(sle - gl) >= 0.01:
				out.append({"document": vn, "stock": sle, "gl": gl})
	return out


def build_report(run) -> dict:
	from twob_core.approvals.engine import doc_amounts, fingerprint, latest_request

	started = frappe.db.sql("select min(at) from twob_ledger_event where run=%s", run)[0][0]
	documents = []
	for vt, vn in _vouchers(run):
		# rows that existed before the run: a part done twice after a crash must not count twice
		old = {}
		for name, raw in frappe.db.sql("""select row_name, old_row from twob_ledger_archive where run=%s and voucher_type=%s and voucher_no=%s
			and src='GL Entry' and op='DELETE' order by id""", (run, vt, vn)):
			row = json.loads(raw)
			if str(row["creation"]) < str(started):
				old.setdefault(name, row)
		new = frappe.db.sql("select account, debit, credit, creation from `tabGL Entry` where voucher_type=%s and voucher_no=%s and is_cancelled=0",
		                    (vt, vn), as_dict=True)
		accounts = {}
		for row in old.values():
			accounts.setdefault(row["account"], [0, 0])[0] += flt(row["debit"]) - flt(row["credit"])
		for row in new if old else ():
			accounts.setdefault(row.account, [0, 0])[1] += flt(row.debit) - flt(row.credit)
		lines = [{"account": a, "old": flt(o, 2), "new": flt(n, 2), "difference": flt(n - o, 2)} for a, (o, n) in sorted(accounts.items())]
		doc, req = frappe.get_doc(vt, vn), latest_request(vt, vn, "Submit")
		documents.append({
			"document_type": vt, "document": vn, "gl_rows_replaced": len(old), "lines": lines,
			"amounts_changed": any(abs(x["difference"]) >= 0.01 for x in lines),
			"approved_amount": req.base_amount if req and req.get("base_amount") else (req.amount if req else None),
			"amount_now": doc_amounts(doc)[1],
			"matches_approval": (fingerprint(doc) == req.doc_hash) if req and req.posted_on else None,
		})
	merged = [m for e in events(run) if e.event == "Completed" for m in json.loads(e.detail)["merged"]]
	return {
		"run": run, "company": frappe.db.get_value("Repost Item Valuation", run, "company"),
		"events": [{"event": e.event, "user": e.user, "at": str(e.at)} for e in events(run)],
		"causes": frappe.db.sql("select repost, voucher_type, voucher_no, action, user, reason from twob_ledger_cause where repost in %s order by id",
		                        ([run, *merged],), as_dict=True),
		"documents": documents, "stock_differs_from_gl": ledger_differences(run),
	}


def main_run(run) -> str:
	"""ERPNext may finish a repost inside another one; the run is recorded there."""
	for other, detail in frappe.db.sql("select run, detail from twob_ledger_event where event='Completed' and detail like %s order by id desc", f'%"{run}"%'):
		if run in json.loads(detail)["merged"]:
			return other
	return run


def _may_read(run):
	from twob_core.company_scope import user_companies

	company = frappe.db.get_value("Repost Item Valuation", run, "company")
	companies = user_companies(frappe.session.user)
	if not READERS & set(frappe.get_roles()) or not company or (companies is not None and company not in companies):
		frappe.throw(_("Not permitted"), frappe.PermissionError)


@frappe.whitelist()
def get_report(run: str):
	run = main_run(run)
	_may_read(run)
	return build_report(run)


@frappe.whitelist(methods=["POST"])
def confirm(run: str, comment: str):
	"""A changed ledger is confirmed by a person who did not cause the change."""
	run = main_run(run)
	_may_read(run)
	user, state = frappe.session.user, build_report(run)
	if user == "Administrator" or not CONFIRMERS & set(frappe.get_roles()) or user in {c.user for c in state["causes"]}:
		frappe.throw(_("You cannot confirm this run."), frappe.PermissionError)
	if state["events"][-1]["event"] != "Completed" or state["stock_differs_from_gl"]:
		frappe.throw(_("Only a completed run without differences can be confirmed."))
	event(run, "Confirmed", {"comment": comment})
