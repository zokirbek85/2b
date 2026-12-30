"""G56 M1-A' (copy layer): integration tests on real MariaDB 11.8 and Frappe 16.65 / ERPNext 16.62.

Site: g56-core-run1.localhost only (throw-away, created for M1-A'). Synthetic ledger rows are inserted
by SQL on that site so that all four ledgers can be deleted and changed exactly as ERPNext's repost
does (query-builder DELETE / UPDATE, no document hooks). The real ERPNext repost is in test_m1a_repost.py.
"""
import json
import subprocess

import pytest
from m1a_lib import (LEDGERS, archive_rows, db_name, gaps, insert_rows_code, protect, python, root_sql, root_trigger, sample_row, sql, uniq,
                     verify, new_problems)

# twob_core.ledger.archive.OLD_ROW_ONLY (D50); test_05 fails if the code and this set disagree
OLD_ROW_ONLY = frozenset({"Stock Ledger Entry"})


def _insert(doctype, *rows):
	python(insert_rows_code(doctype, list(rows)) + "frappe.db.commit(); print(1)")


def _snapshot(doctype, name):
	return sql(f"select * from `tab{doctype}` where name=%s", name)[0]


def _delete_like_erpnext(doctype, row):
	# erpnext/accounts/utils.py _delete_gl_entries: qb DELETE where voucher_type and voucher_no
	return python(f"""
t = frappe.qb.DocType({doctype!r})
frappe.qb.from_(t).delete().where((t.voucher_type == {row['voucher_type']!r}) & (t.voucher_no == {row['voucher_no']!r})).run()
frappe.db.commit(); print(1)""")


def _update(doctype, name, **values):
	sets = ", ".join(f"`{k}`=%s" for k in values)
	return python(f"frappe.db.sql('update `tab{doctype}` set {sets} where name=%s', {[*values.values(), name]!r}); frappe.db.commit(); print(1)")


def _assert_full_copy(archived, before, doctype):
	cols = sql("select column_name from information_schema.columns where table_schema=database() and table_name=%s", f"tab{doctype}")
	assert set(archived) == {c["column_name"] for c in cols}, "the copy must hold every column of the old row"
	for k in ("name", "voucher_type", "voucher_no", "company"):
		assert archived[k] == before[k]


def _ledger_case(record, doctype, changed_col, new_value, pk):
	before_count = sql("select count(*) n from twob_g56_archive where src=%s", doctype)[0]["n"]
	a, b = sample_row(doctype), sample_row(doctype)
	_insert(doctype, a, b)
	snap_a = _snapshot(doctype, a["name"])
	# UPDATE of an accounting column -> copy of old and new row
	_update(doctype, a["name"], **{changed_col: new_value})
	up = archive_rows("src=%s and row_name=%s and op='UPDATE'", doctype, a["name"])
	assert len(up) == 1
	_assert_full_copy(up[0]["old"], snap_a, doctype)
	assert float(up[0]["old"][changed_col]) == float(a[changed_col])
	if doctype in OLD_ROW_ONLY:
		# D50 (M4-2 a): the stock UPDATE copy keeps the full old row only; the new state is the live row
		assert up[0]["new"] is None and up[0]["trg_version"] == "g56-m4-1"
		new_seen = sql(f"select `{changed_col}` v from `tab{doctype}` where name=%s", a["name"])[0]["v"]
	else:
		assert up[0]["new"] is not None
		_assert_full_copy(up[0]["new"], {**snap_a, changed_col: new_value}, doctype)
		new_seen = up[0]["new"][changed_col]
	assert float(new_seen) == float(new_value)
	# UPDATE of bookkeeping columns only -> no copy (archive does not grow without accounting meaning)
	_update(doctype, a["name"], modified="2026-12-02 10:00:00", _user_tags="g56")
	assert len(archive_rows("src=%s and row_name=%s", doctype, a["name"])) == 1
	# DELETE exactly as ERPNext's repost -> copy of the full old row
	snap_b = _snapshot(doctype, b["name"])
	_delete_like_erpnext(doctype, b)
	assert not sql(f"select name from `tab{doctype}` where name=%s", b["name"])
	de = archive_rows("src=%s and row_name=%s and op='DELETE'", doctype, b["name"])
	assert len(de) == 1 and de[0]["new"] is None
	_assert_full_copy(de[0]["old"], snap_b, doctype)
	assert float(de[0]["old"][pk]) == float(b[pk])
	after_count = sql("select count(*) n from twob_g56_archive where src=%s", doctype)[0]["n"]
	assert after_count == before_count + 2
	meta = {k: de[0][k] for k in ("id", "src", "op", "row_name", "voucher_type", "voucher_no", "company", "run", "taken_at", "db_user",
	                              "conn", "trg_version", "row_hash")}
	record(before=f"{doctype}: two committed rows {a['name']}, {b['name']}; archive rows of {doctype}: {before_count}",
	       operation=f"UPDATE {changed_col} {a[changed_col]} -> {new_value}; UPDATE of modified/_user_tags only; "
	                 f"qb DELETE by voucher of {b['name']}",
	       expected=("1 UPDATE copy with the full old row (new row: none for stock rows, D50; full for the other ledgers); "
	                 "no copy for bookkeeping-only change; 1 DELETE copy with full old row"),
	       actual=f"archive rows of {doctype}: {before_count} -> {after_count}; UPDATE old {changed_col} {up[0]['old'][changed_col]}, "
	              f"new {new_seen} ({'live row' if doctype in OLD_ROW_ONLY else 'copy'}); new row stored: {up[0]['new'] is not None}",
	       db_evidence=meta)


