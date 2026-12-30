#!/usr/bin/env bash
# G56 M4-2: builds the copy site g56-perf1.localhost on an isolated MariaDB container g56-perf-db from a backup of
# g56-core-run1 (procedure of the M1-A' final acceptance report §14 + §14.5). Passwords come from scratch files
# given as $ROOT_PW_FILE and $ADMIN_PW_FILE; they are never written here.
set -eu
B=$1   # path of the backup's database file inside the backend container
: "${ROOT_PW_FILE:?}" "${ADMIN_PW_FILE:?}"
RP=$(cat "$ROOT_PW_FILE")
read -ra A <<< "$(docker inspect twob-dev-db-1 --format '{{range .Config.Cmd}}{{.}} {{end}}')"
docker run -d --name g56-perf-db --label purpose=g56-m4-perf --network twob-dev_frappe_network --restart no \
	-e MARIADB_ROOT_PASSWORD="$RP" mariadb:11.8 "${A[@]}" >/dev/null
for _ in $(seq 1 40); do docker exec -e MYSQL_PWD="$RP" g56-perf-db mariadb -uroot -N -e "select 1" >/dev/null 2>&1 && break; sleep 2; done
echo "backup sha256: $(docker exec twob-dev-backend-1 sha256sum "$B" | cut -c1-64)"
docker exec -e RP="$RP" -e AP="$(cat "$ADMIN_PW_FILE")" twob-dev-backend-1 bash -c "bench new-site g56-perf1.localhost --db-name _g56perf1 \
	--db-host g56-perf-db --db-root-username root --db-root-password \"\$RP\" --admin-password \"\$AP\" --source-sql $B >/dev/null 2>&1; \
	echo new-site exit=\$? '(1 expected, R-1)'"
docker exec -e MYSQL_PWD="$RP" g56-perf-db mariadb -uroot -e "drop database if exists _g56perf1; create database _g56perf1 character set utf8mb4 collate utf8mb4_unicode_ci"
docker exec twob-dev-backend-1 cat "$B" | gunzip | docker exec -i -e MYSQL_PWD="$RP" g56-perf-db mariadb -uroot _g56perf1
echo "root import exit=$?"
U=$(docker exec -e MYSQL_PWD="$RP" g56-perf-db mariadb -uroot -N -e "select concat(\"'\",user,\"'@'\",host,\"'\") from mysql.user where user='_g56perf1'")
docker exec -e MYSQL_PWD="$RP" g56-perf-db mariadb -uroot -e "rename user $U to '_g56perf1'@'%'"
echo "user $U renamed to '_g56perf1'@'%' (§14.5)"
docker exec twob-dev-backend-1 bash -c 'bench --site g56-perf1.localhost set-config -p twob_g56_archive 1 >/dev/null &&
	bench --site g56-perf1.localhost set-config twob_admin_web_access allow >/dev/null &&
	bench --site g56-perf1.localhost disable-scheduler && bench --site g56-perf1.localhost migrate >/dev/null 2>&1; echo migrate exit=$?'
docker exec -e MYSQL_PWD="$RP" g56-perf-db mariadb -uroot -N -e "select 'triggers', definer, count(*) from information_schema.triggers where trigger_schema='_g56perf1' group by definer"
