# G56: consolidated technical plan for moving the ledger archive into twob_core

Date: 2026-12-23, version 2 (consolidates the first plan of the same day and the pre-implementation review). **Plan only.** No code was written or changed, no site was touched. No decision is taken here: every decision and its status is in [G56_PO_DECISION_REGISTER.md](G56_PO_DECISION_REGISTER.md).

Sources:
- proof results: [evidence/g56-proof/README.md](../../../evidence/g56-proof/README.md);
- code review with file and line references: [G56_PRE_IMPLEMENTATION_TECHNICAL_REVIEW.md](G56_PRE_IMPLEMENTATION_TECHNICAL_REVIEW.md) (cited as "review §n");
- evidence of the original case and the first design: [C1_REVALUATION_CANCELLATION_RISK.md](../c1-ginning/C1_REVALUATION_CANCELLATION_RISK.md), sections 11–13;
- gap G56 in [security-gaps.md](../../security/security-gaps.md).

Marks: **[code]** read in source; **[proof]** measured on `ui-run1.localhost` on 2026-12-21; **[inferred]** not tested.

## 1. Summary

- ERPNext rewrites posted GL and payment ledger rows during a stock repost: it deletes them by SQL and writes new ones. 2B must keep a complete, unchangeable copy of every row that is deleted or changed. **[code] [proof]**
- **Since D18 (2026-12-12) such a repost fails half way in 2B**: the scheduler runs as Administrator, D18 refuses the new GL rows, the stock rows stay changed. This defect exists today, independent of this plan. **[proof]**
- The copy is enforced only by database triggers. D18 never sees the deletion, so it cannot be the control over it. **[code]**
- D18 needs a narrow exception for the new rows of a recorded run (L9). Python flags are not treated as a security guarantee; the exception depends on database state and stays refused on Desk, REST and ordinary jobs.
- Console and database owner actions are **detected, not prevented**. That is proposed for development only (R1, L6); pilot and production need prevention.

## 2. Starting point

| What exists | Where | State |
|---|---|---|
| Proof app `twob_ledger`: `archive.py`, `late.py`, `runs.py`, `hooks.py` (about 580 lines) | [apps/twob_core/twob_ledger/](../../../apps/twob_core/twob_ledger/), uncommitted | Installed on `ui-run1.localhost` only |
| 23 proof tests | [tests/g56/](../../../tests/g56/), uncommitted | Pass on `ui-run1` only |
| Benchmark | [scripts/g56_benchmark.py](../../../scripts/g56_benchmark.py), uncommitted | 5,000 rows per statement |
| Regression with the proof installed | [full-run1.log](../../../evidence/g56-proof/full-run1.log) | 276 in-bench tests OK; 942 passed, 0 failed, 23 skipped |
| Other sites before / after the proof | [sites-before.json](../../../evidence/g56-proof/sites-before.json), [sites-after.json](../../../evidence/g56-proof/sites-after.json) | 22 sites identical |

**How the proof avoided the D18 defect:** it replaced `admin_policy.is_business_doctype` in memory at run time (`twob_ledger/runs.py:31-44`). Acceptable for a proof only. In `twob_core` it becomes the explicit rule of section 3, only after L9.

**Target structure**

| Proof | Target in `twob_core` | Change |
|---|---|---|
| `twob_ledger/archive.py` | `twob_core/ledger/archive.py` | Same logic, same trigger names, table names and row format, so the archive on `ui-run1` is taken over as it is |
| `twob_ledger/late.py` | `twob_core/ledger/late.py` | Settings move from `site_config` to `TwoB Security Settings` under two-person control |
| `twob_ledger/runs.py` | `twob_core/ledger/runs.py` | In-memory replacement removed; rule in `admin_policy` (section 3); new overrides (section 9) |
| `twob_ledger/hooks.py` | Entries in `twob_core/hooks.py` | `extend_doctype_class` for Repost Item Valuation; `doc_events` of stock documents; hourly `settle`; daily `verify`; `protect` in `after_migrate` |
| Seal recorded as "System Posting" | New audit action `Ledger Archive Sealed` in `TwoB Approval Log` | No misleading action name |
| `before_install` refuses other sites | Removed | Active from installation on every site (G47, G49) |
| Six plain tables | Kept as plain tables (decision M1) | Not reachable by REST, list views, imports or reports |

