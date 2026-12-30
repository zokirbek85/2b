#!/usr/bin/env bash
# G56 M4-2 measurement on the copy site g56-perf1.localhost only (code with D50: stock UPDATE copies keep the old
# row only). Uses evidence/g56-m4/scripts/measure.py and extras.py unchanged.
#   phase A: 10 warm runs of the 20k set, ABBA with / baseline   -> results-a.jsonl, size-a.json
#   phase B: archive table compressed on the copy only (ALTER TABLE ... ROW_FORMAT=COMPRESSED KEY_BLOCK_SIZE=8),
#            size of the same rows again, then 6 warm runs ABBA   -> results-b.jsonl, size-b.json
# Stops on a protection gap or under 3 GB free on the Mac disk.
set -u
cd "$(dirname "$0")/.."
M4=../g56-m4/scripts
py() { docker exec -i -w /home/frappe/frappe-bench/sites twob-dev-backend-1 ../env/bin/python - "$@" 2>&1 | grep -v RuntimeWarning; }
console() { printf 'import frappe; frappe.init("g56-perf1.localhost"); frappe.connect()\nfrom twob_core.ledger import archive as A\n%s\n' "$1" | py | tail -1; }

guard() {
	local g free
	g=$(console 'print(len(A.protection_gaps()))')
	[ "$g" = 0 ] || { echo "protection gaps ($g): stopped" >&2; exit 2; }
	free=$(df -g / | awk 'NR==2 {print $4}')
	[ "$free" -ge 3 ] || { echo "Mac disk free ${free} GB < 3 GB: stopped" >&2; exit 3; }
}

run() {  # out variant k
	local t0 t1 line
	guard
	t0=$(date +%s)
	line=$(py fifo20k "$2" "$3" < $M4/measure.py | tail -1)
	t1=$(date +%s)
	echo "{\"t0\": $t0, \"t1\": $t1, \"cache\": \"warm\", \"r\": $line}" >> "$1"
	echo "$(date +%T) $1 $2 k=$3 -> $(echo "$line" | cut -c1-150)"
}

size() {  # out
	py size < $M4/extras.py | tail -1 > "$1"
	echo "$(date +%T) size -> $(cut -c1-200 "$1")"
}

k=0
for v in with baseline baseline with with baseline baseline with with baseline; do k=$((k + 1)); run results-a.jsonl $v $k; done
size size-a.json
echo "$(date +%T) compress: $(console 'import time; t=time.time(); frappe.db.sql_ddl("alter table twob_g56_archive row_format=compressed key_block_size=8"); print("alter seconds", round(time.time()-t, 1), "gaps", A.protection_gaps())')"
size size-b.json
for v in with baseline baseline with with baseline; do k=$((k + 1)); run results-b.jsonl $v $k; done
size size-b-after.json
echo done
