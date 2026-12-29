#!/usr/bin/env bash
# G56 M4: ordinary posting latency, copy site g56-perf1.localhost only. Results: poster.jsonl.
# Idle: ABBA of "with" (protection on) and "without" (copy triggers dropped, setting 0 in the poster process),
# 100 receipts each. Concurrent: 60 receipts while a 20k repost runs ("with", then "baseline").
set -u
cd "$(dirname "$0")/.."
py() { docker exec -i -w /home/frappe/frappe-bench/sites twob-dev-backend-1 ../env/bin/python - "$@" 2>&1 | grep -v RuntimeWarning; }
console() { printf 'import frappe; frappe.init("g56-perf1.localhost"); frappe.connect()\nfrom twob_core.ledger import archive as A\n%s\n' "$1" | py | tail -1; }

idle() {  # label variant
	if [ "$2" = without ]; then console 'A.unprotect(); frappe.db.commit(); print("unprotected")'; fi
	py "$1" 100 $([ "$2" = without ] && echo without) < scripts/poster.py | tail -1 >> poster.jsonl
	if [ "$2" = without ]; then console 'A.protect(); frappe.db.commit(); print("gaps", A.protection_gaps())'; fi
	echo "$(date +%T) idle $1 done"
}

idle idle-with-1 with
idle idle-without-1 without
idle idle-without-2 without
idle idle-with-2 with

for v in with:15 baseline:16; do
	py fifo20k "${v%%:*}" "${v##*:}" < scripts/measure.py | tail -1 > concurrent-repost.tmp &
	RP=$!
	sleep 3
	py "during-${v%%:*}" 60 < scripts/poster.py | tail -1 >> poster.jsonl
	wait $RP
	echo "{\"concurrent_repost\": $(cat concurrent-repost.tmp)}" >> poster.jsonl
	echo "$(date +%T) concurrent ${v%%:*} done"
done
console 'print("final gaps", A.protection_gaps())'
echo done