## 3. D18 exception: boundary

### 3.1 Facts it rests on [code]

- D18 runs only in `doc_events["*"]` `before_submit`, `before_cancel`, `before_update_after_submit` (`twob_core/hooks.py:41-54`).
- ERPNext removes GL and Payment Ledger rows with a query-builder `DELETE` (`erpnext/accounts/utils.py:1826-1846`) and changes stock rows with an `UPDATE` (`erpnext/stock/stock_ledger.py:1698-1716`). No document is created, no hook runs, **D18 never sees them**.
- The only D18 contact in a repost is the `submit()` of every new GL row (`erpnext/accounts/general_ledger.py:469`) and payment ledger row (`erpnext/accounts/utils.py:2274`).
- Ordinary reposts never insert stock ledger rows. Only `recreate_stock_ledgers` does (`stock_ledger.py:445`).

Therefore an exception for the submit of new rows is functionally sufficient, and it gives no right to delete anything. Deletion is governed by the triggers alone (section 4).

### 3.2 Rule proposed for `twob_core/admin_policy.py`

A new function, for example `repost_ledger_row_allowed(doc)`, is called by `block_admin_business_action` before it refuses. Administrator's row is allowed only if **all** hold:

| # | Condition | Kind | Can Desk / REST meet it? | Can the console meet it? |
|---|---|---|---|---|
| 1 | Document type ∈ {GL Entry, Payment Ledger Entry, Advance Payment Ledger Entry}. **Stock Ledger Entry is excluded** (R2) | Scope | — | — |
| 2 | Event is `before_submit`; never cancel or change after submission | Scope | — | — |
| 3 | A background job is running and no web request is active | Scope (Python) | No | Yes (forgeable) |
| 4 | The run marked in this process is the Repost Item Valuation whose status **in the database** is `In Progress` | DB state | No | Only by creating a real RIV with a cause (leaves records) |
| 5 | The last 2B event of that run in the database is Started or Continued, written after an empty protection check; the check is repeated per chunk | DB state | No | Same as 4 |
| 6 | The RIV has a cause row (source document, person, reason) or is a child of a run with one | DB state | No (RIV without cause refused, `late.py:126-132`) | Same as 4 |
| 7 | The row's company equals the run's company | Scope | — | — |
| 8 | `recreate_stock_ledgers` and valuation recalculation are not set on the RIV | Scope | — | — |

If one condition fails, D18 refuses as today and writes "Administrator Action Refused".

**Honest classification.**
- Conditions 1, 2, 7 and 8 limit what is allowed; they are not identity checks.
- Condition 3 is a Python check. It keeps web requests out but is not a security guarantee on its own.
- Conditions 4–6 depend on database rows that Desk and REST cannot create. The console can create them only by making a real recorded run, which leaves a RIV, a cause row with user Administrator, run events, archive rows with database user and connection, and A5 log lines.
- No condition prevents the console. This is the R1 limit.

### 3.3 What does not change

| Path | Result |
|---|---|
| Administrator submits a GL, payment or stock row through Desk or REST | Refused (conditions 3, 4) |
| Administrator restarts a failed repost through Desk / REST (`restart_reposting`, `bulk_restart_reposting`) | Refused by the new override (section 9) — **today not refused** |
| Administrator forces the scheduler (`execute_repost_item_valuation`) | Refused for Administrator (section 9) |
| Administrator creates a RIV by hand | Refused (no cause) |
| Inside a run: Stock Entry, Journal Entry, invoice, stock row | Refused (condition 1) |
| Ordinary background job that is not a recorded run | Refused (conditions 4–6) |
| A user with any 2B role | No new right on the six tables, on RIV or on ledger rows |
| Console | Not prevented; every rewrite is archived, attributed and reported (R1) |

## 4. Protection of the ledgers and the copy guarantee

