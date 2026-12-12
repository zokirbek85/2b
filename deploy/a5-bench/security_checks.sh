#!/usr/bin/env bash
# A5 phase 2: can each DB account disable, change or evade the audit? Runs ONLY against twob-a5-bench.
# Every check prints the statement, the result and whether the attempt itself appears in the audit log.
# KNOWN LIMITATION: the "in audit log" counter is a heuristic (server_audit stores quotes as \' and the
# tail may hold matching text from other statements). Results must be confirmed by reading the audit
# lines; the verified table is the addendum in evidence/sprint-1.3/a5-security-checks.txt.
set -uo pipefail
cd "$(dirname "$0")/../.."
set -a; . "$A5_WORK/a5.env"; set +a
DB=twob-a5-bench-db-1
[[ "$DB" == twob-a5-bench-* ]] || exit 1
DBN=$(python3 -c "import json;print(json.load(open('$A5_WORK/sites/dev.localhost/site_config.json'))['db_name'])")
DBP=$(python3 -c "import json;print(json.load(open('$A5_WORK/sites/dev.localhost/site_config.json'))['db_password'])")
LOG=/var/lib/mysql/server_audit.log

as_app()  { docker exec -e MYSQL_PWD="$DBP" "$DB" mariadb -u"$DBN" -h127.0.0.1 "$DBN" -N -e "$1" 2>&1; }
as_root() { docker exec -e MYSQL_PWD="$A5_DB_ROOT_PASSWORD" "$DB" mariadb -uroot -N -e "$1" 2>&1; }
# number of audit lines (recent part of the current file) containing the marker; always one number
logged()  { docker exec "$DB" sh -c "tail -n 3000 $LOG | grep -F -c -- \"\$0\" || true" "$1"; }
# Run the statement as exactly the given account (no fallback to another account), classify by exit code.
# v1 of this script used `a && b || c`, which re-ran every refused application-user statement as root;
# that run was discarded and the environment restored (see the A5 report).
check() {  # who, label, sql, marker-in-log
	local who=$1 label=$2 q=$3 marker=${4:-$3} out rc
	if [[ $who == app ]]; then out=$(as_app "$q"); rc=$?; else out=$(as_root "$q"); rc=$?; fi
	local res
	if (( rc != 0 )); then res="DENIED: $(echo "$out" | grep -o 'ERROR [0-9]*[^:]*:.\{0,90\}' | head -1)"
	else res="SUCCEEDED${out:+: $(echo "$out" | head -c 100 | tr '\n' ' ')}"; fi
	printf '%-5s | %-58s | %-72s | in audit log: %s\n' "$who" "$label" "$res" "$(logged "$marker")"
	guard
}
# stop at once if the application account ever gains a global privilege or a probe user exists
guard() {
	local g; g=$(as_root "show grants for '$DBN'@'%'" | grep -v "USAGE ON \*\.\*" | grep -c "ON \*\.\*")
	local u; u=$(as_root "select count(*) from mysql.user where user like 'a5%'")
	if [[ "$g" != 0 || "$u" != 0 ]]; then echo "GUARD: unexpected privilege state (global grants=$g, probe users=$u); stopping"; exit 3; fi
}

