#!/usr/bin/env bash
# G56 M4 orchestration, run on the host. Touches only g56-perf1.localhost (database on g56-perf-db).
# Results: evidence/g56-m4/results.jsonl (one line per run), stats.csv (docker stats about every 2 s).
# Passwords: the root password for the cold restarts' readiness check is read from $ROOT_PW_FILE (scratch, never
# in evidence).
set -u
cd "$(dirname "$0")/.."
OUT=${OUT:-results.jsonl}
B=${B:-without}  # the comparison variant; series 2 (2026-12-29) uses B=baseline
SCRIPTS=scripts
: "${ROOT_PW_FILE:?}"

py() { docker exec -i -w /home/frappe/frappe-bench/sites twob-dev-backend-1 ../env/bin/python - "$@" 2>&1 | grep -v RuntimeWarning; }

wait_db() {
	for _ in $(seq 1 60); do
		docker exec -e MYSQL_PWD="$(cat "$ROOT_PW_FILE")" g56-perf-db mariadb -uroot -N -e "select 1" >/dev/null 2>&1 && return 0
		sleep 1
	done
	echo "g56-perf-db not ready" >&2; return 1
}

run() {  # set variant k cold
	local set=$1 variant=$2 k=$3 cold=$4 t0 t1 line
	if [ "$cold" = cold ]; then docker restart g56-perf-db >/dev/null; wait_db; fi
	t0=$(date +%s)
	line=$(py "$set" "$variant" "$k" < $SCRIPTS/measure.py | tail -1)
	t1=$(date +%s)
	echo "{\"t0\": $t0, \"t1\": $t1, \"cache\": \"$cold\", \"r\": $line}" >> $OUT
	echo "$(date +%T) $set $variant k=$k $cold -> $(echo "$line" | cut -c1-160)"
}

sampler() {
	while :; do
		docker stats --no-stream --format "{{.Name}},{{.CPUPerc}},{{.MemUsage}},{{.BlockIO}}" g56-perf-db twob-dev-backend-1 |
			sed "s/^/$(date +%s),/" >> stats.csv
	done
}

sampler & SPID=$!
trap 'kill $SPID 2>/dev/null' EXIT

gaps_ok() {  # stops the series when the copy site's protection is incomplete (for example after a killed run)
	local g
	g=$(echo 'from twob_core.ledger import archive as A
print(len(A.protection_gaps()))' | sed '1i\
import frappe; frappe.init("g56-perf1.localhost"); frappe.connect()' | py | tail -1)
	[ "$g" = 0 ] || { echo "protection gaps ($g): series stopped" >&2; exit 2; }
	# disk guard: the archive grows by about 80 MB per 20k-row repost; Docker's disk lives on the Mac disk
	local free
	free=$(df -g / | awk 'NR==2 {print $4}')
	[ "$free" -ge 3 ] || { echo "Mac disk free ${free} GB < 3 GB: series stopped" >&2; exit 3; }
}

ABBA=(with $B $B with with $B $B with with $B)
# RESUME=1: the series was cut by a Docker stop on 2026-12-26 after merged50x400 k=1 (see 04-restart-recovery.txt);
# continue with the rest of the merged set (new late-receipt days 7..11) and the 20k set.
if [ "${ONLY20K:-0}" = 1 ]; then
	:  # 2026-12-29: rebuilt copy site after the disk-full stop; only the 20k set is made and measured
elif [ "${RESUME:-0}" = 1 ]; then
	k=6
	for v in "${ABBA[@]:1:5}"; do k=$((k + 1)); gaps_ok; run merged50x400 $v $k warm; done
else
	for set in fifo1k fifo5k ma5k merged50x400; do
		k=0
		for v in "${ABBA[@]:0:6}"; do k=$((k + 1)); gaps_ok; run $set $v $k warm; done
	done
fi
# the 20k set: 10 warm runs, then 4 cold runs (the database restarted before each)
k=0
for v in "${ABBA[@]}"; do k=$((k + 1)); gaps_ok; run fifo20k $v $k warm; done
for v in with $B $B with; do k=$((k + 1)); gaps_ok; run fifo20k $v $k cold; done
echo done
