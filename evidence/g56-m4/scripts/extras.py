"""G56 M4 extra measurements on the copy site g56-perf1.localhost ONLY.

    ../env/bin/python - gaps                 time protection_gaps() and the G55 check, 100 calls each
    ../env/bin/python - size                 archive table size and bytes per 1,000 copies
    ../env/bin/python - sealverify           time seal() and verify() on the archive as it is
    ../env/bin/python - grow <n>             add <n> synthetic copies (src 'M4 synthetic') with correct hashes,
                                             so seal and verify can be timed on a larger archive; copy site only
Prints one JSON line.
"""
import json
import sys
import time

import frappe

SITE = "g56-perf1.localhost"


def timed(fn, n):
	ms = []
	for _ in range(n):
		t0 = time.perf_counter()
		fn()
		ms.append((time.perf_counter() - t0) * 1000)
	ms.sort()
	return {"n": n, "p50": round(ms[n // 2], 2), "p95": round(ms[int(n * 0.95) - 1], 2), "max": round(ms[-1], 2)}


def gaps():
	from twob_core import audit
	from twob_core.ledger import archive as A
	return {"g56_protection_gaps": timed(A.protection_gaps, 100), "g55_protection_gaps": timed(audit.protection_gaps, 100),
	        "g56_gaps_now": A.protection_gaps()}


def size():
	frappe.db.sql("analyze table twob_g56_archive")
	rows, data, index = frappe.db.sql("select table_rows, data_length, index_length from information_schema.tables "
	                                  "where table_schema=database() and table_name='twob_g56_archive'")[0]
	exact = frappe.db.sql("select count(*), sum(length(old_row) + coalesce(length(new_row), 0)) from twob_g56_archive")[0]
	by = frappe.db.sql("select src, op, count(*), round(avg(length(old_row) + coalesce(length(new_row), 0))) "
	                   "from twob_g56_archive group by src, op")
	return {"rows": int(exact[0]), "json_bytes": int(exact[1] or 0), "data_length": int(data), "index_length": int(index),
	        "disk_bytes_per_1000": round((data + index) / max(exact[0], 1) * 1000), "by_src_op": [list(map(str, b)) for b in by]}


def sealverify():
	from twob_core.ledger import archive as A
	t0 = time.perf_counter()
	s = A.seal()
	frappe.db.commit()
	t1 = time.perf_counter()
	v = A.verify()
	t2 = time.perf_counter()
	frappe.db.rollback()
	return {"rows": v.get("rows"), "seals": v.get("seals"), "seal_seconds": round(t1 - t0, 2), "verify_seconds": round(t2 - t1, 2),
	        "seal": {k: s.get(k) for k in ("sealed", "rows", "seal_id", "first_id", "last_id") if isinstance(s, dict)},
	        "verify_ok": v.get("ok"), "problems": v.get("problems", [])[:8]}


def grow(n):
	"""Copies of real archive rows under a synthetic source name, inserted the way the trigger inserts (row hash
	computed by the database from the same columns, archive._row_hash_sql)."""
	from twob_core.ledger import archive as A
	cols = [c for c in A.HASHED if c != "src"]
	sample = frappe.db.sql("select max(id) from twob_g56_archive where src='GL Entry'")[0][0]
	hash_sql = A._row_hash_sql(["'M4 synthetic'" if c == "src" else f"t.`{c}`" for c in A.HASHED])
	t0, done, batch = time.perf_counter(), 0, 5000
	while done < n:
		k = min(batch, n - done)
		frappe.db.sql(f"insert into twob_g56_archive ({', '.join('`' + c + '`' for c in cols)}, src, row_hash) "
		              f"select {', '.join('t.`' + c + '`' for c in cols)}, 'M4 synthetic', {hash_sql} "
		              f"from twob_g56_archive t join seq_1_to_{k} s where t.id = %s", sample)
		frappe.db.commit()
		done += k
	return {"added": done, "seconds": round(time.perf_counter() - t0, 1)}


if __name__ == "__main__":
	frappe.init(SITE)
	frappe.connect()
	cmd = sys.argv[1]
	res = {"gaps": gaps, "size": size, "sealverify": sealverify}.get(cmd, lambda: grow(int(sys.argv[2])))()
	print(json.dumps({"cmd": cmd, **res}, default=str))
