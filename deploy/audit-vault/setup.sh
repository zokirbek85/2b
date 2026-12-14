#!/usr/bin/env bash
# A6 local setup (D23). Idempotent. Touches only: the twob-audit project, and in the dev DB the schema
# twob_audit (heartbeat table) and the account twob_checker (INSERT on the heartbeat table, SELECT on 4
# columns of the application audit chain). Dev root password is read from deploy/dev/.env, used once,
# never stored by A6.
set -euo pipefail
cd "$(dirname "$0")"
DC=(docker compose -p twob-audit -f compose.yml)
docker build -q -t twob/a6:local . >/dev/null
docker volume inspect twob-dev_db-audit >/dev/null   # created by the dev stack (deploy/dev/compose.yml)
"${DC[@]}" --profile setup run --rm pki
set -a; . ../dev/.env; set +a
APP_DB=$(docker exec twob-dev-backend-1 python3 -c "import json;print(json.load(open('sites/dev.localhost/site_config.json'))['db_name'])")
# password generated inside the checker-secrets volume; the account is created/updated with it
docker run --rm -i --network twob-dev_frappe_network --user 10001 -e ROOTPW="$DB_ROOT_PASSWORD" -e APP_DB="$APP_DB" \
  -v twob-audit_checker-secrets:/s twob/a6:local python - <<'PY'
import os, secrets, pymysql
p = "/s/db_password"
if not os.path.exists(p):
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o400)
    os.write(fd, secrets.token_urlsafe(32).encode()); os.close(fd)
pw = open(p).read().strip()
app = os.environ["APP_DB"]
c = pymysql.connect(host="db", user="root", password=os.environ["ROOTPW"], autocommit=True)
cur = c.cursor()
for sql in [
    "CREATE DATABASE IF NOT EXISTS twob_audit CHARACTER SET utf8mb4",
    "CREATE TABLE IF NOT EXISTS twob_audit.heartbeat (seq BIGINT PRIMARY KEY, digest CHAR(64) NOT NULL, sent_at DATETIME(6) NOT NULL)",
    "CREATE TABLE IF NOT EXISTS twob_audit.chain_probe (name VARCHAR(140) PRIMARY KEY, entry_hash CHAR(64), prev_hash CHAR(64), creation DATETIME(6))",
    "CREATE USER IF NOT EXISTS 'twob_checker'@'%%' IDENTIFIED BY %s",
    "ALTER USER 'twob_checker'@'%%' IDENTIFIED BY %s",
    "GRANT INSERT ON twob_audit.heartbeat TO 'twob_checker'@'%'",
    "GRANT SELECT ON twob_audit.chain_probe TO 'twob_checker'@'%'",
    f"GRANT SELECT (name, entry_hash, prev_hash, creation) ON `{app}`.`tabTwoB Approval Log` TO 'twob_checker'@'%'",
]:
    cur.execute(sql, (pw,) if "IDENTIFIED BY %s" in sql else None)
cur.execute("SHOW GRANTS FOR 'twob_checker'@'%'")
for (g,) in cur.fetchall():
    print(g.split(" IDENTIFIED")[0])
PY
"${DC[@]}" up -d signer vault shipper-dev shipper-lab checker
"${DC[@]}" ps --format '{{.Name}} {{.Status}}'