| Ledger | DELETE | UPDATE | Not archived | Writers outside a repost |
|---|---|---|---|---|
| GL Entry | Full old row copied | Copied if any accounting column differs | `name`, `modified`, `modified_by`, `to_rename`, `idx`, list-view columns | Cancellation without immutable ledger (2B switches immutable ledger on); `on_trash` only if `delete_linked_ledger_entries` is on, and 2B refuses deleting posted documents |
| Payment Ledger Entry | Full old row copied | As GL | As GL | Payment reconciliation by users (10 rows without named cause in the proof) |
| Advance Payment Ledger Entry | Full old row copied | As GL | As GL | Payment reconciliation. **Not deleted by stock reposts, but recreated** when a GL row has an advance reference: possible duplicates [inferred] |
| Stock Ledger Entry | Full old row copied (only `on_trash`, refused by 2B for posted documents) | Copied if any value differs | As GL; also the first valuation of a new row | Every posting with later movements; every repost. **Correction:** the first plan said `recreate_stock_ledgers` deletes rows; it cancels them by UPDATE and inserts new ones |

**Guarantee "no copy, no deletion" [code] [proof]**
1. The copy is made in a `BEFORE DELETE` / `BEFORE UPDATE` trigger. An error in it fails the statement; InnoDB undoes the whole statement, so a multi-row delete removes nothing (`test_copy_and_change_live_and_die_together`).
2. Copy and change are in the same transaction; a rollback removes both.
3. Without the trigger there is no copy and **no** refusal. Therefore:
   - preflight: no run starts with a protection gap (`test_no_run_without_protection`);
   - per chunk: the gap check is repeated (section 9); a trigger dropped during a run stops the run at the next chunk at the latest;
   - daily `verify` and A5 `QUERY_DDL` log show every drop.
4. Columns are listed one by one and generated from the real table at every migrate. A missing column is a protection gap.
5. Text columns are compared as bytes.
6. No INSERT trigger: a row inserted by raw SQL is not seen by G56 (section 5, case 5).

## 5. D18 threat model

| # | Scenario | Present protection | Detection | Missing protection | Test criterion | Residual risk |
|---|---|---|---|---|---|---|
| 1 | Administrator retries a failed repost in **Desk** (Restart button) | None: `restart_reposting` checks only write permission (RIV line 418), Administrator has it | RIV status change in Version; run event Continued without "Restart asked" | Override of `restart_reposting`: two-person events required, Administrator refused | Desk call as Administrator refused, event "Administrator Action Refused"; must fail if override removed | Low after fix |
| 2 | Administrator retries through **REST** (`run_doc_method`, `bulk_restart_reposting`, `execute_repost_item_valuation`) | None today | As 1 | Same override; bulk and force-enqueue refused for Administrator | Each endpoint refused; mutation check | Low after fix |
| 3 | Administrator retries in the **console** | None that cannot be bypassed | Run events, archive rows (DB user, connection), cause = Administrator, `audit_admin_write` entries when not in a job, A5 log | Prevention needs separate DB accounts (G35) | Test asserts the trace exists, not a refusal | **High for pilot / production**; accepted for dev only if R1 approved |
| 4 | Ordinary background job writes ledger rows as Administrator | D18 (conditions 4–6) | Refusal entry | — | Job without a run refused; job during another company's run refused | Low |
| 5 | Forged repost context (flags set, stack forged, `@twob_run` set) | Conditions 4–6 need DB rows; Desk / REST cannot create them | Archive rows with run name not in the run registry; daily "rows outside runs" check | Console can still forge (case 3); raw INSERT of GL not archived | Flags alone refused; forged run name reported next day | Medium (console) |
| 6 | DELETE before the copy | `BEFORE` trigger in the same statement | — | None while the trigger exists | Failing copy stops the delete; nothing removed | Low; depends on case 10 |
| 7 | Server stops after the copy, before the audit seal | Copy committed with the change; seal after commit or hourly (`settle`) | `verify` reports unsealed rows | Unsealed rows are not yet anchored in the audit chain | Kill after commit: next `settle` seals; counts equal | Low: window up to one hour; seal per chunk would shorten it (option) |
| 8 | Partial DELETE across tables (GL deleted, payment rows not, or new rows not written) | One transaction per chunk of 100 vouchers; commit only at chunk end | Report: stock vs GL differences | — | Error between the two deletes: both restored, archive rows gone with them | Low. Note: stock phase is committed before GL phase; the "stock differs from GL" state is reported until the run completes |
| 9 | Parallel reposting | Off (R3); parallel jobs only for different items | Readiness reports the setting | Not tested: shared vouchers, deadlocks, seal concurrency | Before enabling: two runs sharing a voucher; no lost or doubled copy; all Completed | Medium if switched on untested |
| 10 | Database owner drops a trigger | Preflight, per-chunk check refuse runs | A5 `QUERY_DDL`, daily `verify`, readiness | Prevention needs separate DB accounts | Drop mid-run: run stops at next chunk; drop reported | **High for pilot / production** (same as case 3) |
| 11 | After restore the triggers belong to a missing DB user | Owner check in `protection_gaps`; `protect` in migrate; fail closed | Readiness, `verify` | Same check missing for G55 triggers (`audit.py:146-149`) | Automated restore under another user: gap reported, repost refused, migrate repairs | Medium until the restore test is automated |
| 12 | Effect on another company | Run per company; ERPNext selects vouchers by company; condition 7; reports limited to the reader's companies | Archive has company per row | — | Row of another company inside a run refused; reader of company X cannot read run of Y | Low |

