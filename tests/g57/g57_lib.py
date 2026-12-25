"""Helpers for the G57 tests: the site's real Frappe console and the real MariaDB server of the dev stack."""
import json
import os
import pathlib
import subprocess

SITE = os.environ.get("TWOB_SITE", "")
BACKEND, DB_CONTAINER = "twob-dev-backend-1", "twob-dev-db-1"
ROOT = pathlib.Path(__file__).resolve().parents[2]


def _env(key):
	for line in (ROOT / "deploy" / "dev" / ".env").read_text().splitlines():
		if line.startswith(f"{key}="):
			return line.split("=", 1)[1].strip()
	raise KeyError(key)


def python(code, timeout=900):
	"""Run code in the site's console as Administrator; the last printed line is JSON."""
	head = f"import sys, json, frappe\nfrappe.init('{SITE}'); frappe.connect()\n"
	out = subprocess.run(["docker", "exec", "-i", "-w", "/home/frappe/frappe-bench/sites", BACKEND, "../env/bin/python", "-"],
	                     input=head + code, capture_output=True, text=True, timeout=timeout)
	assert out.returncode == 0, out.stderr[-4000:]
	return json.loads(out.stdout.strip().splitlines()[-1])


def db_name():
	return json.loads(subprocess.run(["docker", "exec", BACKEND, "cat", f"/home/frappe/frappe-bench/sites/{SITE}/site_config.json"],
	                                 capture_output=True, text=True, check=True).stdout)["db_name"]


def root_sql(statement):
	"""Run SQL as the database superuser on this site's database only (plays the database owner / a restore)."""
	out = subprocess.run(["docker", "exec", "-i", "-e", f"MYSQL_PWD={_env('DB_ROOT_PASSWORD')}", DB_CONTAINER,
	                      "mariadb", "-uroot", "-N", "-B", db_name()], input=statement, capture_output=True, text=True, timeout=300)
	assert out.returncode == 0, out.stderr[-2000:]
	return out


def root_trigger(name, definer, event, table, body):
	"""Re-create one trigger as the superuser with the given owner (DELIMITER: the body has semicolons)."""
	return root_sql(f"DELIMITER //\ndrop trigger if exists `{name}`//\n"
	                f"create definer={definer} trigger `{name}` before {event} on `{table}` for each row {body}//\nDELIMITER ;\n")


def sql(query, *values):
	return python(f"r = frappe.db.sql({query!r}, {values!r}, as_dict=True); frappe.db.rollback()\n"
	              "print(json.dumps(r, default=str))")
