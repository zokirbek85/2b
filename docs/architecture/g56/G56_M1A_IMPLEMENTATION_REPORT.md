# G56 M1-A′: ledger archive copy layer, implementation report

Date: 2026-12-23. Order: "G56 M1-A′ — Copy Layer: Decision Clarification, Real Implementation and Verification" (Product Owner, 2026-12-23).

Scope: development only. The code was installed on one new throw-away site, `g56-core-run1.localhost`, and on no other site. Nothing is committed. Nothing here is approved for pilot or production.

Not in M1-A′, and not done: D18 exception, run registry, restart control, late-entry control and reports (all M1-B′). No change to D18, G55, C1, C2 or `twob_ledger`.

Evidence: [evidence/g56-m1a/](../../../evidence/g56-m1a/).

## 1. Result

- `twob_core` now has a working copy layer, [twob_core/ledger/archive.py](../../../apps/twob_core/twob_core/ledger/archive.py):
  - database triggers on GL Entry, Payment Ledger Entry, Advance Payment Ledger Entry and Stock Ledger Entry;
  - an insert-only archive;
  - a protection check that includes the trigger owner;
  - a seal chain anchored in the audit trail;
  - full verification;
  - hourly and daily jobs.
- It is active only where site config `twob_g56_archive` is set. Today that is only the test site.
- **21 of 21 G56 integration tests pass** on real MariaDB 11.8 with Frappe 16.65.0 and ERPNext 16.62.0. This covers the 15 cases of the order, plus a real ERPNext repost and the emergency switch.
- **Mutation check: 5 of 5 removed protections were detected** by their tests.
- **Full regression on the test site:**
  - in-bench: 160 of 160 (twob_core) and 114 of 114 (twob_uz) OK;
  - HTTP and browser: 825 passed, 3 failed, 98 errors, 36 skipped.
  - All 101 failures and errors come from the test site's setup, not from M1-A′ (section 6.3).
- **Real repost (D18 unchanged):** the repost fails as expected. GL is unchanged and has no copy, because the change and its copy were rolled back together. The 5 stock-row changes committed before the failure are all in the archive, with old and new values.
- **Other 22 sites:**
  - no install, migrate or G56 job;
  - ledger tables, triggers and their owners identical before and after.
  - The dev scheduler, which started together with Docker, wrote entries on them (section 7). That is not caused by M1-A′ code, but it is a consequence of my starting Docker.

## 2. G55 boundary (task step 2)

