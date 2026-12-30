"""G56 M1-A': an unchangeable copy of every ledger row that is deleted or changed.

ERPNext rewrites posted ledger rows during a stock repost: GL, payment and advance payment rows are
removed by SQL DELETE (erpnext/accounts/utils.py `_delete_*_entries`), stock rows are changed by SQL
UPDATE (erpnext/stock/stock_ledger.py `update_sle_valuation_fields`). No document hook sees either.

How the copy is enforced (database, not Python):
- a BEFORE DELETE and a BEFORE UPDATE trigger on each of the four ledger tables write the full old row
  (and for UPDATE the new row) into `twob_g56_archive`, in the statement that changes it. If the copy
  fails, the statement fails; if the transaction is rolled back, the copy goes with it;
- the archive, seal and seal-row tables refuse UPDATE and DELETE (triggers);
- every archive row carries a SHA-256 of what is stored; `seal` chains the committed rows to the
  previous seal and anchors the result in the 2B audit trail (action "Ledger Archive Sealed");
- `protection_gaps` compares every trigger with what it must be (table, event, timing, body, owner).
  Any difference, and any error while checking, is a gap. Nothing here reports "protected" on doubt.

Scope of M1-A': copy, check, seal, verify. No right is given to anyone here. Since M1-B' (ledger/runs.py,
D47) a recorded repost run may write its new GL rows; any other repost still fails under D18 (its deletions
are copied and rolled back with it).
The run identifier column is filled from the session variable @twob_run, which ledger/runs.py (M1-B')
sets for a recorded repost run; its run registry tables are protected here like the archive.

Activation: only on sites whose site_config has `twob_g56_archive: 1`. Elsewhere every function is a
no-op and `protection_gaps` says the archive is not enabled. Rollout to more sites is a separate,
permitted step (plan M3, M5).

Limit: whoever holds the database owner's credentials can drop a trigger or empty a table. That is
detected (gaps, verify, A5 DDL log), not prevented (decisions R1 / L6, gap G35).
"""

import hashlib
import json

import frappe
from frappe import _

SETTING = "twob_g56_archive"
# g56-m4-1 (D50, M4-2 option a): a stock row UPDATE keeps the full old row only; the new state is the
# next copy of the same row or the live row. Copies made by g56-m1a-1 keep their new row as stored.
TRIGGER_VERSION = "g56-m4-1"
# ledgers whose UPDATE copy stores the full old row only (M4: 97 % of the archive were stock UPDATE
# copies of about 4 KB each, old and new)
OLD_ROW_ONLY = frozenset({"Stock Ledger Entry"})
LEDGERS = ("GL Entry", "Payment Ledger Entry", "Advance Payment Ledger Entry", "Stock Ledger Entry")
# bookkeeping columns that ERPNext / Frappe change without accounting meaning (hourly renaming job,
# list view); an UPDATE that changes only these is not copied
IGNORED = frozenset({"name", "modified", "modified_by", "to_rename", "idx", "_user_tags", "_comments", "_assign",
                     "_liked_by"})
# the columns ERPNext reads the voucher and company from; NULL if a ledger lacks one
REFERENCE = ("voucher_type", "voucher_no", "company")

