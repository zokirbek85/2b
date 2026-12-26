#!/bin/bash
# Fingerprint of every site DB on the 2B dev DB server (read only). One line per DB:
# db, tables, triggers (name@definer), GL rows/sum/hash of name+modified, SLE rows/hash, audit log rows/last hash,
# RIV rows/hash of name+status+modified. The root password is read from deploy/dev/.env and never printed.
set -u
cd "$(dirname "$0")/../../.."
PW=$(grep '^DB_ROOT_PASSWORD=' deploy/dev/.env | cut -d= -f2-)
q(){ docker exec -i -e MYSQL_PWD="$PW" twob-dev-db-1 mariadb -uroot -N -B -e "$1" 2>/dev/null; }
for db in $(q "select schema_name from information_schema.schemata where schema_name like '\\_%' order by 1"); do
  t=$(q "select count(*) from information_schema.tables where table_schema='$db'")
  trg=$(q "select coalesce(group_concat(concat(trigger_name,'@',definer) order by trigger_name),'-') from information_schema.triggers where trigger_schema='$db'" | md5sum | cut -c1-12)
  ntrg=$(q "select count(*) from information_schema.triggers where trigger_schema='$db'")
  gl=$(q "select concat(count(*),'/',coalesce(md5(group_concat(concat(name,modified,debit,credit) order by name)),'-')) from \`$db\`.\`tabGL Entry\`" || echo na)
  sle=$(q "select concat(count(*),'/',coalesce(md5(group_concat(concat(name,modified,stock_value_difference) order by name)),'-')) from \`$db\`.\`tabStock Ledger Entry\`" || echo na)
  log=$(q "select concat(count(*),'/',coalesce(max(creation),'-')) from \`$db\`.\`tabTwoB Approval Log\`" || echo na)
  riv=$(q "select concat(count(*),'/',coalesce(md5(group_concat(concat(name,status,modified) order by name)),'-')) from \`$db\`.\`tabRepost Item Valuation\`" || echo na)
  printf '%s\t%s\t%s:%s\t%s\t%s\t%s\t%s\n' "$db" "$t" "$ntrg" "$trg" "$gl" "$sle" "$log" "$riv"
done
