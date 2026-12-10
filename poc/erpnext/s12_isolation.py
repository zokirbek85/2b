"""S12 tenant isolation between two sites on one bench: session, API token and database layer (ERPNext)."""
import os, sys, json, subprocess, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
os.environ.setdefault("POC_RUN", "run2-poc2.localhost")
from client import Frappe, FrappeError, log
from s1_setup import C

A, B = "t1.localhost", "poc2.localhost"

# 1) session cookie issued by tenant A replayed against tenant B
fa = Frappe(site=A)
r = fa.s.get(f"{fa.base}/api/resource/GL Entry", headers={"Host": B}, params={"limit_page_length": 1})
log("S12", "session_cookie_of_A_rejected_by_B", r.status_code in (401, 403), {"status": r.status_code, "body": r.text[:160]})

# 2) API token of tenant B's integration user used against tenant A
keysB = json.loads((pathlib.Path(__file__).parent / "evidence/run2-poc2.localhost/state.json").read_text())["s10_api_keys"]
ta = Frappe(site=A, user=None); ta.use_token(keysB["key"], keysB["secret"])
try:
    ta.get_list("GL Entry", [], ["name"], limit=1)
    log("S12", "api_token_of_B_rejected_by_A", False, "token accepted")
except FrappeError as e:
    log("S12", "api_token_of_B_rejected_by_A", True, str(e)[:160])

# 3) database layer: tenant A's DB credentials cannot read tenant B's database
def conf(site):
    out = subprocess.check_output(["docker", "exec", "twob-erpnext-backend-1", "cat", f"sites/{site}/site_config.json"])
    return json.loads(out)
ca, cb = conf(A), conf(B)
log("S12", "separate_database_per_tenant", ca["db_name"] != cb["db_name"], {"A_db": ca["db_name"], "B_db": cb["db_name"]})
q = f"SELECT COUNT(*) FROM `{cb['db_name']}`.`tabGL Entry`"
p = subprocess.run(["docker", "exec", "-e", f"MYSQL_PWD={ca['db_password']}", "twob-erpnext-db-1", "mariadb",
                    "-u", ca.get("db_user", ca["db_name"]), "-h", "127.0.0.1", "-N", "-e", q],
                   capture_output=True, text=True)
log("S12", "db_user_of_A_cannot_read_B", p.returncode != 0 and "denied" in p.stderr.lower(),
    {"rc": p.returncode, "stderr": p.stderr.strip()[:200], "stdout": p.stdout.strip()[:50]})
p2 = subprocess.run(["docker", "exec", "-e", f"MYSQL_PWD={ca['db_password']}", "twob-erpnext-db-1", "mariadb",
                     "-u", ca.get("db_user", ca["db_name"]), "-h", "127.0.0.1", "-N", "-e",
                     f"SELECT COUNT(*) FROM `{ca['db_name']}`.`tabGL Entry`"], capture_output=True, text=True)
log("S12", "db_user_of_A_reads_own_db (control)", p2.returncode == 0, {"rows": p2.stdout.strip()})