ARCHIVE, SEAL, SEAL_ROW = "twob_g56_archive", "twob_g56_seal", "twob_g56_seal_row"
# M1-B' run registry (ledger/runs.py): append-only like the archive
RUN_EVENT, CAUSE = "twob_g56_run_event", "twob_g56_cause"
# M4-2 (b), D51: tables stored compressed (InnoDB ROW_FORMAT=COMPRESSED, measured on MariaDB 11.8)
COMPRESSED = {ARCHIVE: "row_format=compressed key_block_size=8"}
REFUSAL = "SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'The 2B ledger archive is never changed or deleted'"
TABLES = {
	ARCHIVE: """id bigint unsigned not null auto_increment primary key, src varchar(60) not null, op varchar(10) not null,
		row_name varchar(140) not null, voucher_type varchar(140), voucher_no varchar(140), company varchar(140),
		run varchar(140), taken_at varchar(30) not null, db_user varchar(280) not null, conn bigint unsigned not null,
		trg_version varchar(20) not null, old_row longtext not null, new_row longtext, row_hash char(64) not null,
		key voucher (voucher_type, voucher_no), key company (company), key run (run)""",
	SEAL: """id bigint unsigned not null auto_increment primary key, at datetime(6) not null default now(6),
		first_id bigint unsigned not null, last_id bigint unsigned not null, rows_sealed int not null,
		prev_hash char(64) not null, seal_hash char(64) not null, unique key seal_hash (seal_hash)""",
	# the primary key makes it impossible to seal a row twice
	SEAL_ROW: "archive_id bigint unsigned not null primary key, seal_id bigint unsigned not null, key seal (seal_id)",
	RUN_EVENT: """id bigint unsigned not null auto_increment primary key, at datetime(6) not null, run varchar(140) not null,
		event varchar(30) not null, user varchar(140) not null, conn bigint unsigned not null, detail longtext,
		key run (run, id)""",
	CAUSE: """id bigint unsigned not null auto_increment primary key, at datetime(6) not null, repost varchar(140) not null,
		voucher_type varchar(140), voucher_no varchar(140), action varchar(30) not null, user varchar(140) not null,
		key repost (repost)""",
}
GENESIS = "0" * 64
# what the row hash covers: every stored column except id and the hash itself
HASHED = ("src", "op", "row_name", "voucher_type", "voucher_no", "company", "run", "taken_at", "db_user", "conn",
          "trg_version", "old_row", "new_row")
SEALED_ACTION, DAMAGED_ACTION = "Ledger Archive Sealed", "Ledger Archive Damaged"
AUDIT_REF = "TwoB Ledger Archive"


def enabled() -> bool:
	return bool(frappe.conf.get(SETTING))


def _row_hash_sql(values) -> str:
	return "sha2(concat_ws('\\n', " + ", ".join(f"coalesce({v}, '')" for v in values) + "), 256)"


# --------------------------------------------------------------------------- trigger text


def _columns(doctype) -> list[str]:
	return frappe.db.sql_list(
		"select column_name from information_schema.columns where table_schema = database() and table_name = %s "
		"order by ordinal_position", f"tab{doctype}")


def _json(alias, columns) -> str:
	return "json_object(" + ", ".join(f"'{c}', {alias}.`{c}`" for c in columns) + ")"


def _copy_trigger(doctype, op, columns) -> str:
	"""Body of the BEFORE <op> trigger of one ledger. Generated from the real columns at every protect,
	so a column added by an update is covered, and one not covered shows as a gap."""
	ref = {c: (f"old.`{c}`" if c in columns else "null") for c in REFERENCE}
	new = _json("new", columns) if op == "UPDATE" and doctype not in OLD_ROW_ONLY else "null"
	values = ("v_src", "v_op", "v_name", ref["voucher_type"], ref["voucher_no"], ref["company"], "@twob_run", "v_at",
	          "v_user", "v_conn", "v_version", "v_old", "v_new")
	body = f"""begin
	declare v_src varchar(60) default '{doctype}'; declare v_op varchar(10) default '{op}';
	declare v_version varchar(20) default '{TRIGGER_VERSION}'; declare v_name varchar(140) default old.name;
	declare v_at varchar(30) default cast(now(6) as char); declare v_user varchar(280) default user();
	declare v_conn bigint unsigned default connection_id(); declare v_old longtext; declare v_new longtext;
	{{0}}set v_old = {_json("old", columns)}; set v_new = {new};
	insert into `{ARCHIVE}` (src, op, row_name, voucher_type, voucher_no, company, run, taken_at, db_user, conn,
		trg_version, old_row, new_row, row_hash)
	values (v_src, v_op, v_name, {ref["voucher_type"]}, {ref["voucher_no"]}, {ref["company"]}, @twob_run, v_at,
		v_user, v_conn, v_version, v_old, v_new, {_row_hash_sql(values)});{{1}}
end"""
	if op == "DELETE":
		return body.format("", "")
	# ERPNext inserts a stock row with empty values and values it right after in the same posting:
	# there is no earlier value to keep yet
	first = ("(old.stock_value = 0 and old.stock_value_difference = 0 and old.stock_queue is null "
	         "and old.is_cancelled = new.is_cancelled and old.actual_qty = new.actual_qty)"
	         if doctype == "Stock Ledger Entry" else "false")
	# compared as bytes: a collation would call 'A' and 'a' equal
	same = " and ".join(f"binary old.`{c}` <=> binary new.`{c}`" for c in columns if c not in IGNORED) or "true"
	return body.format(f"if not ({first} or ({same})) then\n\t", "\n\tend if;")