def test_01_gl_entry_delete_and_update(record):
	_ledger_case(record, "GL Entry", "debit", 150, "debit")


def test_02_gl_entry_update_bytes(record):
	"""Text compared as bytes: a change of letter case is a change."""
	row = sample_row("GL Entry", remarks="abc")
	_insert("GL Entry", row)
	_update("GL Entry", row["name"], remarks="ABC")
	up = archive_rows("src='GL Entry' and row_name=%s", row["name"])
	assert len(up) == 1 and up[0]["old"]["remarks"] == "abc" and up[0]["new"]["remarks"] == "ABC"
	record(before=f"GL Entry {row['name']} remarks 'abc'", operation="UPDATE remarks -> 'ABC'",
	       expected="copied (collation must not hide the change)", actual=f"{len(up)} UPDATE copy", db_evidence={"id": up[0]["id"]})


def test_03_payment_ledger_entry(record):
	_ledger_case(record, "Payment Ledger Entry", "amount", 175, "amount")


def test_04_advance_payment_ledger_entry(record):
	_ledger_case(record, "Advance Payment Ledger Entry", "amount", 125, "amount")


def test_05_stock_ledger_entry(record):
	_ledger_case(record, "Stock Ledger Entry", "stock_value_difference", 90, "stock_value_difference")


def test_06_copy_and_change_fail_or_roll_back_together(record):
	a, b = sample_row("GL Entry"), sample_row("GL Entry")
	b["voucher_no"] = a["voucher_no"]  # two rows of one voucher, deleted by one statement
	_insert("GL Entry", a, b)
	n0 = sql("select count(*) n from twob_g56_archive")[0]["n"]
	# 1. rollback: the copy exists inside the transaction and disappears with it
	inside = python(f"""
t = frappe.qb.DocType('GL Entry')
frappe.qb.from_(t).delete().where(t.voucher_no == {a['voucher_no']!r}).run()
seen = frappe.db.sql('select count(*) from twob_g56_archive where voucher_no=%s', {a['voucher_no']!r})[0][0]
frappe.db.rollback(); print(seen)""")
	assert inside == 2
	assert sql("select count(*) n from `tabGL Entry` where voucher_no=%s", a["voucher_no"])[0]["n"] == 2
	assert sql("select count(*) n from twob_g56_archive")[0]["n"] == n0
	# 2. the copy cannot be written -> the delete fails as a whole (both rows stay)
	python("frappe.db.sql_ddl(\"create trigger g56test_archive_fails before insert on twob_g56_archive for each row "
	       "signal sqlstate '45000' set message_text = 'g56 test: archive unavailable'\"); print(1)")
	try:
		err = python(f"""
t = frappe.qb.DocType('GL Entry')
try:
    frappe.qb.from_(t).delete().where(t.voucher_no == {a['voucher_no']!r}).run(); frappe.db.commit(); print(json.dumps('deleted'))
except Exception as e:
    frappe.db.rollback(); print(json.dumps(str(e)))""")
	finally:
		python("frappe.db.sql_ddl('drop trigger if exists g56test_archive_fails'); print(1)")
	assert "archive unavailable" in err
	left = sql("select count(*) n from `tabGL Entry` where voucher_no=%s", a["voucher_no"])[0]["n"]
	assert left == 2 and sql("select count(*) n from twob_g56_archive")[0]["n"] == n0
	assert gaps() == []
	record(before=f"2 GL rows of voucher {a['voucher_no']}; archive {n0} rows",
	       operation="(1) multi-row DELETE then rollback; (2) DELETE while every archive insert fails (temporary test trigger)",
	       expected="(1) 2 copies inside the transaction, none after rollback; (2) DELETE refused, both rows stay, no copy",
	       actual=f"(1) copies inside: {inside}, after rollback archive {n0}; (2) error '{err[:80]}', GL rows left {left}",
	       db_evidence={"archive_rows_after": n0, "gl_rows_left": left})


