#!/usr/bin/env bash
# A5 FORCE_PLUS_PERMANENT check: run ONLY against twob-a5-bench-db-1 after compose.force.yml is applied.
set -uo pipefail
DB=twob-a5-bench-db-1
LOG=/var/lib/mysql/server_audit.log
[[ "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' $DB)" == twob-a5-bench ]] || { echo "not the bench db"; exit 2; }
R() { docker exec -e MYSQL_PWD="$A5_DB_ROOT_PASSWORD" $DB mariadb -uroot -N -e "$1" 2>&1; }
seen() { docker exec $DB sh -c "grep -F -c -- \"\$0\" $LOG /tmp/a5_force_elsewhere.log 2>/dev/null | paste -sd' ' -" "$1"; }
row() { local what="$1" sql="$2" mark="$3" out rc; out=$(R "$sql"); rc=$?
  if [[ $rc -eq 0 ]]; then res="SUCCEEDED"; else res="DENIED: $(echo "$out" | head -1 | cut -c1-90)"; fi
  printf '%-52s | %-100s | lines with marker: %s\n' "$what" "$res" "$(seen "$mark")"; }
echo "== plugin state at start"; R "SELECT PLUGIN_STATUS, LOAD_OPTION FROM information_schema.PLUGINS WHERE PLUGIN_NAME='SERVER_AUDIT'"
R "CREATE TABLE IF NOT EXISTS _d7a347acb5210d48.a5_force (v int)" >/dev/null
row "root: UNINSTALL PLUGIN server_audit"  "UNINSTALL PLUGIN server_audit"  "UNINSTALL PLUGIN"
row "root: UNINSTALL SONAME 'server_audit'" "UNINSTALL SONAME 'server_audit'" "UNINSTALL SONAME"
row "root:   DML after uninstall attempts" "INSERT INTO _d7a347acb5210d48.a5_force VALUES (41001)" "VALUES (41001)"
row "root: SET GLOBAL server_audit_logging=OFF" "SET GLOBAL server_audit_logging=OFF" "server_audit_logging=OFF"
row "root:   DML while logging OFF" "INSERT INTO _d7a347acb5210d48.a5_force VALUES (41002)" "VALUES (41002)"
row "root: SET GLOBAL server_audit_logging=ON" "SET GLOBAL server_audit_logging=ON" "server_audit_logging=ON"
row "root: redirect file_path" "SET GLOBAL server_audit_file_path='/tmp/a5_force_elsewhere.log'" "a5_force_elsewhere"
row "root:   DML while redirected" "INSERT INTO _d7a347acb5210d48.a5_force VALUES (41003)" "VALUES (41003)"
row "root: restore file_path" "SET GLOBAL server_audit_file_path='$LOG'" "server_audit_file_path='/var/lib"
row "root: exclude root" "SET GLOBAL server_audit_excl_users='root'" "excl_users='root'"
row "root:   DML while root excluded" "INSERT INTO _d7a347acb5210d48.a5_force VALUES (41004)" "VALUES (41004)"
row "root: restore excluded users" "SET GLOBAL server_audit_excl_users=''" "excl_users=''"
row "root: change events to CONNECT only" "SET GLOBAL server_audit_events='CONNECT'" "server_audit_events='CONNECT'"
row "root:   DML while events=CONNECT" "INSERT INTO _d7a347acb5210d48.a5_force VALUES (41005)" "VALUES (41005)"
row "root: restore events" "SET GLOBAL server_audit_events='CONNECT,QUERY_DDL,QUERY_DML_NO_SELECT,QUERY_DCL'" "QUERY_DDL,QUERY_DML_NO_SELECT"
R "DROP TABLE IF EXISTS _d7a347acb5210d48.a5_force" >/dev/null
echo "== plugin state at end"; R "SELECT PLUGIN_STATUS, LOAD_OPTION FROM information_schema.PLUGINS WHERE PLUGIN_NAME='SERVER_AUDIT'; SELECT COUNT(*) AS mysql_plugin_rows FROM mysql.plugin"
R "SHOW GLOBAL VARIABLES WHERE Variable_name IN ('server_audit_events','server_audit_excl_users','server_audit_logging','server_audit_file_path')"