Each protection test must fail when its protection is removed (mutation check, as in the proof).

## 6. M1 readiness criteria

M1 (code in `twob_core`) may start only when every row is met.

| # | Criterion | How it is checked | Acceptance |
|---|---|---|---|
| 1 | D18 exception designed in detail | Review of section 3 by the PO; L9 and R2 decided | Signed-off rule text with the eight conditions; list of tests per condition |
| 2 | Copy guaranteed by DB triggers | Proof tests (`test_copy_and_change_live_and_die_together`, `test_no_run_without_protection`) and the per-chunk check design | Design of the per-chunk check (override of RIV `db_set`) written; test list complete |
| 3 | Two-person retry | Design of the `restart_reposting` override | Restart possible only after "Restart asked" by person 1 and execution by person 2; Administrator never |
| 4 | Desk / REST retry bypass tests | Test list cases 1, 2 of section 5 | Tests written first and failing on today's code (as done for N1) |
| 5 | Hash and audit integrity | Proof `verify`, seal chain, new audit action | Action `Ledger Archive Sealed` designed; G55 chain unaffected; verify rules listed |
| 6 | Recovery and idempotency | Section 9 table | Every interruption point has a test (kill, timeout, error after stock phase, repeated chunk) |
| 7 | Backup / restore | Section 10 | Restore procedure written in the runbook draft; automated restore test designed |
| 8 | Company isolation | Section 5 case 12 | Condition 7 and reader rules in tests for every 2B role |
| 9 | Parallel reposting | R3 decided | Off, enforced by a readiness check; or a test plan if the PO wants it on |
| 10 | ERPNext / Frappe compatibility | Contract list of section 11 | Each contract has a named failing test; line numbers rechecked on the running image |
| 11 | Performance method | Section 7 | Method accepted (M3); copy site permitted |
| 12 | Rollback plan | Section 13 | Each phase has a rollback that was described and, for M3, rehearsed on a copy |
| 13 | G55 compatibility | Audit trail triggers, chain, `protection_gaps` | No change of G55 behaviour without its permission; owner check for G55 requested separately |
| 14 | Decisions | Register §5 | L1, L7, L9, R1, R2, R3 APPROVED BY PO; written permission for M1 |

## 7. Performance criteria and method

**Measured [proof]:** +0.05 ms per deleted GL row, +0.08 ms per changed stock row, +0.02 ms per renamed GL row (no copy); about 2.1 KB per archived row; 5,000-row statements on a laptop, median of 5.

**Criteria — proposal, not approved by the PO (M3)**

| Scenario | Criterion |
|---|---|
| One late receipt before 20,000 later movements of one item | Repost with archive at most **1.5×** as long as without; under **15 minutes** |
| 1,000 and 5,000 movements | Same ratio; used to see the trend |
| 50 items × 400 movements, one merged repost | Completes; seal under 60 s; no deadlock |
| Ordinary posting during a repost | p95 of submit time at most **+100 ms** compared with no archive |
| Per-chunk protection check | ≤ 50 ms per chunk |
| Daily `verify` with 1 million archive rows | Under 10 minutes; no lock on ledger tables |
| Storage | Measured per 1,000 rewritten rows (projection 2–4 MB); projection for one pilot year |
| Writes per transaction | Archive rows not counted by Frappe's write limit; confirmed in the 20,000 case |