def test_07_missing_trigger_is_a_gap(record):
	python("frappe.db.sql_ddl('drop trigger twob_g56_gl_entry_delete'); print(1)")
	found = gaps()
	# what the gap means: while the trigger is missing, a delete goes through WITHOUT a copy
	row = sample_row("GL Entry")
	_insert("GL Entry", row)
	_delete_like_erpnext("GL Entry", row)
	uncopied = len(archive_rows("row_name=%s", row["name"]))
	after = protect()
	assert any("twob_g56_gl_entry_delete is missing" in g for g in found)
	assert uncopied == 0 and after == []
	record(before="protection complete", operation="DROP TRIGGER twob_g56_gl_entry_delete; one GL delete; protect()",
	       expected="gap reported; the delete in the gap is NOT copied (limit, detected only); protect restores",
	       actual=f"gaps: {found}; copies of the delete in the gap: {uncopied}; gaps after protect: {after}",
	       db_evidence={"gaps": found})


def test_08_changed_trigger_is_a_gap(record):
	python("""
body = A.wanted_triggers()['twob_g56_stock_ledger_entry_update'][2]
assert ' and binary old.`stock_value` <=> binary new.`stock_value`' in body
body = body.replace(' and binary old.`stock_value` <=> binary new.`stock_value`', '', 1)
frappe.db.sql_ddl('create or replace trigger twob_g56_stock_ledger_entry_update before update on `tabStock Ledger Entry` for each row ' + body)
print(1)""")
	found = gaps()
	after = protect()
	assert any("twob_g56_stock_ledger_entry_update is different" in g for g in found) and after == []
	record(before="protection complete", operation="trigger body replaced: stock_value no longer compared",
	       expected="gap 'different'; protect restores", actual=f"gaps: {found}; after protect: {after}", db_evidence={"gaps": found})


def test_09_wrong_owner_is_a_gap(record):
	body = python("print(json.dumps(A.wanted_triggers()['twob_g56_payment_ledger_entry_delete'][2]))")
	root_trigger("twob_g56_payment_ledger_entry_delete", "'root'@'%'", "delete", "tabPayment Ledger Entry", body)
	owner = root_sql("select definer from information_schema.triggers where trigger_schema=database() "
	                 "and trigger_name='twob_g56_payment_ledger_entry_delete'").stdout.strip()
	found = gaps()
	after = protect()
	assert owner == "root@%" and any("belongs to root@%" in g for g in found) and after == []
	record(before="trigger owned by the site's database user", operation="same trigger re-created by the superuser as root@%",
	       expected="gap 'belongs to root@%'; protect re-creates it under the site user", actual=f"gaps: {found}; after: {after}",
	       db_evidence={"definer_set": owner})


def _seal():
	return python("print(json.dumps(A.seal(), default=str))")


