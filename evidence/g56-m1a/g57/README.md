# G57 evidence: owner check and rebind for the G55 audit-trail triggers

Date: 2026-12-23. Test site only: `g56-core-run1.localhost` (DB `_727c5b910106a5c0`). Uncommitted.

## Change

`apps/twob_core/twob_core/audit.py`, the only code file changed:

- `_installed_triggers()` now also reads `definer`.
- New `_me()`: `current_user()`.
- New `_trigger_state()`: for each trigger, either in order, `missing` (absent or different), or the foreign owner.
- `protection_gaps()` keeps its old message for a missing or different trigger, and adds one for a foreign owner:
  `the audit trail trigger <name> belongs to <owner>, not to <site account>: run migrate`.
- `protect()` recreates a trigger also when its owner is foreign. The trigger then belongs to the site's account.
- Nothing else changed. `readiness.problems()`, `audit.record_damage()` and `daily_verify` use `protection_gaps()` and so report the new case.

The code directory is shared by all dev sites, so they load the new code. Only the test site was migrated. Before the change I checked that on every existing site the G55 triggers belong to the site's own account, so the new check reports no false gap there. Two sites (`_ac2e…`, `_c71d…`) have accounts bound to host `172.23.0.7`, and their triggers carry exactly that owner.

## Tests: `tests/g57/test_g57_audit_owner.py`, 6 of 6 PASS

Run on 2026-12-23 as `tests/g56_core/test_g57_audit_owner.py` (results: `../integration-results.json`, entries `test_g57_*`). On 2026-12-25, for the commit, the tests moved to `tests/g57/` with their own helpers (`g57_lib.py`, `conftest.py`), so they no longer need the M1-A′ helpers. They run only when `TWOB_SITE` and `TWOB_G57_SITE` name the same throw-away site. Same assertions. The one change: test 04 takes the site account from `current_user()` instead of `<db>@%`. Rerun on `g56-core-run1`: 6 of 6 PASS ([run-tests-g57.log](run-tests-g57.log), [results-tests-g57.json](results-tests-g57.json)). Negative control against the old code: [../g57-nc/](../g57-nc/README.md).

| Test | Shows |
|---|---|
| 01 | In order: no gap, both owners equal the site account, UPDATE and DELETE refused by 2B (1644) |
| 02 | Owner `root@localhost`: gap names it; UPDATE still refused by 2B; `protect()` rebinds |
| 03 | Owner that does not exist (`g57_ghost@%`): DELETE fails with **1449** ("definer does not exist"), not with the 2B refusal, and the row is kept. Gap, `readiness.problems()` and the audit damage entry written by `audit.record_damage()` name the missing owner. `protect()` rebinds and the 2B refusal is back |
| 04 | Body that does nothing (same owner): old G55 message, unchanged behaviour; `protect()` repairs |
| 05 | `protect()` with everything in order recreates nothing (`created` unchanged) |
| 06 | Foreign and missing owners, then `bench migrate`: both rebound, no gap |

**Not run:** the same tests against the old code (HEAD). The temporary switch back to the old `audit.py` was refused by the session's permission check. Tests 02, 03 and 06 assert the owner gap or the rebind, which the old code does not have (`audit.py` at HEAD, lines 146–157), so they would fail there. That is inferred, not run.

## Full regression with the change: [g57-full-run.log](g57-full-run.log)

- In-bench: twob_core 160, twob_uz 114, twob_ui 2, all OK. They include the existing G55 tests in `test_audit_immutability.py`.
- HTTP/browser: **944 passed, 2 failed, 23 skipped**. 944 = 938 + the 6 G57 tests.
- **The 2 failures are not caused by G57:** `test_direct_database_access_is_written_to_the_db_audit_log` and `test_application_db_user_changes_are_audited_but_selects_are_not`.
  - Both `grep` the MariaDB audit log. The current log file contains a block of 2,166 NUL bytes between 10:33:26 and 11:04:06 UTC, left by the unclean Mac reboot at about 16:01 local.
  - `grep` then prints only "binary file matches", so the tests see no lines. A manual probe shows the statements are logged (root DDL at 11:29:25).
  - The A5 log entries of those ~30 minutes are lost.
  - Both tests passed in the run before the reboot (`../acceptance-full-run.log`).
  - Nothing was repaired. The log rotates at 100 MB (it was at 97.3 MB) and then starts a clean file.

## Other sites

Fingerprint of all 24 DBs, [sites-after-g57.tsv](sites-after-g57.tsv), against `../restore-b/sites-after-variant-b.tsv`. Only the test site changed (regression data: GL, PLE, APLE, SLE, audit entries). Its triggers and owners are unchanged. The other 23 sites are identical.
