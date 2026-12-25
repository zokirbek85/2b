"""Helpers for the G56 M1-A' integration tests: real Frappe console and real MariaDB on the test site.

Nothing here talks to any other site. SITE is fixed; the conftest skips the tests on every other site.
"""
import json
import os
import pathlib
import subprocess
import uuid

# NEGATIVE-CONTROL COPY (scratch, not the repo): temporary site g57-nc1 on the isolated server g57-nc-db
SITE = "g57-nc1.localhost"
BACKEND, DB_CONTAINER = "twob-dev-backend-1", "g57-nc-db"
ROOT = pathlib.Path("/Users/zokir/Documents/Projects/2B")
IMPL = os.environ["G57_IMPL"]  # old | new
OLD = "/tmp/g57_old/old_audit.py"  # old G55 audit.py (git blob f8cee9a6), only inside this console process
INJECT = ("import importlib.util, twob_core\n"
          f"_s = importlib.util.spec_from_file_location('twob_core.audit', '{OLD}'); _m = importlib.util.module_from_spec(_s)\n"
          "sys.modules['twob_core.audit'] = _m; _s.loader.exec_module(_m); twob_core.audit = _m\n") if IMPL == "old" else ""
LEDGERS = ("GL Entry", "Payment Ledger Entry", "Advance Payment Ledger Entry", "Stock Ledger Entry")


def _env(key):
	for line in (ROOT / "deploy" / "dev" / ".env").read_text().splitlines():
		if line.startswith(f"{key}="):
			return line.split("=", 1)[1].strip()
	raise KeyError(key)


def python(code, timeout=900):
	"""Run code in the site's console as Administrator; the last printed line is JSON."""
	head = (f"import sys, json, frappe\nfrappe.init('{SITE}'); frappe.connect()\n"
	        + INJECT + "from twob_core.ledger import archive as A\n")
	out = subprocess.run(["docker", "exec", "-i", "-w", "/home/frappe/frappe-bench/sites", BACKEND, "../env/bin/python", "-"],
	                     input=head + code, capture_output=True, text=True, timeout=timeout)
	assert out.returncode == 0, out.stderr[-4000:]
	return json.loads(out.stdout.strip().splitlines()[-1])


def db_name():
	return json.loads(subprocess.run(["docker", "exec", BACKEND, "cat", f"/home/frappe/frappe-bench/sites/{SITE}/site_config.json"],
	                                 capture_output=True, text=True, check=True).stdout)["db_name"]


def root_sql(statement, check=True):
	"""Run SQL as the database superuser on the test database only (plays the database owner / a restore)."""
	out = subprocess.run(["docker", "exec", "-i", "-e", f"MYSQL_PWD={pathlib.Path('/private/tmp/claude-501/s/566968045456/scratchpad/m1a/nc_root_pw').read_text().strip()}", DB_CONTAINER,
	                      "mariadb", "-uroot", "-N", "-B", db_name()], input=statement, capture_output=True, text=True, timeout=300)
	if check:
		assert out.returncode == 0, out.stderr[-2000:]
	return out


def root_trigger(name, definer, event, table, body):
	"""Re-create one trigger as the superuser with the given owner (DELIMITER: the body has semicolons)."""
	return root_sql(f"DELIMITER //\ndrop trigger if exists `{name}`//\n"
	                f"create definer={definer} trigger `{name}` before {event} on `{table}` for each row {body}//\nDELIMITER ;\n")


def sql(query, *values):
	return python(f"r = frappe.db.sql({query!r}, {values!r}, as_dict=True); frappe.db.rollback()\n"
	              "print(json.dumps(r, default=str))")


def uniq(prefix="G56T"):
	return f"{prefix}-{uuid.uuid4().hex[:10]}"


def insert_rows_code(doctype, rows):
	"""Console code that inserts synthetic ledger rows by SQL (no document, no hook). Used only on the
	throw-away test site, to have rows of all four ledgers to delete and change."""
	return (f"for r in {rows!r}:\n"
	        f"    cols = ', '.join('`' + c + '`' for c in r)\n"
	        f"    frappe.db.sql('insert into `tab{doctype}` (' + cols + ') values (' + ', '.join(['%s'] * len(r)) + ')', list(r.values()))\n")


def sample_row(doctype, company="G56 Co A", **extra):
	name = uniq()
	base = {"name": name, "creation": "2026-12-01 10:00:00", "modified": "2026-12-01 10:00:00", "owner": "Administrator",
	        "modified_by": "Administrator", "docstatus": 1, "company": company, "voucher_type": "Journal Entry",
	        "voucher_no": uniq("G56T-JV")}
	base.update({
		"GL Entry": {"account": "G56 Test Account", "debit": 100, "credit": 0, "debit_in_account_currency": 100,
		             "posting_date": "2026-12-01", "is_cancelled": 0},
		"Payment Ledger Entry": {"account": "G56 Test Account", "amount": 100, "amount_in_account_currency": 100,
		                         "posting_date": "2026-12-01", "delinked": 0},
		"Advance Payment Ledger Entry": {"amount": 100, "base_amount": 100, "delinked": 0},
		"Stock Ledger Entry": {"item_code": "G56T-ITEM", "warehouse": "G56 Stores", "actual_qty": 1, "qty_after_transaction": 1,
		                       "valuation_rate": 100, "stock_value": 100, "stock_value_difference": 100, "posting_date": "2026-12-01",
		                       "is_cancelled": 0},
	}[doctype])
	base.update(extra)
	return base


def archive_rows(where, *values):
	rows = sql(f"select * from twob_g56_archive where {where} order by id", *values)
	for r in rows:
		r["old"], r["new"] = json.loads(r["old_row"]), json.loads(r["new_row"]) if r["new_row"] else None
	return rows


def verify():
	return python("print(json.dumps(A.verify(), default=str))")


def gaps():
	return python("print(json.dumps(A.protection_gaps()))")


def protect():
	return python("A.protect(); frappe.db.commit(); print(json.dumps(A.protection_gaps()))")


KNOWN = set(json.loads((ROOT / "evidence" / "g56-m1a" / "known-damage-test-site.json").read_text())["problems"])


def new_problems(result):
	"""Problems of verify() other than the recorded damage of the test site (known-damage-test-site.json)."""
	return [p for p in result["problems"] if p not in KNOWN]