def test_10_changed_archive_row_is_found(record):
	_seal()
	target = sql("select a.id, a.old_row, a.row_hash from twob_g56_archive a join twob_g56_seal_row s on s.archive_id=a.id "
	             "order by a.id limit 1")[0]
	refused = python(f"""
try:
    frappe.db.sql("update twob_g56_archive set old_row='{{}}' where id={target['id']}"); print(json.dumps('changed'))
except Exception as e:
    frappe.db.rollback(); print(json.dumps(str(e)))""")
	assert "never changed or deleted" in refused
	damaged_before = sql("select count(*) n from `tabTwoB Approval Log` where action='Ledger Archive Damaged'")[0]["n"]
	# the database owner removes the refusal and changes the content, (1) without, (2) with a new hash
	root_sql("drop trigger twob_g56_archive_no_update;\n"
	         f"update twob_g56_archive set old_row=replace(old_row, '100', '999') where id={target['id']};")
	v1 = verify()
	python("A.daily_verify(); A.daily_verify(); print(1)")  # the same damage is recorded once
	damaged_after = sql("select count(*) n from `tabTwoB Approval Log` where action='Ledger Archive Damaged'")[0]["n"]
	root_sql(f"update twob_g56_archive set row_hash=sha2(concat_ws('\\n', coalesce(src,''), coalesce(op,''), coalesce(row_name,''), "
	         "coalesce(voucher_type,''), coalesce(voucher_no,''), coalesce(company,''), coalesce(run,''), coalesce(taken_at,''), "
	         "coalesce(db_user,''), coalesce(conn,''), coalesce(trg_version,''), coalesce(old_row,''), coalesce(new_row,'')), 256) "
	         f"where id={target['id']};")
	v2 = verify()
	# put the original content back (test site only) and restore the refusal
	python(f"frappe.db.sql('update twob_g56_archive set old_row=%s, row_hash=%s where id=%s', "
	       f"{[target['old_row'], target['row_hash'], target['id']]!r}); frappe.db.commit(); print(1)")
	after = protect()
	v3 = verify()
	assert any(f"archive row {target['id']}: content changed" in p for p in v1["problems"])
	assert damaged_after == damaged_before + 1
	assert not any("content changed" in p for p in v2["problems"]) and any("its rows do not give its hash" in p for p in v2["problems"])
	assert after == [] and new_problems(v3) == [], v3
	record(before=f"sealed archive row {target['id']}", operation="(0) application UPDATE; (1) owner drops refusal and edits the row; "
	       "daily_verify twice; (2) owner also recomputes the row hash",
	       expected="(0) refused; (1) verify: content changed, one 'Ledger Archive Damaged' entry; (2) verify: seal broken",
	       actual=f"(0) {refused[:70]}; (1) {v1['problems'][:2]}, damage entries +{damaged_after - damaged_before}; (2) {v2['problems'][:2]}; "
	              f"restored: new problems {new_problems(v3)}",
	       db_evidence={"id": target["id"], "v1": v1["problems"][:3], "v2": v2["problems"][:3]})


def test_11_missing_row_or_seal_is_found(record):
	_insert("GL Entry", row := sample_row("GL Entry"))
	_delete_like_erpnext("GL Entry", row)
	_seal()
	victim = sql("select * from twob_g56_archive where row_name=%s", row["name"])[0]
	last_seal = sql("select * from twob_g56_seal order by id desc limit 1")[0]
	cols = list(victim)
	root_sql(f"drop trigger twob_g56_archive_no_delete; delete from twob_g56_archive where id={victim['id']};")
	v1 = verify()
	root_sql(f"drop trigger twob_g56_seal_no_delete; delete from twob_g56_seal where id={last_seal['id']};")
	v2 = verify()
	ins = python(f"""
v = json.loads({json.dumps(json.dumps(victim, default=str))}); s = json.loads({json.dumps(json.dumps(last_seal, default=str))})
frappe.db.sql('insert into twob_g56_archive (' + ', '.join(v) + ') values (' + ', '.join(['%s'] * len(v)) + ')', list(v.values()))
frappe.db.sql('insert into twob_g56_seal (' + ', '.join(s) + ') values (' + ', '.join(['%s'] * len(s)) + ')', list(s.values()))
frappe.db.commit(); print(1)""")
	after = protect()
	v3 = verify()
	assert ins == 1 and cols
	assert any(f"archive row {victim['id']}: sealed in seal" in p for p in v1["problems"])
	assert any("is missing from the archive" in p for p in v2["problems"])
	assert after == [] and new_problems(v3) == [], v3
	record(before=f"archive row {victim['id']} sealed in seal {last_seal['id']}",
	       operation="(1) owner deletes the archive row; (2) owner also deletes the last seal; then both put back",
	       expected="(1) 'sealed but missing'; (2) seal anchored in the audit trail missing; after putting back: ok",
	       actual=f"(1) {v1['problems'][:2]}; (2) {v2['problems'][:3]}; after: new problems {new_problems(v3)}",
	       db_evidence={"v1": v1["problems"][:3], "v2": v2["problems"][:3]})


