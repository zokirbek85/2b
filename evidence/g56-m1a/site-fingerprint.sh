#!/bin/bash
# Read-only fingerprint of every dev site DB. Usage: fingerprint.sh out.tsv
set -e
PW=$(grep -E '^DB_ROOT_PASSWORD=' /Users/zokir/Documents/Projects/2B/deploy/dev/.env | cut -d= -f2-)
q() { docker exec -i -e MYSQL_PWD="$PW" twob-dev-db-1 mariadb --force -uroot -N -B "$@"; }
DBS=$(q -e "select schema_name from information_schema.schemata where schema_name like '\\_%' order by 1")
for db in $DBS; do
  q "$db" <<SQL | tr '\n' '\t'
select '$db';
select count(*) from information_schema.tables where table_schema=database();
select coalesce(group_concat(concat(trigger_name,'@',definer,'#',left(md5(action_statement),8)) order by trigger_name),'-') from information_schema.triggers where trigger_schema=database();
select coalesce(group_concat(table_name order by table_name),'-') from information_schema.tables where table_schema=database() and table_name like 'twob\\_%';
select concat(count(*),'/',coalesce(sum(debit),0),'/',coalesce(sum(credit),0),'/',coalesce(md5(group_concat(name,debit,credit,is_cancelled order by name)),'-')) from \`tabGL Entry\`;
select concat(count(*),'/',coalesce(md5(group_concat(name,amount,delinked order by name)),'-')) from \`tabPayment Ledger Entry\`;
select concat(count(*),'/',coalesce(md5(group_concat(name,amount,delinked order by name)),'-')) from \`tabAdvance Payment Ledger Entry\`;
select concat(count(*),'/',coalesce(md5(group_concat(name,actual_qty,stock_value_difference,valuation_rate,is_cancelled order by name)),'-')) from \`tabStock Ledger Entry\`;
select concat(count(*),'/',coalesce(max(entry_hash),'-')) from \`tabTwoB Approval Log\`;
select coalesce((select defvalue from tabDefaultValue where parent='__default' and defkey='installed_apps' limit 1),(select group_concat(app_name order by idx) from \`tabInstalled Application\`));
SQL
  echo
done
