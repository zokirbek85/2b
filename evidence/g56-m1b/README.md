# G56 M1-B′ evidence (2026-12-26)

Control layer of the ledger archive, on the test site `g56-core-run1.localhost` only. Report: [G56_M1B_IMPLEMENTATION_REPORT.md](../../docs/architecture/g56/G56_M1B_IMPLEMENTATION_REPORT.md).

| File | What |
|---|---|
| `integration-results.json` | Tests 20–29 (tests/g56_core/test_m1b_runs.py): before, operation, expected, actual, DB evidence, PASS / FAIL; from the last full run |
| `mutation-check.txt`, `scripts/mutation.py` | Each protection removed from `ledger/runs.py`, its test run, file restored and compared (6 of 6 caught, all restored identically) |
| `full-run.log`, `full-run.sh` | Final full regression: in-bench 160 + 114 + 2 OK; API 950 passed, 0 failed, 23 skipped |
| `full-run-1.log` | First full regression: 2 failures (M1-A′ test_17 and test_18), fixed as the report §7 describes |
| `sites-before.tsv`, `sites-after.tsv`, `scripts/fingerprints.sh` | Read-only fingerprints of the 24 site DBs before migrate and after the last run |
| `sites-after-ple.tsv` | The same after test_30 (added after D48): only the test site changed |

No password is in these files; the scripts read the DB root password from `deploy/dev/.env` at run time.
