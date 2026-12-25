#!/bin/bash
# G56 M3 steps on one site (SITE). The same script for the rehearsal copy and for ui-run1. Prints evidence; no passwords.
set -u
SITE=$1; B="docker exec twob-dev-backend-1 bench --site $SITE"
con(){ docker exec -i -e SITE=$SITE -w /home/frappe/frappe-bench/sites twob-dev-backend-1 ../env/bin/python - 2>&1 | grep -v RuntimeWarning; }
st(){ docker exec -e SITE=$SITE -w /home/frappe/frappe-bench/sites twob-dev-backend-1 ../env/bin/python /tmp/m3_state.py 2>/dev/null | tail -1; }
echo "# M3 on $SITE, $(date '+%F %T %z')"
echo "## 1. maintenance mode on, scheduler of this site off"
$B set-maintenance-mode on 2>&1 | tail -1; $B disable-scheduler 2>&1 | grep -v RuntimeWarning | tail -1
echo "## 2. seal and verify the proof archive"
con <<'P'
import os, json, frappe
frappe.init(os.environ["SITE"]); frappe.connect()
from twob_ledger import archive as P
sealed = P.seal(); frappe.db.commit()
print(json.dumps({"sealed_now": sealed, "verify": P.verify(), "gaps": P.protection_gaps()}, default=str))
P
st > /private/tmp/claude-501/s/566968045456/scratchpad/m3/before_$SITE.json; echo "state before removal: $(python3 -c "import json;d=json.load(open('/private/tmp/claude-501/s/566968045456/scratchpad/m3/before_$SITE.json'));print(d['proof_verify'], len(d['triggers_proof_on_ledgers']), 'ledger triggers', d['installed_apps'][-1])")"
echo "## 3. remove the 8 proof triggers on the ledger tables (archive and its refusal triggers stay)"
con <<'P'
import os, json, frappe
frappe.init(os.environ["SITE"]); frappe.connect()
from twob_ledger import archive as P
P.unprotect(); frappe.db.commit()
left = frappe.db.sql("select trigger_name from information_schema.triggers where trigger_schema=database() and trigger_name in %s", [tuple(n for n, v in P.wanted_triggers().items() if v[0].startswith("tab"))])
print(json.dumps({"ledger_triggers_left": [r[0] for r in left]}))
P
echo "## 4. remove twob_ledger from the installed apps, without its hooks"
$B remove-from-installed-apps twob_ledger 2>&1 | grep -v RuntimeWarning | tail -2
echo "## 5. migrate"
$B migrate 2>&1 | grep -v "RuntimeWarning\|Updating\|\[=" | tail -2
echo "## 6. checks"
st > /private/tmp/claude-501/s/566968045456/scratchpad/m3/after_$SITE.json
python3 - "$SITE" <<'P'
import json, sys
s = sys.argv[1]; b = json.load(open(f"/private/tmp/claude-501/s/566968045456/scratchpad/m3/before_{s}.json")); a = json.load(open(f"/private/tmp/claude-501/s/566968045456/scratchpad/m3/after_{s}.json"))
checks = {
 "twob_ledger not installed": "twob_ledger" not in a["installed_apps"],
 "no proof trigger on the ledger tables": a["triggers_proof_on_ledgers"] == [],
 "proof refusal triggers kept (12)": a["triggers_proof_own_tables"] == b["triggers_proof_own_tables"] and len(a["triggers_proof_own_tables"]) == 12,
 "proof tables identical (counts and content)": a["proof_tables"] == b["proof_tables"],
 "proof archive hash identical": a["proof_archive_hash"] == b["proof_archive_hash"],
 "proof verify before: ok, all sealed": b["proof_verify"]["ok"] and b["proof_verify"]["unsealed"] == 0,
 "proof verify after: same rows, none unsealed, only the 8 removed ledger triggers reported": a["proof_verify"]["rows"] == b["proof_verify"]["rows"] and a["proof_verify"]["unsealed"] == 0
   and sorted(a["proof_verify"]["problems"]) == sorted(f"trigger {n} is missing or different" for n in b["triggers_proof_on_ledgers"]),
 "G55 gaps empty": a["g55_gaps"] == [],
 "G56 core archive still off (not part of M3)": a["g56_core_enabled"] is False and a["triggers_g56_core"] == [],
 "GL and SLE unchanged": a["gl"] == b["gl"] and a["sle"] == b["sle"],
}
for k, v in checks.items(): print(("PASS " if v else "FAIL ") + k)
print("ALL PASS" if all(checks.values()) else "SOME FAILED")
P
echo "## 7. writes: a GL change is no longer copied to the frozen archive; the archive still refuses change (all rolled back)"
con <<'P'
import os, json, frappe
frappe.init(os.environ["SITE"]); frappe.connect()
q = lambda s, *v: frappe.db.sql(s, v)
n0 = q("select count(*) from twob_ledger_archive")[0][0]
gl = q("select name from `tabGL Entry` where is_cancelled=0 order by name limit 1")[0][0]
q("update `tabGL Entry` set debit = debit + 1, debit_in_account_currency = debit_in_account_currency + 1 where name=%s", gl)
n1 = q("select count(*) from twob_ledger_archive")[0][0]; frappe.db.rollback()
try:
    q("update twob_ledger_archive set op = op where id = (select min(id) from (select id from twob_ledger_archive) x)"); r = "changed"
except Exception as e:
    r = str(e)[:90]
frappe.db.rollback()
print(json.dumps({"archive_rows_before_after_gl_update": [n0, n1], "archive_update": r}))
P
echo "## 8. scheduler of this site on, maintenance mode off"
$B enable-scheduler 2>&1 | grep -v RuntimeWarning | tail -1; $B set-maintenance-mode off 2>&1 | tail -1
docker exec twob-dev-backend-1 curl -s -m 20 -H "Host: $SITE" http://localhost:8000/api/method/ping; echo
echo "# finished $(date '+%F %T')"