**Method**

| Item | Rule |
|---|---|
| Hardware and DB | Record CPU model and cores, RAM, disk type, Docker limits, MariaDB 11.8 settings (`innodb_buffer_pool_size`, `innodb_flush_log_at_trx_commit`, `innodb_autoinc_lock_mode`, binary log on/off, server_audit on). Same machine and settings for "with" and "without" |
| Dataset | Separate copy site. One company, perpetual inventory, FIFO and moving average items. Movements: receipts, issues, transfers, stock reconciliations, invoices with stock, in proportions written in the test file. 20,000 movements of one item plus 50 × 400. Generated by script with a fixed seed |
| Baseline | Same dataset with triggers removed on a second restored copy (never on a working site) |
| Cold / warm | Cold: DB container restarted, buffer pool empty (copy site only). Warm: second run without restart. Both reported |
| Parallel load | During the repost, 5 simulated users post ordinary documents at a fixed rate; their submit times are collected |
| Resources | CPU, RAM and disk I/O of DB and worker containers sampled every second (`docker stats`, `SHOW GLOBAL STATUS` deltas) |
| Copy size | Archive table size before / after (`information_schema.tables` data + index length), rows per source table |
| Statistics | p50, p95, p99 of submit times; total repost time; at least **5 repetitions** per scenario, median and spread reported |
| Result | Raw numbers and script kept under `evidence/`; no result is called a pass unless all criteria hold |

**Projection [inferred]** for the 20,000 case: about 60,000–100,000 archived rows, 5–8 s of trigger time, 130–210 MB if old and new rows are stored in full (R5).

## 8. Archive, hash, seal, audit and report

```
change of a ledger row ─► trigger ─► archive row (full old row, new row, run, time, DB user, connection, SHA-256)
                                          │
end of a run / hourly ─► seal = SHA-256(previous seal + hashes of all unsealed rows)
                                          ├─► seal table + list of sealed rows (insert-only)
                                          └─► audit trail entry "Ledger Archive Sealed" (hash chain, shipped by A5/A6)
daily ─► verify: triggers, owners, columns, every row hash, every seal, every seal against the audit trail,
                 rows outside recorded runs
```

| Part | Content |
|---|---|
| Archive row | Source table, operation, row name, document, company, run, time, DB user, connection, **full old row**, new row for a change (full or changed columns: R5), hash over what is stored |
| Run | One per Repost Item Valuation. Events: Started, Continued, Merged, Completed, Incomplete, Restart asked, Restarted, Confirmed. Cause rows: source document, action, person, reason |
| Report | Per document: approved amount, old and new amount per account, **only the columns that changed** (R5), still matches its approval or not; documents where stock and GL differ; all causes, also of merged reposts |
| Confirmation | Chief Accountant or CFO (L4), not a person who caused the run, only for a completed run without differences |

All six tables are insert-only (triggers refuse UPDATE and DELETE). Times: the database writes UTC, ERPNext Asia/Tashkent; the report labels both.

## 9. Recovery, restart and idempotency

| Situation | ERPNext | twob_core |
|---|---|---|
| Error while GL rows are written | Current chunk (≤100 vouchers) rolled back; status Failed | Event Incomplete with documents whose ledgers differ |
| Timeout, deadlock | Status stays In Progress; retried by the scheduler | Event Continued; no new approval |
| Process killed / server restart | Uncommitted chunk discarded by the DB; status In Progress; one chunk may run twice | `settle` marks runs without progress for an hour; report counts each old row once (`runs.py:150-156`) |
| Timeout interrupts the error handler | `log_error` may not run | `settle` covers it |
| Protection missing at start | Would run without copy | Run refused (Failed) |
| Protection lost during a run | Would continue | **New:** per-chunk check through the RIV `db_set` override (ERPNext calls it after every stock batch and GL chunk); raise → rollback of that chunk |
| Restart | `restart_reposting` with write permission | `restart(run, reason)`: person 1 asks, a different person 2 executes; `restart_reposting`, `bulk_restart_reposting`, `execute_repost_item_valuation` overridden as in section 3.3 |
| Period closing while runs wait | Run fails after the stock phase (ERPNext refuses Administrator in frozen periods and closed periods) | Closing an accounting or stock period refused while runs of the company are waiting or incomplete |
| Failed merged repost | ERPNext stops merging for the company | Report and readiness list it until restarted |
| Separate GL reposting on | Child RIV errors swallowed | Off (R3); readiness reports drift |

