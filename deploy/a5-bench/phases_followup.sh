#!/usr/bin/env bash
# A5 follow-up run (harness v2) against twob-a5-bench only:
# - mariadb-slap micro-benchmark re-run (the first run failed: --pre-query ran before the schema was
#   selected, "No database selected"; the table is now schema-qualified)
# - suite with audit on and migrate, re-measured with the CSV-aware parser (truncation, failed statements,
#   bytes per user) and the completeness check against the Com_* counters
set -uo pipefail
cd "$(dirname "$0")/../.."
set -a; . "$A5_WORK/a5.env"; set +a
export A5_OUT="${A5_OUT:-evidence/sprint-1.3/a5-benchmark-v2.jsonl}"
M="python3 deploy/a5-bench/measure_v2.py"
export TWOB_BASE=http://127.0.0.1:8093 TWOB_BACKEND_CONTAINER=twob-a5-bench-backend-1 TWOB_DB_CONTAINER=twob-a5-bench-db-1
SUITE=(.venv/bin/python -m pytest tests -q -p no:cacheprovider --ignore=tests/policy/test_ui_approval_panel.py)
DBN=$(python3 -c "import json;print(json.load(open('$A5_WORK/sites/dev.localhost/site_config.json'))['db_name'])")
DBP=$(python3 -c "import json;print(json.load(open('$A5_WORK/sites/dev.localhost/site_config.json'))['db_password'])")
SLAP=(docker exec -e MYSQL_PWD="$DBP" twob-a5-bench-db-1 mariadb-slap -u"$DBN" -h127.0.0.1 --create-schema="$DBN"
      --concurrency=8 --iterations=3 --number-of-queries=24000 --delimiter=";"
      --pre-query="CREATE TABLE IF NOT EXISTS \`$DBN\`.a5_slap (id int auto_increment primary key, v varchar(200), n int)"
      --query="INSERT INTO \`$DBN\`.a5_slap(v,n) VALUES (REPEAT('x',150),1);UPDATE \`$DBN\`.a5_slap SET n=n+1 WHERE id=1;DELETE FROM \`$DBN\`.a5_slap WHERE id>100000000")
for i in 1 2; do
  $M slap off -- "${SLAP[@]}"
  $M slap on -- "${SLAP[@]}"
done
$M suite on -- "${SUITE[@]}"
$M migrate on -- docker exec twob-a5-bench-backend-1 bench --site dev.localhost migrate
echo FOLLOWUP-DONE
