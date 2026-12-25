"""The archive of replaced ledger rows: tables, triggers, seal and verification.

- BEFORE DELETE / BEFORE UPDATE triggers copy the old row in the transaction that replaces it. If the
  copy fails, the change fails; if the change is rolled back, the copy goes too.
- Every own table is insert-only: triggers refuse UPDATE and DELETE.
- Each row carries the SHA-256 of its text. `seal` links the new rows to the previous seal and writes
  the result into the 2B audit trail, which is chained itself.
Limit: whoever owns the database can drop the triggers or empty a table. `verify` reports it."""

import hashlib
import json

import frappe
from frappe import _

PROOF_SITE = "ui-run1.localhost"
LEDGERS = ("GL Entry", "Payment Ledger Entry", "Advance Payment Ledger Entry", "Stock Ledger Entry")
# the hourly renaming and list-view bookkeeping change these; they carry no accounting content
IGNORED = {"name", "modified", "modified_by", "to_rename", "idx", "_user_tags", "_comments", "_assign", "_liked_by"}
REFUSAL = "SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'The 2B ledger archive is never changed or deleted'"

_ID = "id bigint unsigned not null auto_increment primary key"
_AT = "at datetime(6) not null default now(6)"
TABLES = {
	"twob_ledger_archive": f"""{_ID}, src varchar(60) not null, op varchar(10) not null, row_name varchar(140) not null,
		voucher_type varchar(140), voucher_no varchar(140), company varchar(140), run varchar(140), taken_at varchar(30) not null,
		db_user varchar(140) not null, conn bigint not null, old_row longtext not null, new_row longtext,
		row_hash char(64) not null, key voucher (voucher_no), key run (run)""",
	"twob_ledger_seal": f"{_ID}, {_AT}, rows_sealed int not null, prev_hash char(64) not null, seal_hash char(64) not null",
	"twob_ledger_seal_row": "archive_id bigint unsigned not null primary key, seal_id bigint unsigned not null, key seal (seal_id)",
	"twob_ledger_cause": f"""{_ID}, {_AT}, repost varchar(140) not null, voucher_type varchar(140), voucher_no varchar(140),
		action varchar(20), user varchar(140), reason text, key repost (repost)""",
	"twob_ledger_event": f"{_ID}, {_AT}, run varchar(140) not null, event varchar(20) not null, user varchar(140), detail longtext, key run (run)",
	"twob_late_entry": f"""{_ID}, {_AT}, voucher_type varchar(140) not null, voucher_no varchar(140) not null, action varchar(20) not null,
		user varchar(140) not null, reason text, fingerprint char(64) not null, key voucher (voucher_no)""",
}
_HASH = "sha2(concat_ws('\\n', {0}), 256)"
_PARTS = ("src", "op", "row_name", "coalesce(run,'')", "taken_at", "old_row", "coalesce(new_row,'')")


def before_install():
	if frappe.local.site != PROOF_SITE:
		frappe.throw(_("The G56 proof may be installed on {0} only.").format(PROOF_SITE))


# --------------------------------------------------------------------------- triggers


def _columns(doctype) -> list[str]:
	return [r[0] for r in frappe.db.sql(
		"select column_name from information_schema.columns where table_schema = database() and table_name = %s "
		"order by ordinal_position", f"tab{doctype}")]


def _json(alias, columns) -> str:
	return "json_object(" + ", ".join(f"'{c}', {alias}.`{c}`" for c in columns) + ")"


def _copy(doctype, op, columns) -> str:
	new = _json("new", columns) if op == "UPDATE" else "null"
	values = ("v_src", "v_op", "v_name", "coalesce(@twob_run,'')", "v_at", "v_old", "coalesce(v_new,'')")
	insert = f"""insert into twob_ledger_archive
	(src, op, row_name, voucher_type, voucher_no, company, run, taken_at, db_user, conn, old_row, new_row, row_hash)
	values (v_src, v_op, v_name, old.voucher_type, old.voucher_no, old.company, @twob_run, v_at, user(), connection_id(),
	v_old, v_new, {_HASH.format(", ".join(values))});"""
	body = f"""begin
	declare v_src varchar(60) default '{doctype}'; declare v_op varchar(10) default '{op}';
	declare v_name varchar(140) default old.name; declare v_at varchar(30) default cast(now(6) as char);
	declare v_old longtext; declare v_new longtext;
	{{0}}set v_old = {_json("old", columns)}; set v_new = {new};
	{insert}{{1}}
end"""
	if op == "DELETE":
		return body.format("", "")
	# ERPNext inserts a stock row empty and values it in the same step: there is no old value to keep yet
	first = ("(old.stock_value = 0 and old.stock_value_difference = 0 "
	         "and old.stock_queue is null and old.is_cancelled = new.is_cancelled and old.actual_qty = new.actual_qty)"
	         if doctype == "Stock Ledger Entry" else "false")
	same = " and ".join(f"binary old.`{c}` <=> binary new.`{c}`" for c in columns if c not in IGNORED)
	return body.format(f"if not ({first} or ({same})) then\n\t", "\n\tend if;")