def test_12_seal_twice_and_in_parallel(record):
	_seal()  # rows left unsealed by earlier tests
	for _ in range(3):
		_insert("GL Entry", row := sample_row("GL Entry"))
		_delete_like_erpnext("GL Entry", row)
	logs0 = sql("select count(*) n from `tabTwoB Approval Log` where action='Ledger Archive Sealed'")[0]["n"]
	s1, s2 = _seal(), _seal()
	assert s1["sealed"] == 3 and s2["sealed"] == 0
	for _ in range(4):
		_insert("GL Entry", row := sample_row("GL Entry"))
		_delete_like_erpnext("GL Entry", row)
	from m1a_lib import BACKEND, SITE
	code = (f"import json, frappe\nfrappe.init('{SITE}'); frappe.connect()\nfrom twob_core.ledger import archive as A\n"
	        "print(json.dumps(A.seal(), default=str))")
	procs = [subprocess.Popen(["docker", "exec", "-i", "-w", "/home/frappe/frappe-bench/sites", BACKEND, "../env/bin/python", "-"],
	                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(2)]
	outs = [json.loads(p.communicate(code, timeout=300)[0].strip().splitlines()[-1]) for p in procs]
	logs1 = sql("select count(*) n from `tabTwoB Approval Log` where action='Ledger Archive Sealed'")[0]["n"]
	v = verify()
	dup = sql("select count(*) n from (select archive_id from twob_g56_seal_row group by archive_id having count(*)>1) x")[0]["n"]
	assert sorted(o["sealed"] for o in outs) == [0, 4], outs
	assert logs1 == logs0 + 2 and dup == 0 and new_problems(v) == [] and v["unsealed"] == 0, v
	record(before="3 new archive rows unsealed", operation="seal(); seal() again; 4 more rows; two seal() in parallel processes",
	       expected="3 then 0; in parallel one seals 4, the other 0; one audit entry per real seal; no row sealed twice",
	       actual=f"{s1['sealed']}, {s2['sealed']}; parallel {[o['sealed'] for o in outs]}; audit entries +{logs1 - logs0}; "
	              f"rows sealed twice {dup}; new verify problems {new_problems(v)}",
	       db_evidence={"seal_1": s1, "parallel": outs, "verify": {k: v[k] for k in ("rows", "sealed", "seals")}})


def test_13_scheduler_jobs_repeat_safely(record):
	_insert("GL Entry", row := sample_row("GL Entry"))
	_delete_like_erpnext("GL Entry", row)
	count_logs = lambda: sql("select count(*) n from `tabTwoB Approval Log` where action='Ledger Archive Damaged'")[0]["n"]  # noqa: E731
	count_errs = lambda: sql("select count(*) n from `tabError Log` where method like 'G56 ledger archive%%'")[0]["n"]  # noqa: E731
	logs0, errs0 = count_logs(), count_errs()
	res = python("""
out = []
for m in ('twob_core.ledger.archive.hourly_seal', 'twob_core.ledger.archive.daily_verify'):
    job = frappe.get_doc('Scheduled Job Type', {'method': m})
    out.append([m, job.frequency, job.stopped])
for _ in range(2):
    for m in ('twob_core.ledger.archive.hourly_seal', 'twob_core.ledger.archive.daily_verify'):
        frappe.get_doc('Scheduled Job Type', {'method': m}).execute()
frappe.db.commit()
print(json.dumps(out))""")
	logs = [{"n": count_logs() - logs0}]
	errs = [{"n": count_errs() - errs0}]
	v = verify()
	# the switch: with the setting off, every function is a no-op and the check says so
	off = python("""
from frappe.installer import update_site_config
update_site_config('twob_g56_archive', 0); frappe.local.conf.twob_g56_archive = 0
r = {'gaps': A.protection_gaps(), 'seal': A.seal(), 'verify_ok': A.verify()['ok'], 'hourly': A.hourly_seal(), 'daily': A.daily_verify()}
update_site_config('twob_g56_archive', 1)
print(json.dumps(r, default=str))""")
	assert [r[1] for r in res] == ["Hourly", "Daily"] and not any(r[2] for r in res)
	# two runs of daily_verify on one unchanged state: at most one audit entry and one error log
	assert new_problems(v) == [] and v["unsealed"] == 0 and logs[0]["n"] <= 1 and errs[0]["n"] == logs[0]["n"]
	assert off["gaps"] and "not enabled" in off["gaps"][0] and off["seal"]["sealed"] == 0 and off["verify_ok"] is False
	assert gaps() == []
	record(before="1 unsealed row; jobs synced by migrate", operation="Scheduled Job Type.execute() of both jobs, twice; then setting off",
	       expected="row sealed once; no new finding; an unchanged state recorded at most once; with setting off: no-op, check reports 'not enabled' (never ok)",
	       actual=f"jobs {res}; new verify problems {new_problems(v)} unsealed={v['unsealed']}; damage entries {logs[0]['n']}; error logs {errs[0]['n']}; "
	              f"off: {off}", db_evidence={"verify": {k: v[k] for k in ("rows", "sealed", "seals")}})


def test_14_companies_do_not_mix_and_no_application_path(record):
	a, b = sample_row("GL Entry", company="G56 Co A"), sample_row("GL Entry", company="G56 Co B")
	_insert("GL Entry", a, b)
	for r in (a, b):
		_delete_like_erpnext("GL Entry", r)
	ra, rb = archive_rows("row_name=%s", a["name"])[0], archive_rows("row_name=%s", b["name"])[0]
	paths = python("""
out = {'doctype': bool(frappe.db.exists('DocType', 'twob_g56_archive'))}
for dt in ('twob_g56_archive', 'Twob G56 Archive'):
    try:
        frappe.get_list(dt, limit=1); out[dt] = 'readable'
    except Exception as e:
        out[dt] = type(e).__name__
import twob_core.ledger.archive as mod
out['whitelisted'] = [f.__name__ for f in frappe.whitelisted if getattr(f, '__module__', '') == mod.__name__]
print(json.dumps(out))""")
	assert ra["company"] == "G56 Co A" and ra["old"]["company"] == "G56 Co A"
	assert rb["company"] == "G56 Co B" and rb["old"]["company"] == "G56 Co B"
	assert paths["doctype"] is False and paths["whitelisted"] == [] and "readable" not in paths.values()
	record(before="GL rows of G56 Co A and G56 Co B", operation="both deleted; archive read; Frappe list / REST paths tried",
	       expected="each copy carries only its own company; no DocType, no list, no whitelisted function",
	       actual=f"A -> {ra['company']}, B -> {rb['company']}; paths {paths}",
	       db_evidence={"ids": [ra["id"], rb["id"]]})


def test_15_restore_under_another_db_user(record):
	dump = subprocess.run(["docker", "exec", "-i", "-e", "MYSQL_PWD=" + __import__("m1a_lib")._env("DB_ROOT_PASSWORD"), "twob-dev-db-1",
	                       "mariadb-dump", "-uroot", "--no-data", "--no-create-info", "--triggers", "--skip-comments", db_name()],
	                      capture_output=True, text=True, timeout=300).stdout
	definers = sorted({ln.split("DEFINER=")[1].split(" ")[0] for ln in dump.splitlines() if "DEFINER=" in ln and "twob_g56_" in ln})
	body = python("print(json.dumps(A.wanted_triggers()['twob_g56_gl_entry_delete'][2]))")
	# the state after a restore where the original database user does not exist
	root_trigger("twob_g56_gl_entry_delete", "'g56_ghost'@'%'", "delete", "tabGL Entry", body)
	row = sample_row("GL Entry")
	_insert("GL Entry", row)
	err = python(f"""
t = frappe.qb.DocType('GL Entry')
try:
    frappe.qb.from_(t).delete().where(t.voucher_no == {row['voucher_no']!r}).run(); frappe.db.commit(); print(json.dumps('deleted'))
except Exception as e:
    frappe.db.rollback(); print(json.dumps(str(e)))""")
	still = sql("select count(*) n from `tabGL Entry` where name=%s", row["name"])[0]["n"]
	found = gaps()
	after = protect()
	_delete_like_erpnext("GL Entry", row)
	copied = len(archive_rows("row_name=%s", row["name"]))
	assert definers and all(d.startswith("`" + db_name() + "`") for d in definers)
	assert "1449" in err and still == 1
	assert any("belongs to g56_ghost@%" in g for g in found) and after == [] and copied == 1
	record(before="triggers owned by the site user; a dump keeps that owner",
	       operation="trigger owner set to a database user that does not exist (state after restore under another user); "
	                 "GL delete; protect(); GL delete again",
	       expected="dump carries DEFINER; delete refused with 1449 (fail closed, row kept); gap reported; protect repairs; copy made",
	       actual=f"dump definers {definers}; error '{err[:90]}'; row kept {still}; gaps {found}; after {after}; copies {copied}",
	       db_evidence={"definers_in_dump": definers})


@pytest.mark.parametrize("doctype", LEDGERS)
def test_16_every_ledger_has_both_triggers(record, doctype):
	have = sql("select trigger_name, event_manipulation, action_timing from information_schema.triggers where trigger_schema=database() "
	           "and event_object_table=%s and trigger_name like 'twob\\_g56\\_%%'", f"tab{doctype}")
	assert sorted((r["event_manipulation"], r["action_timing"]) for r in have) == [("DELETE", "BEFORE"), ("UPDATE", "BEFORE")]
	record(before="-", operation=f"read triggers of tab{doctype}", expected="BEFORE DELETE and BEFORE UPDATE",
	       actual=str(have), db_evidence=have)


def test_18_emergency_switch_keeps_the_archive(record):
	rows0 = sql("select count(*) n from twob_g56_archive")[0]["n"]
	found = python("A.unprotect(); print(json.dumps(A.protection_gaps()))")
	still = sql("select trigger_name from information_schema.triggers where trigger_schema=database() and trigger_name like 'twob\\_g56\\_%%'")
	rows1 = sql("select count(*) n from twob_g56_archive")[0]["n"]
	after = protect()
	assert len(found) == 8 and all("missing" in g for g in found)
	# every protected table keeps both refusal triggers (3 tables in M1-A', 5 since the M1-B' run registry)
	tables = python("print(json.dumps(sorted(A.TABLES)))")
	assert {r["trigger_name"] for r in still} == {f"{tb}_no_{op}" for tb in tables for op in ("update", "delete")}
	assert rows1 == rows0 and after == []
	record(before=f"protection complete; archive {rows0} rows", operation="unprotect() (emergency switch); protect()",
	       expected="the 8 copy triggers go and are reported; archive rows and the refusal triggers of every protected table stay; protect restores",
	       actual=f"gaps {len(found)}; refusal triggers left {len(still)}; archive {rows0} -> {rows1}; after protect {after}",
	       db_evidence={"gaps": found})


def test_19_archive_is_stored_compressed(record):
	"""M4-2 (b), D51: protect() stores the archive compressed and converts a table left in another format,
	without changing a row, a hash or the verify result; the format is storage only, not a protection gap."""
	fmt = lambda: sql("select row_format f from information_schema.tables where table_schema=database() "  # noqa: E731
	                  "and table_name='twob_g56_archive'")[0]["f"]
	snap = lambda: sql("select count(*) n, md5(group_concat(concat(id, row_hash) order by id)) h "  # noqa: E731
	                   "from twob_g56_archive")[0]
	first = fmt()
	before, v0 = snap(), verify()
	python("frappe.db.sql_ddl('alter table twob_g56_archive row_format=dynamic key_block_size=0'); print(1)")
	plain, gaps_plain = fmt(), gaps()
	after_protect = protect()
	again, after, v1 = fmt(), snap(), verify()
	assert first == "Compressed", "after migrate the archive is compressed"
	assert plain == "Dynamic" and gaps_plain == [], "an uncompressed archive is storage, not a protection gap"
	assert after_protect == [] and again == "Compressed"
	assert after == before, "the rebuild keeps every row and hash"
	assert sorted(v1.get("problems", [])) == sorted(v0.get("problems", [])) and new_problems(v1) == []
	record(before=f"archive {before['n']} rows, format {first}", operation="ALTER TABLE ... row_format=dynamic (an old site); protect()",
	       expected="Compressed after migrate; Dynamic is not a gap; protect converts back; rows, hashes and verify unchanged",
	       actual=f"{first} -> {plain} (gaps {gaps_plain}) -> {again}; rows/hash {before} -> {after}; verify problems unchanged",
	       db_evidence={"rows": before["n"], "hash": before["h"]})
