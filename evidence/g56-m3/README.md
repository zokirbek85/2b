# G56 M3 and M2: proof app removed from ui-run1, proof code moved to poc/ (2026-12-25)

PO permissions: "m2ni boshla" (M2) and "m3ga ruxsat" (M3, with the proof archive kept on `ui-run1` as frozen evidence). The steps follow [G56_CORE_MIGRATION_PLAN.md](../../docs/architecture/g56/G56_CORE_MIGRATION_PLAN.md) §13. The M1-A′ archive was **not** switched on on `ui-run1`; that is a separate decision (M5).

## M3 on ui-run1.localhost

**Steps** ([scripts/steps.sh](scripts/steps.sh), the same script for the rehearsal and the real run):
1. Maintenance mode on, and the site's scheduler off.
2. Seal and verify the proof archive: 475 rows, all sealed, `verify` ok.
3. `twob_ledger.archive.unprotect()`: drops only the 8 proof triggers on the 4 ledger tables. The 12 refusal triggers on the proof's own 6 tables stay, so the archive is frozen and unchangeable.
4. `bench --site ui-run1.localhost remove-from-installed-apps twob_ledger`. This changes only the installed-apps list and runs none of the app's hooks; it is recorded in the audit trail as `APL-2026-019085` ([07](07-ui-run1-audit-entries.txt)).
5. `migrate`.
6. Ten checks (all PASS, [05](05-ui-run1-steps.log)):
   - app not installed;
   - no proof trigger left on the ledger tables;
   - 12 refusal triggers kept;
   - proof tables identical (counts and content hashes);
   - archive hash identical;
   - `verify` reports only the 8 deliberately removed triggers: no changed row, no broken seal, none unsealed;
   - G55 gaps empty;
   - M1-A′ archive still off;
   - GL and SLE unchanged.
7. Writes, rolled back: a GL change is no longer copied (archive 475 → 475), and the archive still refuses change (1644).
8. Scheduler and site back on; `ping` ok.
9. `twob_ledger` removed from the bench's `sites/apps.txt`; bench commands and `frappe.get_all_apps()` work ([06](06-apps-txt.txt)).

**Rehearsal first**, on a root-restored copy of the same day's backup, on the isolated container `m3r-db` ([02](02-rehearsal-setup.txt), [03](03-rehearsal-steps.log)):
- **Same result**, plus login and REST reads on the copy.
- **Difference from the real run:** on the copy, the proof triggers were first bound to the copy's DB account, by pointing `PROOF_SITE` at the copy in memory (the proof's `protect()` works on `ui-run1` only).
- **Check 6 corrected after the first run:** it was first defined as "proof verify ok", which cannot hold once the ledger triggers are removed on purpose. It was recomputed from the saved states ([scripts/checks.py](scripts/checks.py)); the real run used the corrected check.
- **Cleanup:** the copy and its container were removed afterwards.

**Rollback point:**
- Backup `20261225_105406-ui-run1_localhost-database.sql.gz` (sha256 `7c7afaa0…7dd573`) and the config backup, on `ui-run1`.
- `apps.txt.before-m3` in the same folder ([04](04-ui-run1-backup.txt)).

**After M3:**
- **Other sites:** the 24 DB fingerprints differ only for `ui-run1` (triggers, installed apps, one audit entry); the other 23 are identical ([sites-before.tsv](sites-before.tsv), [sites-after.tsv](sites-after.tsv)).
- **C3 smoke tests** on `ui-run1`: 10/10 ([08](08-ui-run1-c3.txt)).
- **8 draft reposts:** `ui-run1` has 8 draft Repost Item Valuation documents left by the proof tests ([00](00-ui-run1-reposts.txt)). ERPNext processes only submitted ones, so they never run.

**What changes on ui-run1:**
- The proof's in-memory D18 exception for recorded repost runs is gone, and so is its late-entry control. Reposts that must rewrite GL rows now fail and roll back under D18, as on every other dev site (decision L9 is still open).
- The ledger rows of `ui-run1` are no longer copied into any archive until M1-A′ is switched on there.

## M2: proof code moved to poc/

- **Copy:** `poc/g56-ledger-proof/` (commit `a3d6a8e`, byte-identical, `CHECKSUMS.txt`).
- **Originals removed:** `apps/twob_core/twob_ledger/`, `tests/g56/` and `scripts/g56_benchmark.py`. Afterwards `import twob_ledger` fails in the bench, and no site lists the app.
- **One dependency found:** `tests/g56_core/test_m1a_repost.py` loaded 9 helper functions from `tests/g56/g56_lib.py`. They were moved verbatim, each function checked identical, to `tests/g56_core/stock_lib.py`. The test passes on `g56-core-run1` with the moved helpers ([09](09-m1a-repost-test.txt)). Its new record is kept here ([09 record](09-m1a-repost-test-record.json)); the committed acceptance file `evidence/g56-m1a/integration-results.json` was restored unchanged.
- **Verifying the frozen proof archive** on `ui-run1` now needs the code from `poc/g56-ledger-proof/twob_ledger/archive.py`, loaded by path.