def wanted_triggers() -> dict:
	out = {}
	for dt in LEDGERS:
		cols = _columns(dt)
		for op in ("UPDATE", "DELETE"):
			out[f"twob_{frappe.scrub(dt)}_{op.lower()}"] = (f"tab{dt}", op, _copy(dt, op, cols))
	for t in TABLES:
		for op in ("UPDATE", "DELETE"):
			out[f"{t}_no_{op.lower()}"] = (t, op, REFUSAL)
	return out


def _installed() -> dict:
	return {r[0]: r[1:] for r in frappe.db.sql(
		"select trigger_name, event_object_table, event_manipulation, action_statement, action_timing, definer "
		"from information_schema.triggers where trigger_schema = database()")}


def protection_gaps() -> list[str]:
	have, me, gaps = _installed(), frappe.db.sql("select current_user()")[0][0], []
	for name, want in wanted_triggers().items():
		got = have.get(name)
		if not got or got[:3] != want or got[3] != "BEFORE":
			gaps.append(f"trigger {name} is missing or different")
		elif got[4] != me:  # after a restore the old owner may not exist: every write would fail
			gaps.append(f"trigger {name} belongs to {got[4]}")
	return gaps


def protect():
	"""After install and every migrate. Never drops or empties a table."""
	if frappe.local.site != PROOF_SITE:
		return
	for t, spec in TABLES.items():
		frappe.db.sql_ddl(f"create table if not exists `{t}` ({spec}) engine=InnoDB default charset=utf8mb4 collate=utf8mb4_unicode_ci")
	have, me = _installed(), frappe.db.sql("select current_user()")[0][0]
	for name, want in wanted_triggers().items():
		if have.get(name) != (*want, "BEFORE", me):
			table, op, body = want
			frappe.db.sql_ddl(f"create or replace trigger `{name}` before {op} on `{table}` for each row {body}")


def unprotect():
	"""Before uninstalling: only the triggers on ERPNext's tables go. The archive stays."""
	for name, (table, _op, _body) in wanted_triggers().items():
		if table not in TABLES:
			frappe.db.sql_ddl(f"drop trigger if exists `{name}`")


# --------------------------------------------------------------------------- seal and check


def _seal_hash(prev, hashes) -> str:
	return hashlib.sha256((prev + "".join(hashes)).encode()).hexdigest()


def seal(run=None) -> int:
	"""Seal every committed row that has no seal yet. Returns the number of rows."""
	from twob_core.approvals.engine import log_event

	last = frappe.db.sql("select seal_hash from twob_ledger_seal order by id desc limit 1 for update")
	rows = frappe.db.sql("""select a.id, a.row_hash from twob_ledger_archive a
		left join twob_ledger_seal_row s on s.archive_id = a.id where s.archive_id is null order by a.id""")
	if not rows:
		return 0
	prev = last[0][0] if last else "0" * 64
	digest = _seal_hash(prev, [r[1] for r in rows])
	frappe.db.sql("insert into twob_ledger_seal (rows_sealed, prev_hash, seal_hash) values (%s, %s, %s)", (len(rows), prev, digest))
	seal_id = frappe.db.sql("select last_insert_id()")[0][0]
	for i in range(0, len(rows), 1000):
		part = rows[i:i + 1000]
		frappe.db.sql("insert into twob_ledger_seal_row values " + ", ".join(["(%s, %s)"] * len(part)),
		              [v for r in part for v in (r[0], seal_id)])
	log_event("System Posting", ("Repost Item Valuation", run or "-"), user="Administrator", doc_hash=digest,
	          comment=f"G56 ledger archive seal {seal_id}: {len(rows)} rows")
	return len(rows)


def verify() -> dict:
	problems = protection_gaps()
	problems += [f"archive row {r[0]}: content changed" for r in frappe.db.sql(
		f"select id from twob_ledger_archive where row_hash <> {_HASH.format(', '.join(_PARTS))}")]
	prev, sealed = "0" * 64, {}
	for seal_id, h, archive_id in frappe.db.sql(
		"select s.seal_id, a.row_hash, s.archive_id from twob_ledger_seal_row s left join twob_ledger_archive a on a.id = s.archive_id "
		"order by s.archive_id"):
		if h is None:
			problems.append(f"archive row {archive_id}: missing")
		sealed.setdefault(seal_id, []).append(h or "")
	anchors = set(frappe.db.sql_list("select doc_hash from `tabTwoB Approval Log` where comment like 'G56 ledger archive seal %%'"))
	known = set()
	for s in frappe.db.sql("select * from twob_ledger_seal order by id", as_dict=True):
		known.add(s.seal_hash)
		if s.prev_hash != prev or _seal_hash(prev, sealed.get(s.id, [])) != s.seal_hash or len(sealed.get(s.id, [])) != s.rows_sealed:
			problems.append(f"seal {s.id}: broken")
		if s.seal_hash not in anchors:
			problems.append(f"seal {s.id}: not in the audit trail")
		prev = s.seal_hash
	problems += [f"a seal of the audit trail is missing: {h[:12]}" for h in sorted(anchors - known)]
	rows = frappe.db.sql("select count(*) from twob_ledger_archive")[0][0]
	return {"ok": not problems, "rows": rows, "unsealed": rows - sum(map(len, sealed.values())), "problems": problems}


def daily_verify():
	res = verify()
	if not res["ok"]:
		frappe.log_error(title="G56 ledger archive integrity failure", message=json.dumps(res, indent=1))