Idempotency: each voucher rewrite deletes before inserting, so GL and payment rows are not doubled; a repeated chunk leaves two copies in the archive, counted once in the report; seals cannot cover a row twice (primary key). Advance payment rows: possible duplicates from ERPNext itself, to be tested (section 12).

## 10. Backup and restore

**Measured [proof]:** all 22 triggers keep the database user of the source. If that user does not exist after restore, every change of a ledger row fails (error 1449). The G55 audit triggers have the same property but act only on UPDATE and DELETE of the log.

| Step | Plan |
|---|---|
| Runbook | Restore with the existing step that removes `DEFINER` ([installation-runbook.md](../../deployment/installation-runbook.md)), then `bench migrate` |
| Check | `protection_gaps` compares each trigger's owner with the current user (as in the proof); readiness lists every archive gap |
| Repair | `protect` recreates a trigger of a wrong owner; never drops or empties a table |
| Fail closed | No repost while a gap exists |
| Content | After restore, `verify` checks row hashes and seals against the restored audit trail; off-site comparison with the A6 copy later |
| Binary log on | `log_bin_trust_function_creators=1` before migrate, as for G55 |
| Test | Automated: dump, restore into a network-less DB container under another user, migrate, verify |
| G55 | Same owner check proposed for `twob_core.audit.protection_gaps`; separate permission |

## 11. ERPNext and Frappe compatibility

Line numbers are from tags ERPNext `v16.62.0`, Frappe `v16.65.0`, not yet compared with the running image (review §2).

| Contract | Where | Test that fails if it breaks |
|---|---|---|
| Ledger rows removed by SQL `DELETE` | `accounts/utils.py:1826-1846` | Main case |
| New ledger rows created by `Document.submit` | `general_ledger.py:469`, `utils.py:2274` | D18 boundary tests |
| Stock values changed by `UPDATE` | `stock_ledger.py:1698-1716` | Main case |
| `set_status("In Progress")` first, `set_status("Completed")` last, `log_error(...)` after rollback | RIV 655, 679, 689–691 | Main case, failure after stock phase |
| Progress written by `db_set` after every batch / chunk | `stock_ledger.py:1340`, `utils.py:1819` | Per-chunk check test |
| Manual entries `restart_reposting`, `bulk_restart_reposting`, `execute_repost_item_valuation` | RIV 418, 570, 1049 | Bypass tests 1, 2 |
| Scheduler entries `repost_entries`, `run_parallel_reposting` | ERPNext `hooks.py:532, 548` | Readiness of R3 |
| Child reposts swallow errors | RIV 1092 | R3 readiness |
| Background job marker usable for condition 3 | Frappe `background_jobs.py` (to confirm on image) | Condition 3 test |
| `extend_doctype_class` reaches the RIV class | Frappe | Every run test |
| Columns of removed fields kept; `bench trim-tables` not run | Frappe | Missing-column test |

**Procedure for every update:** diff the files above between tags; run G56, boundary and bypass tests on a copy site; `migrate`; `verify` empty; then the other sites. A column dropped by a new version makes the trigger fail and stops changes of that ledger until `protect` runs: compare columns before the update, `protect` right after schema sync, refuse `trim-tables` on 2B sites.

## 12. Tests

**Kept:** the 23 proof tests move to `tests/policy/test_ledger_archive.py`, `test_late_entries.py`, `test_ledger_failures.py`; the "ui-run1 only" guard is removed; the six mutation cases stay.

| File (today) | Tests |
|---|---|
| `test_a_case.py` | `test_every_replaced_row_is_kept_and_reported`, `test_run_is_confirmed_by_another_person` |
| `test_b_late.py` | right order, reason within days, second person beyond days, no own approval, approval bound to content, no other path, no count without reason, cancellation keeps approval, repost by hand refused (9) |
| `test_c_failures.py` | earlier failed runs finished, copy and change together, failure after stock phase, killed process, merged runs, equal accounts, no run without protection, missing column, renaming job, tampering, removed last seal, installation refused elsewhere (12) |