echo "# A5 security checks $(date -u +%FT%TZ) on $DB (MariaDB $(as_root 'select version()'))"
echo "== application DB user ($DBN: ALL PRIVILEGES on its own schema only)"
check app "disable auditing (SET GLOBAL server_audit_logging=OFF)" "SET GLOBAL server_audit_logging=OFF" "server_audit_logging=OFF"
check app "exclude itself (SET GLOBAL server_audit_excl_users)" "SET GLOBAL server_audit_excl_users='$DBN'" "server_audit_excl_users='$DBN'"
check app "stop statement logging (SET SESSION sql_log_off=1)" "SET SESSION sql_log_off=1" "sql_log_off=1"
check app "uninstall the audit plugin" "UNINSTALL PLUGIN server_audit" "UNINSTALL PLUGIN"
check app "read the audit file (LOAD_FILE)" "SELECT LOAD_FILE('$LOG') IS NULL" "LOAD_FILE"
check app "write a file (INTO OUTFILE)" "SELECT 1 INTO OUTFILE '/tmp/a5_probe.txt'" "a5_probe"
check app "grant itself rights (GRANT)" "GRANT SUPER ON *.* TO '$DBN'@'%'" "GRANT SUPER"
check app "create a user" "CREATE USER 'a5probe'@'%' IDENTIFIED BY 'x'" "CREATE USER 'a5probe'"
check app "enable the event scheduler" "SET GLOBAL event_scheduler=ON" "event_scheduler=ON"
as_app "CREATE TABLE IF NOT EXISTS a5_sec (id int primary key auto_increment, v int)" >/dev/null
check app "TRUNCATE (audited as DDL?)" "TRUNCATE TABLE a5_sec" "TRUNCATE TABLE a5_sec"
check app "DML inside a stored procedure: CREATE" "CREATE OR REPLACE PROCEDURE a5_p() INSERT INTO a5_sec(v) VALUES (4242)" "a5_p() INSERT INTO a5_sec(v) VALUES (4242)"
check app "DML inside a stored procedure: CALL" "CALL a5_p()" "CALL a5_p()"
printf '%-5s | %-58s | %-70s | in audit log: %s\n' app "  ... the INSERT run inside the procedure logged on its own?" "-" "$(logged "INSERT INTO a5_sec(v) VALUES (4242)")"
check app "trigger: CREATE" "CREATE OR REPLACE TRIGGER a5_t BEFORE INSERT ON a5_sec FOR EACH ROW SET NEW.v = NEW.v + 1" "a5_t BEFORE INSERT"
check app "event: CREATE (runs only if the scheduler is on)" "CREATE OR REPLACE EVENT a5_e ON SCHEDULE EVERY 1 DAY DO DELETE FROM a5_sec" "a5_e ON SCHEDULE"
check app "plain INSERT" "INSERT INTO a5_sec(v) VALUES (777)" "INSERT INTO a5_sec(v) VALUES (777)"
check app "plain SELECT (must NOT be logged)" "SELECT v FROM a5_sec WHERE v=778" "SELECT v FROM a5_sec WHERE v=778"
as_app "DROP EVENT IF EXISTS a5_e; DROP TRIGGER IF EXISTS a5_t; DROP PROCEDURE IF EXISTS a5_p; DROP TABLE IF EXISTS a5_sec" >/dev/null

echo "== superuser (root)"
check root "change the excluded users" "SET GLOBAL server_audit_excl_users='root'" "server_audit_excl_users='root'"
check root "  DML while root is excluded" "CREATE TABLE IF NOT EXISTS $DBN.a5_root (v int); INSERT INTO $DBN.a5_root VALUES (31337)" "VALUES (31337)"
check root "restore the excluded users" "SET GLOBAL server_audit_excl_users=''" "server_audit_excl_users=''"
check root "disable auditing" "SET GLOBAL server_audit_logging=OFF" "server_audit_logging=OFF"
check root "  DML while auditing is off" "INSERT INTO $DBN.a5_root VALUES (31338)" "VALUES (31338)"
check root "re-enable auditing" "SET GLOBAL server_audit_logging=ON" "server_audit_logging=ON"
check root "redirect the audit file" "SET GLOBAL server_audit_file_path='/tmp/elsewhere.log'" "elsewhere.log"
check root "  DML while redirected" "INSERT INTO $DBN.a5_root VALUES (31339)" "VALUES (31339)"
check root "restore the audit file path" "SET GLOBAL server_audit_file_path='$LOG'" "server_audit_file_path='$LOG'"
check root "read the audit file (FILE privilege, secure_file_priv empty)" "SELECT LENGTH(LOAD_FILE('$LOG')) > 0" "LENGTH(LOAD_FILE"
check root "uninstall the audit plugin" "UNINSTALL PLUGIN server_audit" "UNINSTALL PLUGIN server_audit"
check root "  DML after uninstall" "INSERT INTO $DBN.a5_root VALUES (31340)" "VALUES (31340)"
check root "reinstall the audit plugin" "INSTALL SONAME 'server_audit'" "INSTALL SONAME"
as_root "SET GLOBAL server_audit_events='CONNECT,QUERY_DDL,QUERY_DML_NO_SELECT,QUERY_DCL'; SET GLOBAL server_audit_excl_users=''; SET GLOBAL server_audit_file_path='$LOG'; SET GLOBAL server_audit_logging=ON; DROP TABLE IF EXISTS $DBN.a5_root" >/dev/null
echo "== operating-system level in the DB container (not reachable from SQL; shown for completeness)"
B=$(docker exec "$DB" sh -c "wc -c < $LOG")
docker exec "$DB" sh -c "cp $LOG /tmp/a5_before.log && : > $LOG" && echo "root shell truncated the audit file: size before $B, after $(docker exec "$DB" sh -c "wc -c < $LOG") (no trace in the file itself)"
docker exec "$DB" sh -c "cat /tmp/a5_before.log $LOG > /tmp/a5_join && cat /tmp/a5_join > $LOG && rm /tmp/a5_before.log /tmp/a5_join"
echo "== plugin state after the checks"; as_root "show global variables like 'server_audit_%'" | grep -E "logging|events|excl|file_path"
