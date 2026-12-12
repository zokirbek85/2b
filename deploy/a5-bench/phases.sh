#!/usr/bin/env bash
# A5 benchmark sequence against twob-a5-bench only (see measure.py). Usage: A5_WORK=... deploy/a5-bench/phases.sh
set -uo pipefail
cd "$(dirname "$0")/../.."
set -a; . "$A5_WORK/a5.env"; set +a
export A5_OUT="${A5_OUT:-evidence/sprint-1.3/a5-benchmark.jsonl}"
M="python3 deploy/a5-bench/measure.py"
# the API suite pointed at the temporary environment (the UI test is excluded: it is bound to the dev port)
export TWOB_BASE=http://127.0.0.1:8093 TWOB_BACKEND_CONTAINER=twob-a5-bench-backend-1 TWOB_DB_CONTAINER=twob-a5-bench-db-1
export TWOB_PERF_CONTAINERS=twob-a5-bench-backend-1,twob-a5-bench-db-1,twob-a5-bench-worker-1
SUITE=(.venv/bin/python -m pytest tests -q -p no:cacheprovider --ignore=tests/policy/test_ui_approval_panel.py)
DBN=$(python3 -c "import json;print(json.load(open('$A5_WORK/sites/dev.localhost/site_config.json'))['db_name'])")
DBP=$(python3 -c "import json;print(json.load(open('$A5_WORK/sites/dev.localhost/site_config.json'))['db_password'])")
SLAP=(docker exec -e MYSQL_PWD="$DBP" twob-a5-bench-db-1 mariadb-slap -u"$DBN" -h127.0.0.1 --create-schema="$DBN"
      --concurrency=8 --iterations=3 --number-of-queries=24000 --delimiter=";"
      --pre-query="CREATE TABLE IF NOT EXISTS a5_slap (id int auto_increment primary key, v varchar(200), n int)"
      --query="INSERT INTO a5_slap(v,n) VALUES (REPEAT('x',150),1);UPDATE a5_slap SET n=n+1 WHERE id=1;DELETE FROM a5_slap WHERE id>1000000")
$M idle on --seconds 600
$M idle off --seconds 300
for i in 1 2; do
  $M suite off -- "${SUITE[@]}"
  $M suite on -- "${SUITE[@]}"
done
for i in 1 2; do
  $M slap off -- "${SLAP[@]}"
  $M slap on -- "${SLAP[@]}"
done
TWOB_PERF_SLIPS=200 $M payroll200 off -- .venv/bin/python -m pytest tests/policy/test_payroll_scale.py -q -s -p no:cacheprovider
TWOB_PERF_SLIPS=200 $M payroll200 on -- .venv/bin/python -m pytest tests/policy/test_payroll_scale.py -q -s -p no:cacheprovider
$M migrate on -- docker exec twob-a5-bench-backend-1 bench --site dev.localhost migrate
echo PHASES-DONE
