#!/usr/bin/env bash
# TEMPORARY A5 measurement environment (D20/D21). Usage:
#   deploy/a5-bench/bench.sh up        create twob-a5-bench from a copy of the dev site (dev is only read)
#   deploy/a5-bench/bench.sh check     show that everything in the project is A5-only (before removal)
#   deploy/a5-bench/bench.sh down      remove the project, its volumes and the local copy
# Secrets (generated root password, the copied site config) stay in $A5_WORK, never in git.
set -euo pipefail
cd "$(dirname "$0")"
P=twob-a5-bench
A5_WORK="${A5_WORK:?set A5_WORK to a private scratch directory}"
DEV_DB=twob-dev-db-1
DEV_BACKEND=twob-dev-backend-1
SITE=dev.localhost
mkdir -p "$A5_WORK"
ENVF="$A5_WORK/a5.env"
[[ -f "$ENVF" ]] || echo "A5_DB_ROOT_PASSWORD=$(openssl rand -hex 24)" > "$ENVF"
set -a; . "$ENVF"; . ../dev/.env; set +a   # dev .env only for reading the dev DB (root, read-only dump)
dc() { docker compose -p "$P" --env-file "$ENVF" -f compose.yml "$@"; }
a5sql() { docker exec -i -e MYSQL_PWD="$A5_DB_ROOT_PASSWORD" "$P-db-1" mariadb -uroot "$@"; }

case "${1:-}" in
up)
  dc up -d db redis-cache redis-queue
  until a5sql -e "select 1" >/dev/null 2>&1; do sleep 2; done
  rm -rf "$A5_WORK/sites"; docker cp "$DEV_BACKEND:/home/frappe/frappe-bench/sites" "$A5_WORK/sites"
  rm -rf "$A5_WORK/sites/vanilla.localhost"
  python3 - "$A5_WORK/sites" <<'EOF'
import json, sys, pathlib
p = pathlib.Path(sys.argv[1]) / "common_site_config.json"
c = json.loads(p.read_text())
c.update(db_host="db", db_port=3306, redis_cache="redis://redis-cache:6379", redis_queue="redis://redis-queue:6379",
         redis_socketio="redis://redis-queue:6379")
p.write_text(json.dumps(c, indent=1))
EOF
  DBN=$(python3 -c "import json;print(json.load(open('$A5_WORK/sites/$SITE/site_config.json'))['db_name'])")
  DBP=$(python3 -c "import json;print(json.load(open('$A5_WORK/sites/$SITE/site_config.json'))['db_password'])")
  a5sql -e "CREATE DATABASE IF NOT EXISTS \`$DBN\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
            CREATE USER IF NOT EXISTS '$DBN'@'%' IDENTIFIED BY '$DBP';
            GRANT ALL PRIVILEGES ON \`$DBN\`.* TO '$DBN'@'%'; FLUSH PRIVILEGES;"
  # consistent read-only snapshot of the dev site database (InnoDB, no table locks)
  docker exec -e MYSQL_PWD="$DB_ROOT_PASSWORD" "$DEV_DB" mariadb-dump -uroot --single-transaction --quick \
    --routines --triggers --events "$DBN" | a5sql "$DBN"
  dc run --rm --no-deps --user root -v "$A5_WORK/sites:/src:ro" --entrypoint bash backend \
    -c "cd /src && tar --exclude=./assets -cf - . | tar --no-same-owner -xf - -C /home/frappe/frappe-bench/sites; chown -R \"\$(id -u frappe):\$(id -g frappe)\" /home/frappe/frappe-bench/sites"
  dc up -d backend worker scheduler
  until curl -fs -H "Host: $SITE" http://127.0.0.1:8093/api/method/ping >/dev/null; do sleep 2; done
  echo "twob-a5-bench up: http://127.0.0.1:8093 (Host: $SITE), DB $DBN"
  ;;
check)
  echo "== containers of project $P (label twob.purpose)"
  docker ps -a --filter "label=com.docker.compose.project=$P" --format '{{.Names}}\t{{.Label "twob.purpose"}}\t{{.Mounts}}'
  echo "== volumes of project $P"
  docker volume ls --filter "label=com.docker.compose.project=$P" --format '{{.Name}}'
  echo "== networks of project $P"
  docker network ls --filter "label=com.docker.compose.project=$P" --format '{{.Name}}'
  echo "== mounts that are not a5 volumes or the read-only app code"
  for c in $(docker ps -aq --filter "label=com.docker.compose.project=$P"); do
    docker inspect -f '{{.Name}}{{range .Mounts}} | {{.Type}} {{.Source}} -> {{.Destination}} rw={{.RW}}{{end}}' "$c"
  done | tr '|' '\n' | grep -v -e "twob-a5-bench_a5-" -e "apps/twob_core -> .* rw=false" -e "apps/twob_uz -> .* rw=false" \
    -e "^/twob-a5-bench" -e "^ *$" || echo "(none)"
  echo "== other containers on network ${P}_a5net"
  docker network inspect "${P}_a5net" -f '{{range .Containers}}{{.Name}} {{end}}' 2>/dev/null | tr ' ' '\n' | grep -v "^$P-" | grep -v '^$' || echo "(none)"
  ;;
down)
  dc down -v --remove-orphans
  rm -rf "$A5_WORK/sites" "$ENVF"
  ;;
*) echo "usage: $0 up|check|down"; exit 2 ;;
esac