def trigger_name(doctype, op) -> str:
	# twob_g56_*: distinct from the proof app (twob_<ledger>_update / _delete, twob_ledger_*_no_*)
	return f"twob_g56_{frappe.scrub(doctype)}_{op.lower()}"


def wanted_triggers() -> dict:
	"""name -> (table, event, body)."""
	out = {}
	for dt in LEDGERS:
		cols = _columns(dt)
		if not cols:
			continue  # reported as a gap by protection_gaps
		for op in ("UPDATE", "DELETE"):
			out[trigger_name(dt, op)] = (f"tab{dt}", op, _copy_trigger(dt, op, cols))
	for t in TABLES:
		for op in ("UPDATE", "DELETE"):
			out[f"{t}_no_{op.lower()}"] = (t, op, REFUSAL)
	return out


def _installed() -> dict:
	return {r[0]: r[1:] for r in frappe.db.sql(
		"select trigger_name, event_object_table, event_manipulation, action_statement, action_timing, definer "
		"from information_schema.triggers where trigger_schema = database() and trigger_name like 'twob\\_g56\\_%%'")}


def _me() -> str:
	return frappe.db.sql("select current_user()")[0][0]


# --------------------------------------------------------------------------- protection


def protection_gaps() -> list[str]:
	"""Every way in which the copy is not enforced. Empty only if all is in place. Never raises: an
	error while checking is itself a gap."""
	if not enabled():
		return [f"the G56 ledger archive is not enabled on this site ({SETTING})"]
	try:
		gaps = []
		tables = set(frappe.db.sql_list(
			"select table_name from information_schema.tables where table_schema = database() and table_name in %s",
			[tuple(TABLES)]))
		gaps += [f"table {t} is missing" for t in TABLES if t not in tables]
		gaps += [f"ledger table of {dt} is missing" for dt in LEDGERS if not _columns(dt)]
		have, me, want = _installed(), _me(), wanted_triggers()
		for name, (table, op, body) in want.items():
			got = have.get(name)
			if not got:
				gaps.append(f"trigger {name} is missing")
			elif got[:3] != (table, op, body) or got[3] != "BEFORE":
				gaps.append(f"trigger {name} is different from what it must be (changed, or a column is not covered)")
			elif got[4] != me:
				# after a restore under another database user the old owner may not exist: every change
				# of the ledger would then fail (error 1449)
				gaps.append(f"trigger {name} belongs to {got[4]}, not to {me}")
		gaps += [f"unknown trigger {n} in the G56 namespace" for n in have if n not in want]
		return gaps
	except Exception as e:  # noqa: BLE001 - a check that cannot run is a gap, never a pass
		return [f"the protection check failed: {type(e).__name__}: {e}"[:500]]


def compress():
	"""M4-2 (b), D51: the archive table is stored compressed (M4: 3.18 -> 1.46 MB per 1,000 rows). An
	existing table in another row format is rebuilt once. The rebuild keeps every row and hash as it is,
	fires no trigger, and holds the table while it runs (M4: 13.9 s for 310,723 rows), so ledger UPDATE and
	DELETE wait meanwhile: it runs from protect(), that is in install and migrate. Storage only: a table
	that is not compressed is not a protection gap."""
	for t, options in COMPRESSED.items():
		fmt = frappe.db.sql("select row_format from information_schema.tables where table_schema = database() "
		                    "and table_name = %s", t)
		if fmt and fmt[0][0] != "Compressed":
			frappe.db.sql_ddl(f"alter table `{t}` {options}")


def protect():
	"""After install and every migrate (hooks). Creates what is missing, replaces a trigger that differs
	or has another owner. Never drops or empties a table, never touches a ledger row."""
	if not enabled():
		return
	for t, spec in TABLES.items():
		frappe.db.sql_ddl(f"create table if not exists `{t}` ({spec}) engine=InnoDB default charset=utf8mb4 "
		                  f"collate=utf8mb4_unicode_ci {COMPRESSED.get(t, '')}")
	compress()
	have, me = _installed(), _me()
	for name, (table, op, body) in wanted_triggers().items():
		if have.get(name) != (table, op, body, "BEFORE", me):
			frappe.db.sql_ddl(f"create or replace trigger `{name}` before {op} on `{table}` for each row {body}")
	gaps = protection_gaps()
	if gaps:
		frappe.throw(_("G56 ledger archive: protection incomplete after protect: {0}").format("; ".join(gaps)))


