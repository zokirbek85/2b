# G57 — old-code negative control (2026-12-25)

Report: [G56_M1A_FINAL_ACCEPTANCE_REPORT.md §13](../../../docs/architecture/g56/G56_M1A_FINAL_ACCEPTANCE_REPORT.md).

The G57 tests run against the old G55 code (`d10a4b4`, blob `f8cee9a6`, md5 `961366cc`) and the new code (working tree, blob `b2bce162`, md5 `40bfa858`). Environment: temporary site `g57-nc1.localhost` on an isolated MariaDB 11.8 container `g57-nc-db`. Both were removed afterwards.

| File | Content |
|---|---|
| `01-setup.txt` | dump hash, failed `new-site` (1227), root import, site account, trigger owners after restore, masked site config |
| `00-module-check.txt` | which `audit.py` each run loaded (path, md5, readiness uses it) |
| `run-old.log`, `results-old.json` | 6 tests on the old code: 3 failed (02, 03, 06), 3 passed |
| `run-new.log`, `results-new.json` | 6 tests on the new code: 6 passed (06 with a real migrate of the temporary site) |
| `observe-old.json`, `observe-new.json` | cases A–D step by step, no assertions |
| `harness/` | the scratch copy of the tests, `observe.py`, and `harness-vs-repo.diff` (every difference from the repo tests) |
| `sites-before.tsv`, `sites-after.tsv` | fingerprints of the 24 DBs on `twob-dev-db-1`: identical |
| `a5-log-before.txt`, `a5-log-after.txt` | A5 log sizes and the events since the session start (read only) |

No passwords in these files (checked against all four).