| Question | Answer [code] |
|---|---|
| How does `twob_core.audit.protection_gaps` work? | It reads the triggers of `tabTwoB Approval Log` only and compares event, timing and body with `twob_log_no_update` / `twob_log_no_delete` ([audit.py:146-149](../../../apps/twob_core/twob_core/audit.py#L146-L149)). It does **not** check the owner |
| Where are the G55 triggers made? | `audit.protect()` from `setup.policy.after_migrate` ([policy.py:249](../../../apps/twob_core/twob_core/setup/policy.py#L249)), under the migrating DB user |
| Can the owner of G56 triggers be checked without G55 code? | Yes: G56 reads its own triggers (`twob_g56_*`) and compares `definer` with `current_user()` |
| Do G56 and G55 triggers affect each other? | No. Different tables. The seal writes an audit entry through `log_event`, which is an INSERT; the G55 triggers refuse only UPDATE and DELETE |
| Risk for G55 in `after_migrate`? | `after_migrate` became a list; G55 `protect()` still runs first, inside `setup.policy.after_migrate`. G56 `protect()` runs after it and touches only `twob_g56_*` objects |

**Classification: A.** Implemented without touching G55 code. The missing owner check for the G55 triggers is still a G55 matter and needs its own permission (plan §16, item 2).

## 3. Files changed

| File | Change |
|---|---|
| `apps/twob_core/twob_core/ledger/__init__.py` | New (1 line) |
| `apps/twob_core/twob_core/ledger/archive.py` | New (356 lines): all of M1-A′ |
| `apps/twob_core/twob_core/hooks.py` | `after_install` and `after_migrate` became lists with `twob_core.ledger.archive.protect` added after the existing hook; `hourly_seal` added to hourly jobs and `daily_verify` to daily jobs |
| `apps/twob_core/twob_core/twob_core/doctype/twob_approval_log/twob_approval_log.json` | Two actions added to the `action` select: `Ledger Archive Sealed`, `Ledger Archive Damaged`; `modified` raised so migrate syncs it |
| `tests/g56_core/conftest.py`, `m1a_lib.py`, `test_m1a_archive.py`, `test_m1a_repost.py` | New tests. They run only when `TWOB_SITE=g56-core-run1.localhost` and are skipped everywhere else |
| `evidence/g56-m1a/*` | Logs, results, fingerprints, scripts |

Not touched: `admin_policy.py` (D18), `audit.py` (G55), `twob_ledger`, `tests/g56`, C1 and C2, ERPNext and Frappe.

## 4. What was built

### 4.1 Tables (plain tables, no DocType)

| Table | Content |
|---|---|
| `twob_g56_archive` | `src`, `op` (DELETE / UPDATE), `row_name`, `voucher_type`, `voucher_no`, `company`, `run` (from `@twob_run`, always NULL in M1-A′), `taken_at`, `db_user`, `conn`, `trg_version` (`g56-m1a-1`), `old_row` (full old row as JSON), `new_row` (full new row for UPDATE), `row_hash` (SHA-256 over all stored columns) |
| `twob_g56_seal` | `first_id`, `last_id`, `rows_sealed`, `prev_hash`, `seal_hash` (unique) |
| `twob_g56_seal_row` | `archive_id` (primary key, so a row can be sealed only once), `seal_id` |

### 4.2 Triggers (14)

| Trigger | Action |
|---|---|
| `twob_g56_<ledger>_delete`, BEFORE DELETE, on each of the four ledgers | Full old row copied in the same statement |
| `twob_g56_<ledger>_update`, BEFORE UPDATE | Old and new row copied, only if an accounting column changed. Bookkeeping columns (`name`, `modified`, `modified_by`, `to_rename`, `idx`, `_user_tags`, `_comments`, `_assign`, `_liked_by`) do not count. Text is compared as bytes. A new stock row valued for the first time is skipped (no earlier value), as in the proof |
| `twob_g56_{archive,seal,seal_row}_no_{update,delete}` | Refuse every UPDATE and DELETE |

- The trigger text is generated from the real columns at every `protect`. A column added by an ERPNext update makes the stored text "different", which is reported as a gap.
- Names differ from the proof (`twob_<ledger>_*`, `twob_ledger_*`), so both can exist side by side. **This changes plan M3:** the proof archive on `ui-run1` is no longer taken over table-for-table. M3 needs an adoption or read-only-keep step (section 9).

Checked against the running code in the container, not tags:
- GL and PLE are removed by query-builder DELETE (`erpnext/accounts/utils.py:1826-1838`);
- stock values are changed by query-builder UPDATE (`erpnext/stock/stock_ledger.py:1698-1716`).
- Versions: frappe 16.65.0, erpnext 16.62.0, hrms 16.60.3.

### 4.3 Functions

| Function | Behaviour |
|---|---|
| `enabled()` | Site config `twob_g56_archive` |
| `protect()` | Hook `after_install`, `after_migrate`. Creates missing tables; creates or replaces a trigger whose table, event, timing, body or owner differs. Never drops or empties a table, never touches a ledger row. Raises if a gap remains afterwards (fail closed: the migrate stops) |
| `protection_gaps()` | Empty only if all 14 triggers and 3 tables are exactly as required and owned by the current DB user. Also lists foreign triggers in the `twob_g56_` namespace. Not enabled → "not enabled", never "protected". Any exception → a gap |
| `seal()` | Commits the caller's transaction, then takes the named lock `twob_g56_seal`. Seals all committed unsealed rows: `seal = SHA-256(prev seal + row hashes in id order)`. Refuses to seal rows whose content no longer matches their hash (records damage instead). Writes audit entry `Ledger Archive Sealed` with seal, first/last id, row count, previous and new hash, and a row-check status |
| `verify()` | Protection gaps; every row hash; every seal against its rows and against the previous seal; every seal against its audit anchor; anchors whose seal is gone; sealed rows that are gone; seal rows whose seal is gone; rows waiting more than 2 hours for a seal. Errors are findings |
| `record_damage()` | Audit entry `Ledger Archive Damaged`, once per distinct set of findings |
| `hourly_seal()`, `daily_verify()` | Scheduler jobs; no-ops unless enabled. `daily_verify` writes one audit entry and one error log per new state of findings |
| `unprotect()` | Emergency only: drops the 8 copy triggers; archive, seals and the 6 refusal triggers stay. Not hooked, not whitelisted |

There are no whitelisted functions and no DocType, so the archive has no REST, list, report or import path. Reading it for users is M1-B′ / `twob_ui` (decision M1).

## 5. Integration tests (real MariaDB and Frappe)

All on `g56-core-run1.localhost`, final run: 21 passed. Per-test before / operation / expected / actual / DB evidence / PASS: [integration-results.json](../../../evidence/g56-m1a/integration-results.json).

| # | Order case | Test | Result |
|---|---|---|---|
| 1 | GL DELETE | `test_01`: deleted exactly like ERPNext (qb DELETE by voucher); one copy with every column | PASS |
| 2 | GL UPDATE | `test_01` (debit 100 → 150: old and new kept; change of `modified` / `_user_tags` only: no copy), `test_02` (case-only text change is copied) | PASS |
| 3 | PLE DELETE / UPDATE | `test_03` | PASS |
| 4 | APLE DELETE / UPDATE | `test_04` | PASS |
| 5 | SLE DELETE / UPDATE | `test_05` | PASS |
| 6 | Copy fails → change fails | `test_06`: (1) multi-row delete + rollback: 2 copies inside the transaction, 0 after; (2) archive insert made impossible: the delete is refused and both rows stay | PASS |
| 7 | Trigger removed | `test_07`: gap reported. Shown openly: a delete made while the trigger is missing is **not** copied; `protect` restores | PASS |
| 8 | Trigger text changed | `test_08`: one compared column removed → gap "different" | PASS |
| 9 | Wrong owner | `test_09`: trigger re-created as `root@%` → gap; `protect` re-creates it under the site user | PASS |
| 10 | Archive row changed | `test_10`: application UPDATE refused by the database; owner drops the refusal and edits the row → "content changed", one `Ledger Archive Damaged` entry for two daily runs; owner also recomputes the hash → "seal broken" | PASS |
| 11 | Row missing from the chain | `test_11`: owner deletes a sealed row → "sealed but missing"; owner deletes the last seal → "anchored seal missing" | PASS |
| 12 | Seal twice | `test_12`: 3 then 0; two parallel processes → 4 and 0; one audit entry per real seal; no row sealed twice | PASS |
| 13 | Scheduler repeated | `test_13`: `Scheduled Job Type.execute()` of both jobs, twice; jobs exist (Hourly, Daily) after migrate; with the setting off every function is a no-op and the check says "not enabled" | PASS |
| 14 | Companies | `test_14`: copies keep their own company; no DocType, no list access, no whitelisted function | PASS |
| 15 | Restore / DB user | `test_15`: dump keeps `DEFINER` of the site user; owner set to a user that does not exist → ledger DELETE refused with error 1449 (fail closed, row kept), gap reported, `protect` repairs, copy made | PASS |
| — | Every ledger has both triggers | `test_16` × 4 | PASS |
| — | Real ERPNext repost | `test_17`, section 5.1 | PASS |
| — | Emergency switch | `test_18`: `unprotect` removes the 8 copy triggers (8 gaps); archive and refusal triggers stay; `protect` restores | PASS |

### 5.1 Real repost (order section 6)

Case, with 2B users and approvals of `tests/policy`:
- receipt of 10, issue of 1, count to 3 (`MAT-RECO-2026-00001`, GL 60,000);
- then a late receipt at 09:00;
- `repost_entries()` run as Administrator, as the hourly job does.

| Check | Result |
|---|---|
| Repost Item Valuation | `Failed`: `AdminBusinessActionError: Administrator cannot submit business documents (GL Entry …)`. Expected: D18 unchanged |
| GL of the count | Same rows, still 60,000 / 60,000 |
| GL / PLE copies | 0. The GL chunk was rolled back, and its copies with it |
| Stock rows | Changed and committed before the GL phase (count now −90,000); **5 UPDATE copies** (two rows twice, as ERPNext updates them twice), the count's row with old −60,000 and new −90,000 |
| Archive after the run | No new verify finding |

This is today's defect, now with a complete copy of what changed. Stock and GL still disagree until M1-B′ (L9) lets the repost finish.

### 5.2 Mutation check

[mutation-check.txt](../../../evidence/g56-m1a/mutation-check.txt). Each protection was removed on the test site, then restored. The file was compared byte for byte with the original.

| Protection removed | Test that failed |
|---|---|
| Owner check in `protection_gaps` | `test_09`, `test_15` |
| Row hash check in `verify` | `test_10` |
| Audit anchor check in `verify` | `test_11` |
| Bookkeeping filter of the UPDATE trigger | `test_01` |
| GL delete trigger copies nothing | `test_01` |

The named lock of `seal` was not mutation-tested: a race is not reproducible on demand. Its effect is covered by the seal-row primary key, which makes a double seal fail rather than succeed.

## 6. Test site and regression

### 6.1 Site

- `g56-core-run1.localhost`, DB `_727c5b910106a5c0`; the name was checked free first.
- Apps: frappe, erpnext, hrms, twob_core; twob_uz was added before the regression, as on `dev.localhost`. No twob_ui.
- The `EVENT` privilege was revoked from its DB user, as for earlier test sites.
- Site config: `allow_tests`, `throttle_user_limit 1000` and `twob_admin_web_access allow` (needed by the HTTP tests, as on earlier test sites); `twob_g56_archive 1`.
- Test data: company `2B Test Co` from `tests/c3`. Company `2B Second Co` was created in the console with `in_setup_wizard`, the method of `twob_uz/tests/chart_company.py`.
- Final state: [test-site-final-state.txt](../../../evidence/g56-m1a/test-site-final-state.txt). 197 archive rows, 43 seals, all 14 triggers present and owned by the site user.

### 6.2 Known damage on the test site (my test defect)

- The first version of `test_11` deleted a sealed archive row and the last seal as the superuser, as intended. It then failed to put them back (a JSON `null` given as Python code). It ran twice.
- The dev DB has no binary log, so the two rows cannot be recovered.
- `verify()` reported the damage at once. It stays on this throw-away site: [known-damage-test-site.json](../../../evidence/g56-m1a/known-damage-test-site.json).
- Since then the tests check "no finding beyond this recorded damage" instead of `ok`.
- Found on the way: after a seal is deleted, the next seal chains to the last existing one. Only the audit anchor shows the deleted seal, and `verify` checks it.

### 6.3 Full regression

Logs:
- [full-run2.log](../../../evidence/g56-m1a/full-run2.log);
- first attempt [full-run1-SETUP-FAILED.log](../../../evidence/g56-m1a/full-run1-SETUP-FAILED.log): every test needing `2B Second Co` failed before it existed.

| Part | Result |
|---|---|
| In-bench twob_core | 160 tests OK |
| In-bench twob_uz | 114 tests OK |
| HTTP / browser (`pytest tests`) | 825 passed, 3 failed, 98 errors, 36 skipped |

All 101 problems are setup of the test site:
- **98 errors + 1 failure:** fixture `twob_core.tests.payroll_setup.ensure_payroll_masters` is refused by D18 on a fresh site: "Administrator cannot submit business documents (Holiday List Assignment …)". Without payroll masters, payroll tests cannot start, and the VAT account `TB Income Tax Withheld` is missing. This is a **pre-existing test-setup gap** on new sites (HRMS 16.60.3 submits a Holiday List Assignment), independent of M1-A′. It is not visible on `ui-run1` or `dev.localhost`, where the masters already exist.
- **2 browser failures:** they expect the `TwoB Accounting` menu, which comes from twob_ui. twob_ui is not installed on this site.

No existing test was changed or weakened.

## 7. Other sites and the environment

**Before / after** ([site-fingerprint.sh](../../../evidence/g56-m1a/site-fingerprint.sh), [before](../../../evidence/g56-m1a/sites-before.tsv), [after](../../../evidence/g56-m1a/sites-after.tsv)), all 23 existing DBs:

| Item | Result |
|---|---|
| Installed apps, table count, triggers with owners and bodies, `twob_*` tables | Identical |
| GL, PLE, APLE, SLE checksums | Identical, except `ui-run1` (below) |
| G56 scheduled jobs | 0 on every existing DB (jobs are synced only by migrate or install) |
| Audit trail | +1 entry on 14 DBs: "Administrator Action Refused: submit refused (background job)" for ERPNext's `Process Subscription` job |

**Cause of the audit entries and of the `ui-run1` difference:**
- Docker Desktop was off. I started it, and the dev stack's scheduler container started with it. Between 12:55 and 12:58 (local time) it ran its usual jobs on every site.
- D18 refused ERPNext's subscription job on each site.
- On `ui-run1`:
  - ERPNext's hourly jobs changed `name` / `modified` of 172 GL and 8 SLE rows; amounts are unchanged;
  - a queued Repost Item Valuation (`8rnmr49aks`) completed;
  - the proof app's hourly job sealed its 12 waiting archive rows (12:55, during the baseline capture);
  - the queued Repost Item Valuation had been created on 2026-12-21 by the proof tests.
- None of this comes from M1-A′ code, but it happened because I started Docker.

**Other effects of starting Docker:**
- Containers with restart policies started by themselves: ASPTEX, gold_ai, kip_tarozi, the A6 audit containers.
- The old ERPNext PoC (`twob-erpnext-*`): its scheduler and websocket started, and its queue workers keep restarting because its DB stays off.
- I did not touch any of them.
- I started `twob-dev-db`, `redis-queue`, `backend` and `frontend` of the 2B dev stack, and restarted `backend` twice (site config cache).
- All are still running.

## 8. Runbook (install, check, restore)

| Step | Command (site `S`) |
|---|---|
| Enable on a site (only with permission for that site) | `bench --site S set-config -p twob_g56_archive 1` then `bench --site S migrate` |
| Check | `bench --site S execute twob_core.ledger.archive.protection_gaps` → `[]`; `… .verify` → `ok: true` |
| Seal now | `bench --site S execute twob_core.ledger.archive.seal` |
| After a restore | Restore with the existing step that removes `DEFINER` (installation runbook), then `migrate`. `protect` re-creates triggers of a wrong owner. Until then every ledger change fails with error 1449 (fail closed) |
| Emergency (triggers block daily work) | `bench --site S execute twob_core.ledger.archive.unprotect`. The archive stays, the gap is reported daily, A5 logs the DDL; `protect` or `migrate` restores |
| Disable | `set-config twob_g56_archive 0`: jobs and checks become no-ops and the check reports "not enabled". The triggers stay until `unprotect` |
| Remove the test site | `bench drop-site g56-core-run1.localhost`, only on the PO's word |

## 9. Security limits and remaining risks

| Risk | State |
|---|---|
| DB owner / console can drop triggers, edit or delete archive rows | Detected (gaps, verify, audit anchors, A5 DDL log), not prevented (R1, L6, G35) |
| A ledger change made while a trigger is missing has no copy | Shown in `test_07`; detected by the next gap check. M1-B′ must stop runs on a gap (preflight and per chunk) |
| A row inserted by raw SQL is not seen | No INSERT trigger, by design |
| Deleted **unsealed** archive rows | Not detectable (auto-increment gaps also come from rollbacks). Window up to one hour (hourly seal) |
| `@twob_run` is a session variable | Only a label, not a control. Empty in M1-A′; M1-B′ must set it and reset it reliably |
| `protect` raises on a remaining gap | `migrate` stops on an enabled site with a protection problem. Intended (fail closed), but it blocks migrate |
| Triggers add cost to every ledger change | Not measured in M1-A′ (proof: +0.05–0.08 ms per row). M4 |
| `verify` recomputes every row hash | Cost grows with the archive; to be measured in M4 (criterion: 1 million rows under 10 minutes) |
| New audit actions need migrate | On sites not migrated, the select has no `Ledger Archive *` value; that is harmless while the archive is off there |
| Plan M3 | Names differ from the proof, so the `ui-run1` proof archive must be kept read-only or adopted by a new, tested step |
| Pre-existing: payroll test fixture refused by D18 on new sites | Outside G56; test setup, see 6.3 |

## 10. M1-A′ acceptance criteria

| # | Criterion (order section 7) | State |
|---|---|---|
| 1 | Real archive module in `twob_core` | Met |
| 2 | Triggers installed and checked | Met (14 triggers, owner check) |
| 3 | Hash / seal / verify | Met |
| 4 | Audit integration | Met (`Ledger Archive Sealed`, `Ledger Archive Damaged`) |
| 5 | Frappe hooks | Met (`after_install`, `after_migrate`, hourly, daily) |
| 6 | Real MariaDB integration tests | Met (21 of 21) |
| 7 | Evidence on a new test site | Met |
| 8 | Security and rollback review | Met (mutation check 5 of 5; emergency switch tested; rollback in section 11) |
| 9 | Runbook | Met (section 8). Restore was tested by owner change and dump inspection, **not** by a full restore into another server |
| — | Full regression without new failures | Met for in-bench. HTTP / browser: no failure caused by M1-A′, but 101 setup failures, so a clean full run on a fully seeded site is still owed |
| — | Performance | Not done (M4) |

M1-A′ is **implemented and verified on the test site**. It is not accepted until you accept it.

## 11. Rollback of M1-A′

- **Code:** revert `hooks.py` and the audit-log JSON; remove `ledger/` and `tests/g56_core/`. No existing site loaded the archive: none was migrated, and none has the jobs.
- **Test site:** `unprotect`, or drop the whole site (only on the PO's word).

## 12. Open points for M1-B′

1. Decisions L1, L9, R1, R2, R3 (and provisional L4, L5) are still TECHNICAL RECOMMENDATION. Your order of 2026-12-23 implied L7 (`twob_core`), M1 (plain tables) and R5 (full old row) for M1-A′. The decision register is not updated; it records them as approved only when you confirm.
2. Fill `run` (set and reset `@twob_run`), preflight and per-chunk protection check, two-person restart, closing of Desk and REST restart for Administrator.
3. M3 plan: proof archive on `ui-run1` uses other names. Decide between keeping it read-only and a tested adoption step.
4. Clean full regression on a fully seeded site. This needs a fix of the payroll fixture's D18 conflict, which is test code outside G56, and needs its own permission.
5. Full restore test into a separate DB server under another user (plan §10).
6. Owner check for the G55 triggers (separate permission).
7. Performance per plan §7 (M4, copy site).
