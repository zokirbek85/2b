cd /Users/zokir/Documents/Projects/2B; N=$1; TWOB=$2
set -a; . deploy/dev/.env; set +a
B="docker exec twob-dev-backend-1 bench --site $N"
docker exec -e RP="$DB_ROOT_PASSWORD" -e AP="$ADMIN_PASSWORD" -e N=$N twob-dev-backend-1 bash -c 'bench new-site --mariadb-user-host-login-scope="%" --admin-password="$AP" --db-root-username=root --db-root-password="$RP" --install-app erpnext --install-app hrms $N && bench --site $N set-config allow_tests true' 2>&1 | grep -v "^Updating\|RuntimeWarning\|\[" | tail -3
$B execute frappe.db.set_single_value --args "['System Settings','time_zone','Asia/Tashkent']"; $B clear-cache
[ "$TWOB" = 1 ] && { $B install-app twob_core 2>&1 | tail -2; $B install-app twob_uz 2>&1 | tail -2; }
DB=$(docker exec twob-dev-backend-1 python3 -c "import json;print(json.load(open('/home/frappe/frappe-bench/sites/$N/site_config.json'))['db_name'])")
docker exec -e MYSQL_PWD="$DB_ROOT_PASSWORD" twob-dev-db-1 mariadb -uroot -e "REVOKE EVENT ON \`$DB\`.* FROM '$DB'@'%'"
$B list-apps; curl -s -o /dev/null -w "%{http_code}\n" -H "Host: $N" http://127.0.0.1:8092/api/method/ping