**Added**

| Area | Tests |
|---|---|
| D18 boundary | One per condition of section 3.2 and per row of 3.3, each with mutation |
| Threat model | One per case of section 5 |
| Retry bypass | Desk, REST `run_doc_method`, `bulk_restart_reposting`, `execute_repost_item_valuation` as Administrator |
| Per-chunk check | Trigger dropped after the first chunk |
| Other source documents | Landed Cost Voucher, invoices with stock, Delivery Note, Subcontracting Receipt, Asset Capitalization; cancellation of each |
| Writers outside reposts | Payment reconciliation (named cause), cancellation with immutable ledger |
| Advance payment rows | Purchase Invoice with stock and advance, late receipt: duplicates or not |
| Restore | Automated restore under another user |
| Migrate | Column added; trigger of a wrong owner; site with existing archive |
| New site and company | Archive active from install (G47, G49, G51) |
| Settings | `enable_parallel_reposting`, `enable_separate_reposting_for_gl` drift reported |
| Closing | Closing refused while a run waits |
| Company limits | Report, confirmation, restart for every 2B role and foreign company (G40, G42, G53) |
| In-bench | Trigger text, seal, verify, owner check without HTTP |

**Regression:** full suite with the archive on. With the late-entry control on, old tests that post back-dated documents get an approved late entry or dated fixtures; assertions are never weakened. That run waits for L3.

## 13. Phases

| Phase | Entry conditions | Work | Checks | Exit criteria | Rollback | Separate PO permission |
|---|---|---|---|---|---|---|
| M0 | — | PO decisions L1, L4, L5, L7, L9, R1–R3 (and M1–M3); Chief Accountant answers A8–A10 | Register updated with dates | Register §5 items APPROVED BY PO | — | Decisions themselves |
| M1 | Section 6 met | Code in `twob_core/ledger/`, `admin_policy` rule, RIV overrides, new audit action; tests moved and added. **No site changed** | Code review; tests written first fail on today's code | All new tests pass on a dev copy site (with permission) | Code not installed anywhere; discard the branch changes | **Yes** (code in `twob_core`; D18 change) |
| M2 | M3 done on every site that has `twob_ledger` | Move proof app and its tests to `poc/g56-ledger-proof/`; evidence stays in `evidence/g56-proof/` | Test collection skips the moved tests; no site lists the app | No import of `twob_ledger` anywhere | Move back | **Yes** |
| M3 | M1 exit; rehearsal on a restored copy of `ui-run1` passed | On `ui-run1`: backup; maintenance mode, scheduler off; `seal` and `verify` of the proof archive; remove `twob_ledger` from installed apps **without** its `before_uninstall` (triggers stay); remove it from `apps.txt`; `migrate` (twob_core adopts tables, `protect` finds identical triggers); `verify`; scheduler on | `verify` before and after: same rows, same seals, no gap | Identical `verify`; G56 tests green on `ui-run1` | Restore the backup; `apps.txt` line back | **Yes** (`ui-run1` only) |
| M4 | M3 exit; copy site permitted | Full regression, security and bypass tests, performance method of section 7 | Results under `evidence/` | All tests green, criteria of section 7 met (or PO accepts a deviation) | As M3 | **Yes** (copy site) |
| M5 | M4 exit | Other dev sites by `migrate`, one at a time; `demo.localhost` last | `verify` per site; site fingerprints before / after | Each site verified | `unprotect` (never the archive); site backup | **Yes, per site**; `demo.localhost` separately |
| M6 | L3 and A10 decided; M5 exit | Late-entry control on with the decided days | Full regression with control on | Green regression without weakened tests | Switch off in `TwoB Security Settings` (two persons) | **Yes** |

**Status 2026-12-25 (D45):** M3 and M2 done, [evidence/g56-m3/](../../../evidence/g56-m3/README.md). M1 was carried out as M1-A′ (archive only, accepted D44), with trigger names of its own, so on `ui-run1` M3 did not "adopt" the proof tables. It removed the 8 proof triggers on the ledger tables (`unprotect`), kept the proof archive frozen with its refusal triggers, and removed the app from the installed list and `apps.txt`. The M1-A′ archive is not on on `ui-run1` (M5). M2 also moved 9 stock helpers that the M1-A′ repost test used from `tests/g56/g56_lib.py` to `tests/g56_core/stock_lib.py`.