def unprotect():
	"""Emergency only (plan §13): removes the copy triggers on ERPNext's four tables, so ledger changes
	no longer depend on the archive. The archive, its seals and their own refusal triggers stay. Not
	hooked anywhere and not whitelisted; the drop is recorded by the database audit (A5, QUERY_DDL)
	and reported by protection_gaps."""
	for dt in LEDGERS:
		for op in ("UPDATE", "DELETE"):
			frappe.db.sql_ddl(f"drop trigger if exists `{trigger_name(dt, op)}`")


# --------------------------------------------------------------------------- seal and verify


def _seal_hash(prev, hashes) -> str:
	return hashlib.sha256((prev + "".join(hashes)).encode()).hexdigest()


def _bad_rows(where="", values=()) -> list[int]:
	return frappe.db.sql_list(
		f"select a.id from `{ARCHIVE}` a where a.row_hash <> {_row_hash_sql(['a.' + c for c in HASHED])} {where}", values)


def seal() -> dict:
	"""Seal every committed archive row that has no seal yet; anchor the seal in the audit trail.
	Commits the caller's transaction first (it is meant to run as a job of its own).
	Safe to run again and in parallel: one sealer at a time (named lock), a row can be sealed only once
	(primary key), and a run with nothing new writes nothing. Rows whose content no longer matches
	their hash are never sealed (that would bless a change); the damage is recorded instead."""
	if not enabled():
		return {"sealed": 0, "skipped": "not enabled"}
	# a job of its own: end the caller's transaction, so that what follows reads after the lock (a
	# snapshot taken earlier would not see the rows another sealer committed meanwhile)
	frappe.db.commit()
	if frappe.db.sql("select get_lock('twob_g56_seal', 60)")[0][0] != 1:
		return {"sealed": 0, "skipped": "another seal is running"}
	try:
		rows = frappe.db.sql(f"""select a.id, a.row_hash from `{ARCHIVE}` a left join `{SEAL_ROW}` s on s.archive_id = a.id
			where s.archive_id is null order by a.id""")
		if not rows:
			return {"sealed": 0}
		bad = _bad_rows("and a.id between %s and %s and not exists (select 1 from `{0}` s where s.archive_id = a.id)"
		                .format(SEAL_ROW), (rows[0][0], rows[-1][0]))
		if bad:
			record_damage([f"archive row {i}: content changed before it was sealed" for i in bad[:20]])
			return {"sealed": 0, "refused": f"{len(bad)} unsealed rows do not match their hash"}
		last = frappe.db.sql(f"select seal_hash from `{SEAL}` order by id desc limit 1")
		prev = last[0][0] if last else GENESIS
		digest = _seal_hash(prev, [r[1] for r in rows])
		first_id, last_id = rows[0][0], rows[-1][0]
		frappe.db.sql(f"insert into `{SEAL}` (first_id, last_id, rows_sealed, prev_hash, seal_hash) values (%s, %s, %s, %s, %s)",
		              (first_id, last_id, len(rows), prev, digest))
		seal_id = frappe.db.sql("select last_insert_id()")[0][0]
		for i in range(0, len(rows), 1000):
			part = rows[i:i + 1000]
			frappe.db.sql(f"insert into `{SEAL_ROW}` (archive_id, seal_id) values " + ", ".join(["(%s, %s)"] * len(part)),
			              [v for r in part for v in (r[0], seal_id)])
		from twob_core.approvals.engine import log_event

		log_event(SEALED_ACTION, (AUDIT_REF, f"seal {seal_id}"), user="Administrator", doc_hash=digest,
		          comment=json.dumps({"seal": seal_id, "first_id": first_id, "last_id": last_id, "rows": len(rows),
		                              "prev_hash": prev, "hash": digest, "rows_checked": "hash ok"}, sort_keys=True))
		frappe.db.commit()
		return {"sealed": len(rows), "seal": seal_id, "hash": digest}
	except Exception:
		frappe.db.rollback()
		raise
	finally:
		frappe.db.sql("select release_lock('twob_g56_seal')")


