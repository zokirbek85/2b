"""S12 (Odoo 19 CE): backup -> encrypt -> restore into a new database with identical ОСВ, and tenant isolation
between two databases on one Odoo instance (session, API key, database role). Mirrors poc/erpnext S12."""
import os, sys, json, time, hashlib, subprocess, pathlib, requests
os.environ.setdefault("POC_RUN", "run2-odoo2")
os.environ.setdefault("ODOO_DB", "odoo2")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from oclient import Odoo, OdooError, log, EVID

C = "twob-odoo-odoo-1"
SRC, DST, OTHER = "odoo2", "odoo2r", "odoo1"
HERE = pathlib.Path(__file__).parent


def sh(*cmd, **kw):
    p = subprocess.run(list(cmd), capture_output=True, text=True, **kw)
    return p.returncode, (p.stdout + p.stderr).strip()


def osv_sha(db):
    """Same ОСВ CSV as S8, generated from the given database, hashed."""
    env = dict(os.environ, ODOO_DB=db, POC_RUN=f"s12-osv-{db}")
    rc, out = sh(sys.executable, "-c", "import s8_s9_reports as r, oclient as oc; from s2_masters_opening import ctx;"
                 "o=oc.Odoo(); rows,_=r.tb(o, ctx(o)); r.write_osv(rows, oc.EVID/'osv.csv')", cwd=HERE, env=env)
    f = HERE / "evidence" / f"s12-osv-{db}" / "osv.csv"
    return hashlib.sha256(f.read_bytes()).hexdigest() if f.exists() else f"ERROR {out[-300:]}"


def backup_restore():
    lines = []
    t = time.time()
    rc, out = sh("docker", "exec", C, "odoo", "db", "-c", "/etc/odoo/odoo.conf", "dump", SRC, f"/var/lib/odoo/{SRC}.zip")
    lines.append(f"dump rc={rc} {out[-200:]} ({round(time.time()-t,1)} s)")
    # Odoo has no built-in backup encryption -> encrypt with gpg (AES256, symmetric) outside Odoo
    key = hashlib.sha256(os.urandom(32)).hexdigest()
    rc2, out2 = sh("docker", "exec", C, "bash", "-c", f"command -v gpg || echo NO_GPG")
    gpg_in_image = "NO_GPG" not in out2
    sh("docker", "cp", f"{C}:/var/lib/odoo/{SRC}.zip", str(EVID / f"{SRC}.zip"))
    rc3, out3 = sh("gpg", "--batch", "--yes", "--pinentry-mode", "loopback", "--passphrase", key, "--symmetric",
                   "--cipher-algo", "AES256", "-o", str(EVID / f"{SRC}.zip.gpg"), str(EVID / f"{SRC}.zip"))
    encrypted = rc3 == 0 and (EVID / f"{SRC}.zip.gpg").exists()
    lines.append(f"gpg in odoo image: {gpg_in_image}; host gpg encrypt rc={rc3} {out3[-200:]}")
    size = (EVID / f"{SRC}.zip").stat().st_size
    (EVID / f"{SRC}.zip").unlink()  # keep only the encrypted copy in evidence
    log("S12", "backup_dump_with_filestore", rc == 0, {"bytes": size, "encrypted_copy": encrypted,
        "finding": "Odoo CE has no backup encryption; encryption done by the operator (gpg) outside Odoo"})
    # restore: decrypt and load into a NEW database (never over the source)
    sh("docker", "exec", C, "odoo", "db", "-c", "/etc/odoo/odoo.conf", "drop", DST)  # leftover of a previous PoC try
    if encrypted:
        sh("gpg", "--batch", "--yes", "--pinentry-mode", "loopback", "--passphrase", key, "-d",
           "-o", str(EVID / "restore.zip"), str(EVID / f"{SRC}.zip.gpg"))
        sh("docker", "cp", str(EVID / "restore.zip"), f"{C}:/var/lib/odoo/restore.zip")
        (EVID / "restore.zip").unlink()
    t = time.time()
    rc4, out4 = sh("docker", "exec", C, "odoo", "db", "-c", "/etc/odoo/odoo.conf", "load", DST, "/var/lib/odoo/restore.zip")
    secs = round(time.time() - t, 1)
    lines.append(f"load rc={rc4} {out4[-300:]} ({secs} s)")
    sh("docker", "exec", C, "rm", "-f", f"/var/lib/odoo/{SRC}.zip", "/var/lib/odoo/restore.zip")
    (EVID / "S12-backup-restore.txt").write_text("\n".join(lines) + "\n")
    a, b = osv_sha(SRC), osv_sha(DST)
    (EVID / "S12-tb-checksums.txt").write_text(f"{SRC} {a}\n{DST} {b}\n")
    log("S12", "restore_into_new_db_identical_osv", rc4 == 0 and a == b, {"restore_seconds": secs, "sha_src": a, "sha_restored": b})


def isolation():
    # 1) session cookie of tenant A (odoo1) replayed against tenant B (odoo2)
    s = requests.Session(); base = "http://127.0.0.1:8091"
    r = s.post(f"{base}/web/session/authenticate", headers={"Host": f"{OTHER}.localhost"},
               json={"params": {"db": OTHER, "login": "admin", "password": "admin"}})
    assert r.json().get("result"), r.text[:200]
    r2 = s.post(f"{base}/web/dataset/call_kw", headers={"Host": f"{SRC}.localhost"},
                json={"params": {"model": "account.move.line", "method": "search_count", "args": [[]], "kwargs": {}}})
    j = r2.json()
    log("S12", "session_cookie_of_A_rejected_by_B", "error" in j,
        {"status": r2.status_code, "error": (j.get("error") or {}).get("message"), "result": j.get("result")})
    # 2) API key of tenant B's integration user used against tenant A
    st = json.loads((EVID / "state.json").read_text())
    key = st["s10_api_key"]
    r3 = requests.post(f"{base}/json/2/account.move.line/search_count", data=json.dumps({"domain": []}),
                       headers={"Authorization": f"bearer {key}", "X-Odoo-Database": OTHER, "Host": f"{OTHER}.localhost",
                                "Content-Type": "application/json"})
    log("S12", "api_key_of_B_rejected_by_A", r3.status_code in (401, 403), {"status": r3.status_code, "body": r3.text[:160]})
    r4 = requests.post(f"{base}/json/2/account.move.line/search_count", data=json.dumps({"domain": []}),
                       headers={"Authorization": f"bearer {key}", "X-Odoo-Database": SRC, "Host": f"{SRC}.localhost",
                                "Content-Type": "application/json"})
    log("S12", "api_key_of_B_works_on_B (control)", r4.status_code == 200, {"status": r4.status_code, "body": r4.text[:80]})
    # 3) database layer: one Odoo instance = one PostgreSQL role for every tenant database
    rc, out = sh("docker", "exec", "-e", "PGPASSWORD=odoo-poc-local", "twob-odoo-db-1", "psql", "-U", "odoo", "-h",
                 "127.0.0.1", "-d", OTHER, "-tAc", "select count(*) from account_move_line")
    log("S12", "db_role_of_B_cannot_read_A", rc != 0, {"rc": rc, "out": out[:120], "finding":
        "All databases served by one Odoo instance use the same PostgreSQL role (db_user in odoo.conf); "
        "tenant B's DB credentials read tenant A's data. Hard DB isolation needs one Odoo instance (and role) per tenant."})


if __name__ == "__main__":
    backup_restore()
    isolation()