**Changed from version 1:** M3 no longer runs `uninstall-app` first. Its `before_uninstall` drops the triggers and opened an unprotected window. Removing the app from the installed list without that hook keeps the triggers. The exact Frappe command (for example `remove-from-installed-apps`) and its behaviour must be confirmed on the copy first. M2 moved after M3: the directory cannot move while a site still loads the app.

**Emergency switch** (any phase): if triggers stop daily work, `unprotect` removes the triggers on ERPNext's tables. The archive and seals stay, the gap is reported daily, reposts stop (fail closed), A5 records the step.

## 14. Unresolved critical risks

| Risk | Level | State | Mitigation |
|---|---|---|---|
| Console and DB owner can rewrite or remove protection | **High** (pilot / production) | Not solvable in the app layer | Detection in dev (R1); separate DB accounts (G35) before pilot (L6) |
| Today's defect: reposts that change GL fail; stock and GL disagree | **High** | Exists now on every site with D18 | L9; until then the proof report shows the differences on `ui-run1` only |
| Administrator restart through Desk / REST | High | Found in review, not yet tested | Override and tests in M1 |
| `Repost Accounting Ledger`, `Repost Payment Ledger` meet the same D18 conflict | Medium–High | Inferred, not tested | R4: separate stage; triggers copy their deletions meanwhile |
| Archive growth (full rows) | Medium | Projection 130–210 MB per 20,000 movements | R5 measurement; size criterion in M4 |
| Trigger failure stops postings (dropped column, wrong owner) | Medium | Known | Owner and column check, `protect` in migrate and restore, emergency switch |
| Parallel or separate GL reposting switched on untested | Medium | Off today | R3 readiness check |
| Advance payment rows duplicated by ERPNext | Medium | Inferred | Test in M1 |
| ERPNext update changes repost functions | Medium | — | Contract tests (section 11) |
| D18 exception wider than intended | Medium | Narrowed (section 3) | Test and mutation per condition |
| Run confirmed without real review | Medium | — | Report diff per column; confirmer differs from causers |

## 15. Contradictions and corrections recorded

| Where | Earlier text | Now | Reason |
|---|---|---|---|
| Plan v1 §3 condition 1; C1 L9 proposal | Exception for GL, payment and **stock** rows | Stock Ledger Entry excluded | Ordinary reposts never insert stock rows (review §5) |
| Plan v1 §3 condition 3 | Stack check; "a client cannot forge it" | Replaced by job / no-request check plus DB state; stated as not a console guarantee | 2B's own test forges the stack (`test_admin_policy.py:123-131`) |
| Plan v1 §3 "does not change" | Console repost refused | Console not prevented; traced | Console can create a recorded run |
| Plan v1 §4 | Stock rows deleted by `recreate_stock_ledgers` | Cancelled by UPDATE, new rows inserted | `stock_ledger.py:427, 445` |
| Plan v1 §6 | Restart needs rights no 2B role has | Administrator can restart today | `restart_reposting` checks only write permission |
| Plan v1 §11 M3 | `uninstall-app` then migrate | Remove from installed apps without the hook | Avoid unprotected window |
| Review §12 R5 | Store new row as changed columns | Full old row kept; report shows changed columns; new-row form decided after measurement | Order of 2026-12-23; both keep the full old row |
| `guards.LEDGER_DOCTYPES` | GL, payment, stock | Advance Payment Ledger Entry missing (pre-existing, outside G56) | `guards.py:23`; noted only |

## 16. Permissions needed before each step

Each separately and in writing:
1. M1: code in `twob_core` (`ledger/`, D18 change in `admin_policy.py` after L9, RIV overrides, new audit action).
2. Change of `twob_core.audit.protection_gaps` (owner check for G55 triggers).
3. A separate copy site for rehearsal, restore and performance tests.
4. M3 on `ui-run1.localhost`.
5. M2: moving the proof app and tests to `poc/` and `tests/policy/`.
6. M5: each further dev site; `demo.localhost` separately.
7. M6: late-entry control on (after L3).
8. Each local commit.
9. R4 investigation on the copy site.