def verify() -> dict:
	"""Full check: protection, every row hash, every seal and its chain, every seal against the audit
	trail, sealed rows that disappeared. Read only."""
	if not enabled():
		return {"ok": False, "enabled": False, "problems": protection_gaps()}
	problems = protection_gaps()
	if set(TABLES) - _existing_tables():
		return {"ok": False, "enabled": True, "problems": problems}
	try:
		return _verify_content(problems)
	except Exception as e:  # noqa: BLE001 - a check that cannot run is a finding, never a pass
		return {"ok": False, "enabled": True, "problems": [*problems, f"verify failed: {type(e).__name__}: {e}"[:500]]}


def _verify_content(problems) -> dict:
	problems = list(problems)
	problems += [f"archive row {i}: content changed" for i in _bad_rows()]
	members, counts = {}, {}
	for seal_id, archive_id, h in frappe.db.sql(
		f"select s.seal_id, s.archive_id, a.row_hash from `{SEAL_ROW}` s left join `{ARCHIVE}` a on a.id = s.archive_id "
		"order by s.seal_id, s.archive_id"):
		if h is None:
			problems.append(f"archive row {archive_id}: sealed in seal {seal_id} but missing")
		members.setdefault(seal_id, []).append(h or "")
	anchors = {}
	for name, doc_hash in frappe.db.sql(
		"select name, doc_hash from `tabTwoB Approval Log` where action = %s and reference_doctype = %s",
		(SEALED_ACTION, AUDIT_REF)):
		anchors[doc_hash] = name
	prev, known, seals = GENESIS, set(), 0
	for s in frappe.db.sql(f"select * from `{SEAL}` order by id", as_dict=True):
		seals += 1
		known.add(s.seal_hash)
		hashes = members.get(s.id, [])
		counts[s.id] = len(hashes)
		if s.prev_hash != prev:
			problems.append(f"seal {s.id}: chain broken (previous seal changed, removed or reordered)")
		if len(hashes) != s.rows_sealed or _seal_hash(s.prev_hash, hashes) != s.seal_hash:
			problems.append(f"seal {s.id}: its rows do not give its hash")
		if s.seal_hash not in anchors:
			problems.append(f"seal {s.id}: not anchored in the audit trail")
		prev = s.seal_hash
	problems += [f"{len(members[i])} sealed rows refer to seal {i}, which is missing" for i in sorted(set(members) - set(counts))]
	problems += [f"seal anchored in audit entry {anchors[h]} is missing from the archive" for h in sorted(set(anchors) - known)]
	overdue = frappe.db.sql(f"""select count(*) from `{ARCHIVE}` a left join `{SEAL_ROW}` s on s.archive_id = a.id
		where s.archive_id is null and a.taken_at < cast(now(6) - interval 2 hour as char)""")[0][0]
	if overdue:
		problems.append(f"{overdue} archive rows wait for a seal for more than 2 hours (hourly seal not running?)")
	rows = frappe.db.sql(f"select count(*) from `{ARCHIVE}`")[0][0]
	unsealed = frappe.db.sql(f"""select count(*) from `{ARCHIVE}` a left join `{SEAL_ROW}` s on s.archive_id = a.id
		where s.archive_id is null""")[0][0]
	return {"ok": not problems, "enabled": True, "rows": rows, "sealed": rows - unsealed, "unsealed": unsealed,
	        "seals": seals, "problems": problems}


def _existing_tables() -> set:
	return set(frappe.db.sql_list(
		"select table_name from information_schema.tables where table_schema = database() and table_name like 'twob\\_g56\\_%%'"))


def record_damage(found):
	"""A finding is an audit entry of its own, written once for the same set of findings."""
	from twob_core.approvals.engine import log_event

	mark = hashlib.sha256(json.dumps(sorted(found)).encode()).hexdigest()[:12]
	last = frappe.db.sql("select comment from `tabTwoB Approval Log` where action = %s order by creation desc limit 1",
	                     DAMAGED_ACTION)
	if last and f"[{mark}]" in (last[0][0] or ""):
		return False
	log_event(DAMAGED_ACTION, (AUDIT_REF, "verify"), user="Administrator",
	          comment=(f"[{mark}] {len(found)} findings; " + " | ".join(found[:5]))[:1000])
	frappe.db.commit()
	return True


# --------------------------------------------------------------------------- scheduler


def hourly_seal():
	if enabled():
		seal()


def daily_verify():
	if not enabled():
		return
	res = verify()
	# a new state of findings is recorded once in the audit trail and once in the error log
	if not res["ok"] and record_damage(res["problems"]):
		frappe.log_error(title="G56 ledger archive integrity failure", message=json.dumps(res, indent=1, default=str))
