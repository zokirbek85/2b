# Audit clean site. Stage checks right after install, after migrate 1 and after migrate 2, before any test setup.
cd /Users/zokir/Documents/Projects/2B; N=audit-run1.localhost; A=/private/tmp/claude-501/s/566968045456/scratchpad/audit; G=/private/tmp/claude-501/s/566968045456/scratchpad/g55
set -a; . deploy/dev/.env; set +a
docker exec twob-dev-backend-1 test -e sites/$N && { echo "$N exists already"; exit 7; }
B="docker exec twob-dev-backend-1 bench --site $N"
stage(){ echo; echo "################ $1 ($(date +%T))"; docker exec -i -e SITE=$N twob-dev-backend-1 bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python -' < $A/base.py 2>&1 | grep -v RuntimeWarning
 printf "Administrator sign-in over the web (HTTP code, message): "; curl -s -H "Host: $N" -H "Connection: close" --data-urlencode usr=Administrator --data-urlencode "pwd=$ADMIN_PASSWORD" http://127.0.0.1:8092/api/method/login | head -c 300; echo; }
echo "# Security baseline audit: clean site $N, code $(git log -1 --format=%h -- apps), $(date '+%F %T')"
echo "# Created like the earlier test sites, but WITHOUT twob_admin_web_access until the three stage checks are done. allow_tests and throttle_user_limit are set for the tests."
docker exec -e RP="$DB_ROOT_PASSWORD" -e AP="$ADMIN_PASSWORD" -e N=$N twob-dev-backend-1 bash -c 'bench new-site --mariadb-user-host-login-scope="%" --admin-password="$AP" --db-root-username=root --db-root-password="$RP" --install-app erpnext --install-app hrms $N && bench --site $N set-config allow_tests true && bench --site $N set-config -p throttle_user_limit 1000' 2>&1 | grep -v "^Updating\|RuntimeWarning\|\[" | tail -3
$B execute frappe.db.set_single_value --args "['System Settings','time_zone','Asia/Tashkent']"
$B clear-cache
echo "## install-app twob_core"; $B install-app twob_core 2>&1 | grep -v RuntimeWarning | tail -3; echo "## install-app twob_uz"; $B install-app twob_uz 2>&1 | grep -v RuntimeWarning | tail -2
$B list-apps
DB=$(docker exec twob-dev-backend-1 python3 -c "import json;print(json.load(open('/home/frappe/frappe-bench/sites/$N/site_config.json'))['db_name'])")
echo "database $DB, own user $DB@%"; docker exec -e MYSQL_PWD="$DB_ROOT_PASSWORD" twob-dev-db-1 mariadb -uroot -e "REVOKE EVENT ON \`$DB\`.* FROM '$DB'@'%'"
bash $G/re.sh $N
stage "1. right after installation"
echo "## migrate 1"; $B migrate 2>&1 | grep -v "RuntimeWarning\|Updating\|^\[" | tail -3; bash $G/re.sh $N
stage "2. after migrate 1"
echo "## migrate 2"; $B migrate 2>&1 | grep -v "RuntimeWarning\|Updating\|^\[" | tail -3; bash $G/re.sh $N
stage "3. after migrate 2"
echo; echo "################ test setup as for the earlier full runs: twob_admin_web_access allow, reference rules, seed"
$B set-config twob_admin_web_access allow; bash $G/re.sh $N
export TWOB_SITE=$N; .venv/bin/python -m pytest tests/c3 -q -p no:cacheprovider 2>&1 | tail -2
$B migrate 2>&1 | tail -1
$B execute twob_core.setup.demo.install_reference_rules --kwargs "{'company': '2B Test Co'}" 2>&1 | tail -2
docker exec -i -w /home/frappe/frappe-bench/sites twob-dev-backend-1 ../env/bin/python - < <(sed "s/g45-test.localhost/$N/" $G/seed.py) 2>&1 | tail -3
$B execute twob_core.audit.verify_chain
