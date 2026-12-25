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