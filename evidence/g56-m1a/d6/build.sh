#!/bin/bash
# D-6 proof: fresh site on an isolated DB server, no seed script, then the payroll tests. Passwords are never printed.
cd /Users/zokir/Documents/Projects/2B
S=/private/tmp/claude-501/s/566968045456/scratchpad; N=d6-run1.localhost; RP=$(cat $S/d6/root_pw)
AP=$(grep '^ADMIN_PASSWORD=' deploy/dev/.env | cut -d= -f2-)
B="docker exec twob-dev-backend-1 bench --site $N"
echo "# D-6 fresh site $N on isolated container d6-db, code $(git log -1 --format=%h) + working tree, $(date '+%F %T %z')"
docker exec twob-dev-backend-1 test -e sites/$N && { echo "$N exists already"; exit 7; }
docker run -d --rm --name d6-db --label purpose=g56-d6-fixture-proof --network twob-dev_frappe_network -e MARIADB_ROOT_PASSWORD="$RP" mariadb:11.8 >/dev/null || exit 8
for i in $(seq 1 40); do docker exec -e MYSQL_PWD="$RP" d6-db mariadb -uroot -e "select 1" >/dev/null 2>&1 && break; sleep 2; done
echo "## new-site with erpnext and hrms"
docker exec twob-dev-backend-1 bench new-site $N --db-host d6-db --db-root-username root --db-root-password "$RP" --db-name _d6run1 --admin-password "$AP" --install-app erpnext --install-app hrms 2>&1 | grep -v "RuntimeWarning\|Updating\|\[=" | tail -4
$B execute frappe.db.set_single_value --args "['System Settings','time_zone','Asia/Tashkent']"
for app in twob_core twob_uz; do echo "## install-app $app"; $B install-app $app 2>&1 | grep -v "RuntimeWarning\|Updating\|\[=" | tail -2; done
$B set-config -p allow_tests True; $B set-config -p throttle_user_limit 1000; $B set-config twob_admin_web_access allow
echo "## migrate"; $B migrate 2>&1 | grep -v "RuntimeWarning\|Updating\|\[=" | tail -2
$B list-apps
export TWOB_SITE=$N
echo "## tests/c3"; .venv/bin/python -m pytest tests/c3 -q -p no:cacheprovider 2>&1 | tail -2
$B execute twob_core.setup.demo.install_reference_rules --kwargs "{'company': '2B Test Co'}" 2>&1 | tail -1
echo "## payroll data before the tests (no seed script was run)"
docker exec -i -e MYSQL_PWD="$RP" d6-db mariadb -uroot -N _d6run1 -e "select 'HLA submitted', count(*) from \`tabHoliday List Assignment\` where docstatus=1; select 'Salary Structure', count(*) from \`tabSalary Structure\`"
echo "## the two payroll test files that failed 99 times on a fresh site"
.venv/bin/python -m pytest tests/policy/test_payroll.py tests/policy/test_change_history.py -q -p no:cacheprovider -rfE 2>&1 | tail -15
echo "## who submitted the HLA and the salary structure; refusals of Administrator"
docker exec -i -e MYSQL_PWD="$RP" d6-db mariadb -uroot -N _d6run1 -e "select name, owner, modified_by, docstatus from \`tabHoliday List Assignment\`; select name, owner, modified_by, docstatus from \`tabSalary Structure\`; select action, count(*) from \`tabTwoB Approval Log\` where action like '%Refused%' group by action"
echo "# finished $(date '+%F %T')"
