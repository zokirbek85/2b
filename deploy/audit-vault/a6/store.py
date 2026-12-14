"""A6 vault storage (SQLite). Every table is append-only: UPDATE and DELETE are refused by triggers.
The only deletion is retention purge of a line's *content* (never its hash), allowed by the trigger only
after an append-only `purged` record exists for that line.

Bypassing this (editing the file with the triggers dropped) is what the segment chain and the externally
signed checkpoints detect (verify.py)."""

import sqlite3

SCHEMA = """
create table if not exists files (stream text, file_id text, order_no integer, first_seen real,
  primary key (stream, file_id));
create table if not exists lines (stream text, file_id text, offset integer, length integer, line_hash text,
  category text, line_ts text, received_at real, primary key (stream, file_id, offset));
create table if not exists line_content (stream text, file_id text, offset integer, content blob,
  primary key (stream, file_id, offset));
create table if not exists closures (stream text, file_id text, final_size integer, at real,
  primary key (stream, file_id));
create table if not exists segments (stream text, seg_no integer, file_id text, bucket integer,
  first_offset integer, end_offset integer, n_lines integer, seg_hash text, prev_chain text, chain_hash text,
  sealed_at real, primary key (stream, seg_no), unique (stream, file_id, bucket));
create table if not exists checkpoints (seq integer primary key, body text, signature text, stored_at real);
create table if not exists hb_issued (seq integer primary key, nonce text, issued_at real);
create table if not exists hb_received (id integer primary key autoincrement, seq integer, nonce text,
  stream text, file_id text, offset integer, line_ts text, received_at real, unique (stream, file_id, offset));
create table if not exists hb_results (id integer primary key autoincrement, seq integer, status text,
  latency real, db_rc text, detail text, at real);
create table if not exists alerts (id integer primary key autoincrement, at real, kind text, key text,
  severity text, active integer, detail text);
create table if not exists status_reports (id integer primary key autoincrement, stream text, at real, body text);
create table if not exists config_reports (id integer primary key autoincrement, at real, ok integer, body text);
create table if not exists chainheads (id integer primary key autoincrement, source text, at real, name text,
  entry_hash text, entries integer);
create table if not exists ingest_log (id integer primary key autoincrement, stream text, at real, batches integer,
  new_lines integer, duplicate_lines integer, conflicts integer, bytes integer);
create table if not exists holds (id integer primary key autoincrement, category text, from_ts text, to_ts text,
  reason text, created_at real);
create table if not exists hold_releases (hold_id integer primary key, released_at real, reason text);
create table if not exists purged (stream text, file_id text, offset integer, purged_at real, run_id integer,
  primary key (stream, file_id, offset));
create table if not exists purge_runs (id integer primary key autoincrement, at real, as_of real, lines integer,
  detail text);
create index if not exists lines_cat on lines (category, received_at);
create index if not exists alerts_kind on alerts (kind, key, id);
"""

APPEND_ONLY = ["files", "lines", "closures", "segments", "checkpoints", "hb_issued", "hb_received", "hb_results",
               "alerts", "status_reports", "config_reports", "chainheads", "ingest_log", "holds", "hold_releases",
               "purged", "purge_runs"]


def triggers():
	out = []
	for t in APPEND_ONLY + ["line_content"]:
		out.append(f"create trigger if not exists {t}_no_update before update on {t} "
		           f"begin select raise(abort, 'A6 vault: {t} is append-only'); end;")
	for t in APPEND_ONLY:
		out.append(f"create trigger if not exists {t}_no_delete before delete on {t} "
		           f"begin select raise(abort, 'A6 vault: {t} is append-only'); end;")
	out.append("create trigger if not exists line_content_purge_only before delete on line_content "
	           "when not exists (select 1 from purged p where p.stream = old.stream and p.file_id = old.file_id "
	           "and p.offset = old.offset) begin select raise(abort, 'A6 vault: content may only be removed by "
	           "retention purge'); end;")
	return "\n".join(out)


def connect(path):
	db = sqlite3.connect(path, timeout=30, isolation_level=None, check_same_thread=False)
	db.row_factory = sqlite3.Row
	db.execute("pragma journal_mode=wal")
	db.execute("pragma synchronous=full")
	db.executescript(SCHEMA)
	db.executescript(triggers())
	return db
