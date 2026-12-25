# G56: pre-implementation technical review (D18 and ERPNext reposting)

Date: 2026-12-23. **Read-only review and design.** No code, test, site, database or audit record was changed; nothing was installed, committed or restarted. No decision is taken here: L1–L9, M1–M3 and A8–A10 stay open, and the new questions of section 12 are proposals for the Product Owner.

**Update of 2026-12-23 (consolidation).** No new evidence was collected. The findings of this review are now part of the consolidated plan ([G56_CORE_MIGRATION_PLAN.md](G56_CORE_MIGRATION_PLAN.md), version 2), and all decisions with their status are in [G56_PO_DECISION_REGISTER.md](G56_PO_DECISION_REGISTER.md). One correction to section 12 here: R5 is now stated as "keep the full old row; the report shows only the changed columns; storage and performance measured separately". The proposal below to store the new row as changed columns only stays an option for that measurement. Where this review and the plan differ, the plan and the register apply.

Marks used: **[code]** read in the source at the line given; **[proof]** measured in the G56 proof on `ui-run1.localhost` (2026-12-21); **[inferred]** concluded from code, not tested.

## 1. Executive summary

1. **The insert-only exception is functionally sufficient, and the reason is that D18 never sees the deletion.** ERPNext removes old GL and Payment Ledger rows with a query-builder `DELETE` and changes stock rows with a query-builder `UPDATE`. Neither creates a Frappe document, so no `doc_events` hook runs and D18 is never asked. The only place where a repost meets D18 is the `submit()` of each new GL / Payment Ledger row. That is why the proof run completed once that single point was allowed. **[code] [proof]** This is not an architecture error in function.
2. **But D18 is not, and cannot become, a control over deletion.** The only layer that sees every deletion and every change of a ledger row is the database: the `BEFORE DELETE` / `BEFORE UPDATE` triggers of the archive. "No copy, no deletion" therefore rests on the triggers alone. The migration plan described the boundary correctly in one line but did not say this clearly; section 3 of the plan must be corrected (section 8.4 here).
3. **"Administrator cannot post GL from the server console" cannot be guaranteed by any application-level design** while the console runs with the database owner's credentials. This is already true today, before G56: 2B's own D18 test forges the stack check in two lines (`apps/twob_core/twob_core/tests/test_admin_policy.py:123-131`), and raw SQL bypasses every hook. What can be guaranteed is refusal on Desk, REST and ordinary background jobs, plus detection of the console and database-owner paths. Prevention needs separate database accounts (L6, gap G35). This needs an explicit Product Owner decision (R1).
4. **Recommended architecture: layers, not one of the three options.** Option C (database triggers) is the only one that can enforce the copy; option A (a narrow D18 rule) is the only one that removes today's defect; parts of option B (a run registry with preflight, restart control and locks) close the gaps the proof left. Option A alone cannot meet the copy requirement; option C alone leaves the defect; a full option B re-implements ERPNext and still needs the same D18 rule.
5. **New findings that change the plan:**
   - stock ledger rows are never inserted by an ordinary repost, so Stock Ledger Entry must **leave** the D18 exception (only `recreate_stock_ledgers` inserts them, and that stays refused);
   - Administrator can restart a failed repost through Desk / REST (`restart_reposting`, `bulk_restart_reposting`), bypassing the two-person restart of the proof;
   - `Repost Accounting Ledger` and `Repost Payment Ledger` delete and rewrite ledger rows in the same way and very probably meet the same D18 conflict (**[inferred]**, not tested);
   - ERPNext v16 can run reposts in parallel (every 15 minutes) and can split GL reposting into child reposts whose creation errors are swallowed; neither was tested;
   - an archived stock change stores the full old and the full new row: a 20,000-movement repost would add roughly 170 MB (projection).

## 2. Code and versions reviewed

**Versions.** Image `frappe/erpnext:v16.62.0` (`deploy/dev/Dockerfile:4`), Frappe 16.65.0, HRMS v16.60.3. Docker was not running during this review and was not started (no restart allowed). ERPNext was read from a shallow clone of tag `v16.62.0` (commit `76df2a3f`), Frappe files from tag `v16.65.0`. They were not byte-compared with the container; the line numbers below are those of the tags.

**Paths given in the order that do not exist, and where they are**

| Given | Real location |
|---|---|
| `docs/architecture/c1/C1_REVALUATION_CANCELLATION_RISK.md` | [docs/architecture/c1-ginning/C1_REVALUATION_CANCELLATION_RISK.md](../c1-ginning/C1_REVALUATION_CANCELLATION_RISK.md) |
| "all documents in `docs/architecture/g56/`" | Only [G56_CORE_MIGRATION_PLAN.md](G56_CORE_MIGRATION_PLAN.md) existed before this file |
| `twob_core/admin_policy` | [apps/twob_core/twob_core/admin_policy.py](../../../apps/twob_core/twob_core/admin_policy.py) (a module, not a package) |
| `twob_ledger` | [apps/twob_core/twob_ledger/](../../../apps/twob_core/twob_ledger/): `hooks.py`, `archive.py`, `runs.py`, `late.py` at the top level (the package is the directory itself) |
| G55 tests | [tests/policy/test_audit_immutability.py](../../../tests/policy/test_audit_immutability.py), [apps/twob_core/twob_core/tests/test_audit_immutability.py](../../../apps/twob_core/twob_core/tests/test_audit_immutability.py) |

**2B code read**

| File | Functions |
|---|---|
| `apps/twob_core/twob_core/hooks.py` | `doc_events["*"]` lines 34–60 (D18 on `before_submit`, `before_cancel`, `before_update_after_submit`) |
| `apps/twob_core/twob_core/admin_policy.py` | `is_business_doctype` 49–58, `block_admin_business_action` 64–78, `TECHNICAL_DOCTYPES` 34–37 |
| `apps/twob_core/twob_core/approvals/engine.py` | `system_origin` 478–493 (stack check) |
| `apps/twob_core/twob_core/emergency.py` | `audit_admin_write` 120–132 |
| `apps/twob_core/twob_core/guards.py` | `block_posted_delete` 33–45, `LEDGER_DOCTYPES` 23 |
| `apps/twob_core/twob_core/audit.py` | G55 `protection_gaps` 146–149, `protect` 152–157 |
| `apps/twob_core/twob_core/db_audit.py` | A5 expected events 18 (`QUERY_DDL`, `QUERY_DML_NO_SELECT`, …) |
| `apps/twob_core/twob_core/tests/test_admin_policy.py` | `test_system_posting_routines_are_exempt` 123–131 |
| `apps/twob_core/twob_ledger/runs.py` | `_allow_ledger_rows_of_a_run` 31–44, `RecordedRepost.set_status` 55–66, `log_error` 68–72, `restart` 76–91, `_seal` 94–101, `settle` 104–110, `ledger_differences` 128–141, `build_report` 144–180 |
| `apps/twob_core/twob_ledger/archive.py` | `_copy` 59–80, `wanted_triggers` 83–92, `protection_gaps` 101–109, `protect` 112–122, `seal` 139–158, `verify` 161–183 |
| `apps/twob_core/twob_ledger/late.py` | `on_before_submit` 105–116, `on_repost_created` 126–134 |
| `apps/twob_core/twob_ledger/hooks.py` | `extend_doctype_class` 20, `doc_events` 28–35 |
| `tests/g56/` | the 23 tests (section 9) |

**ERPNext / Frappe code read** (paths inside the `erpnext` and `frappe` packages)

| File | Functions |
|---|---|
| `stock/doctype/repost_item_valuation/repost_item_valuation.py` | `repost` 645–736, `restart_reposting` 418–431, `set_status` 370–377, `run_parallel_reposting` 883–917, `repost_entries` 965–977, `_execute_reposting_entry` 988–1000, `make_reposting_for_accounting_ledgers` 1076–1093, `recreate_stock_ledger_entries` 558–566, `RecoverableErrors` 48 |
| `accounts/utils.py` | `repost_gle_for_stock_vouchers` 1771–1823, `_delete_pl_entries` 1826, `_delete_adv_pl_entries` 1831, `_delete_gl_entries` 1836, `_delete_accounting_ledger_entries` 1841–1846, `get_future_stock_vouchers` 1877–1909, `compare_existing_and_expected_gle` 1940, `get_payment_ledger_entries` (advance rows 2195–2211), `create_payment_ledger_entry` 2248–2274 |
| `accounts/general_ledger.py` | `make_gl_entries` 30–70, `save_entries` 440–455, `make_entry` 458–469, `check_freezing_date` 845, `validate_against_pcv` 883, `set_as_cancel` 898–907 |
| `stock/stock_ledger.py` | `repost_future_sle` 454–…, commits 647 and 1354, `update_sle_valuation_fields` 1698–1716, `make_entry` 436–445, `set_as_cancel` 427 |
| `controllers/accounts_controller.py` | `on_trash` 603–640, `_remove_advance_payment_ledger_entries` 594–601 |
| `accounts/doctype/repost_accounting_ledger/repost_accounting_ledger.py` | `repost` 287–331 |
| `accounts/doctype/repost_payment_ledger/repost_payment_ledger.py` | lines 11–19 |
| `hooks.py` | scheduler 528–549 (`run_parallel_reposting` every 15 min, `repost_entries` hourly) |
| `frappe/model/document.py` | `submit` 1673, `_submit` 1653, `run_before_save_methods` 1720 (`before_submit` at 1744), `run_method` 1570, doc hooks 1985 |

## 3. ERPNext reposting call chain

**How a repost starts** **[code]**
- A stock document submitted or cancelled with a back date creates a `Repost Item Valuation` (RIV), submitted as the user or as Administrator. Its `on_submit` only runs the repost in tests (RIV 387–404).
- Scheduler, as Administrator: `repost_entries` (hourly, when parallel reposting is off) or `run_parallel_reposting` (every 15 minutes, when on) → `execute_reposting_entry` → `_execute_reposting_entry` → `repost(doc)` (hooks 528–549; RIV 883–1000).
- Manual: `restart_reposting` (RIV 418, whitelisted, needs write on RIV), `bulk_restart_reposting` (RIV 570), `execute_repost_item_valuation` (RIV 1049, force-enqueues the scheduler job).

**`repost(doc)`** (RIV 645–736)

```
frappe.flags.through_repost_item_valuation = True                         647
doc.set_status("In Progress")            ◄─ proof: gap check, run marked  655
doc.merge_queued_item_reposts(); commit                                   656–661
[_recalculate_valuation_rate]  item.db_set(valuation_rate)  (source doc!)  664–665
[recreate_stock_ledgers]       docstatus 2 → cancel SLE → docstatus 1 → new SLE   667–668
repost_sl_entries(doc)  → repost_future_sle → update_entries_after
        SLE: query-builder UPDATE of 8 value columns            stock_ledger 1698–1716
        source docs: db_update of rates (Stock Entry, Stock Reconciliation…)  2241–2373
        COMMIT per item and per batch                           stock_ledger 647, 1354
repost_gl_entries(doc, vouchers)
   └─ repost_gle_for_stock_vouchers (accounts/utils 1771)
        for each chunk of 100 vouchers:
            for each voucher: expected = voucher.get_gl_entries()
                if different:  _delete_gl_entries      DELETE (query builder)  1836
                               _delete_pl_entries      DELETE (query builder)  1826
                               make_gl_entries(from_repost=True)
                                  create_payment_ledger_entry → ple.submit()   2274
                                  save_entries → make_entry → gle.submit()     general_ledger 469
            COMMIT                                                             1815–1817
            db_set(gl_reposting_index)  (committed with the next chunk)        1819–1823
doc.skip_merged_reposts(); doc.set_status("Completed")   ◄─ proof: seal       677–679
except: rollback → doc.log_error("Unable to repost item valuation")  ◄─ proof  689–691
        status Failed, or In Progress for timeout / deadlock                   696–720
finally: commit                                                                734–736
```

With `enable_separate_reposting_for_gl` on, GL reposting is not done in the run: one child RIV per voucher is submitted instead (`make_reposting_for_accounting_ledgers`, RIV 1076–1093), and **every exception of that submission is swallowed** (`except Exception: pass`, RIV 1092).

## 4. Exact cause of the D18 conflict

**[code]** Path of one new GL row written by a scheduled repost:

`make_entry` (`general_ledger.py:458`) → `gle.submit()` (469) → `Document.submit` (`frappe/model/document.py:1673`) → `_submit` (1653) → `run_before_save_methods` (1720) → `run_method("before_submit")` (1744) → `doc_events["*"]["before_submit"][0]` = `twob_core.admin_policy.block_admin_business_action` (`hooks.py:41-42`) → `frappe.session.user` is `Administrator` (scheduler) → `is_business_doctype("GL Entry")`: not in `TECHNICAL_DOCTYPES`, module `Accounts` ∈ `BUSINESS_MODULES` (`admin_policy.py:58`) → `system_origin` applies only to Journal Entry and Salary Slip (`engine.py:481-486`) → **`AdminBusinessActionError`**.

The same happens to `ple.submit()` (`accounts/utils.py:2274`, Payment Ledger Entry, module Accounts) and would happen to a new Stock Ledger Entry (`stock_ledger.py:445`, module Stock).

**Consequence [code] [proof].** The exception reaches `repost()`'s handler: the current chunk of up to 100 vouchers is rolled back, the run is marked Failed. The stock rows were committed earlier (`stock_ledger.py:647, 1354`), so they stay changed while the GL keeps the old amounts. The failed run is retried only after a restart; every retry fails the same way. In the proof this was the first result on `ui-run1` before the in-memory exception was added (README "Finding").

**Why D18 lists RIV as technical but still breaks it.** `TECHNICAL_DOCTYPES` (`admin_policy.py:34-37`) exempts the RIV document, not the rows that the run writes through other documents.

**What D18 does not see at all [code]:** the `DELETE` of GL, Payment Ledger and Advance Payment Ledger rows (`utils.py:1826-1838`), the `UPDATE` of stock rows (`stock_ledger.py:1703-1716`), `set_as_cancel` (`general_ledger.py:902`, `stock_ledger.py:427`) and the `db_update` / `db_set` of source documents. None of them creates a document, so no `doc_events` hook runs.

**Same conflict elsewhere [inferred, not tested]:**
- `Repost Accounting Ledger` (`repost_accounting_ledger.py:287-331`): deletes GL and payment rows and calls `make_gl_entries()` → GL `submit()`;
- `Repost Payment Ledger` (`repost_payment_ledger.py:11-19`): deletes payment rows and calls `create_payment_ledger_entry` → `ple.submit()`.

Both are in `TECHNICAL_DOCTYPES` and run as Administrator when scheduled.

## 5. Map of DELETE, UPDATE and INSERT on the four ledgers

| Operation | Where (ERPNext v16.62.0) | Mechanism | D18 sees it | Archive trigger sees it | Context |
|---|---|---|---|---|---|
| DELETE GL | `utils.py:1836` (repost), `repost_accounting_ledger.py:328`, `accounts_controller.py:632` (`on_trash`) | query builder | No | Yes | Scheduler as Administrator; `on_trash` only if `delete_linked_ledger_entries` is on, and 2B refuses deleting posted documents (`guards.py:38`) |
| DELETE Payment Ledger | `utils.py:1826` (repost, `reconcile_against_document` 562), `repost_payment_ledger.py:18`, `accounts_controller.py:622` | query builder | No | Yes | Scheduler; **users** in payment reconciliation |
| DELETE Advance Payment Ledger | `utils.py:1831` (reconciliation 563, `repost_advance_payment_ledger` 1249), `repost_accounting_ledger.py:329`, `accounts_controller.py:596-601` | query builder | No | Yes | **Not** deleted by the stock repost (`utils.py:1841-1846` removes only GL and Payment Ledger) |
| DELETE Stock Ledger | `accounts_controller.py:636` (`on_trash` only) | query builder | No | Yes | Not part of a repost. The plan's line "SLE removal: `recreate_stock_ledgers`" is wrong: recreation cancels by UPDATE (`stock_ledger.py:427`) and inserts new rows |
| UPDATE GL `is_cancelled` | `general_ledger.py:902` | SQL | No | Yes | Cancellation without immutable ledger (2B switches immutable ledger on, `setup/policy.py:199-200`) |
| UPDATE Stock Ledger values | `stock_ledger.py:1698-1716`, `update_qty_in_future_sle` 3155–3233 | query builder | No | Yes (first valuation of a new row skipped, `archive.py:76-78`) | Every posting with later movements; every repost |
| UPDATE source documents (rates, amounts) | `stock_ledger.py:2241-2373`, RIV 664–665, `recalculate_difference_amount_from_ledger` | `db_update`, `db_set` | No | **No** (not a ledger table) | Detected only by the approval fingerprint in the report (`runs.py:171`) |
| INSERT GL | `general_ledger.py:469` | `Document.submit` | **Yes** | No (no INSERT trigger) | The conflict point |
| INSERT Payment Ledger / Advance Payment Ledger | `utils.py:2274` | `Document.submit` | **Yes** | No | Conflict point. Advance rows are created again when a GL row has `advance_voucher_no` (`utils.py:2195-2211`) although the repost did not delete them: possible duplicates (**[inferred]**, ERPNext behaviour, not tested) |
| INSERT Stock Ledger | `stock_ledger.py:445` | `Document.submit` | Yes | No | Only `recreate_stock_ledgers` in a repost; ordinary reposts never insert stock rows |

**Database context [code] [proof].** Every statement runs on the site's single MariaDB user (the database owner) over the worker's connection. The archive records `user()` and `connection_id()` per row (`archive.py:62-65`). Frappe's `frappe.session.user` (Administrator in the scheduler) exists only in Python; the database never knows it.

## 6. Copy and transaction safety

**Is the copy guaranteed before every deletion? [code] [proof]**
- The copy is made inside a `BEFORE DELETE` / `BEFORE UPDATE` trigger. In MariaDB an error raised in a `BEFORE` trigger fails the statement, and InnoDB rolls back the whole statement, so a multi-row `DELETE` removes nothing if one copy fails. Proven by `test_copy_and_change_live_and_die_together` (`tests/g56/test_c_failures.py:60`).
- The copy and the deletion are in the same transaction. A later rollback removes both.
- No copy is possible without the trigger. If the trigger is absent, deletion is **not** stopped; the run refuses to start (`runs.py:57-58`, `test_no_run_without_protection`), but only at start. Gap: a trigger dropped during a run is seen only by the daily `verify` (fix in section 8.3).

**Partial work across tables [code]**

| Situation | Result |
|---|---|
| Crash between `_delete_gl_entries` and `make_gl_entries` of one voucher | Nothing committed: the chunk is one transaction (commit only at `utils.py:1817`). The database discards it |
| Error in the middle of a chunk | Rollback of the whole chunk (≤100 vouchers), including its archive rows; earlier chunks stay committed with their archive rows |
| Error after the stock phase | Stock rows committed, GL not: the "stock differs from GL" state. ERPNext produces it on every failure; D18 makes it permanent today |
| GL and Payment Ledger of one voucher | Always in the same chunk transaction: they cannot diverge at a commit |
| Advance Payment Ledger | Not deleted, possibly recreated (section 5) |

**Retry and duplicates [code] [proof]**
- The chunk index is written after the commit (`utils.py:1819-1823`) and committed with the next chunk, so after a kill one chunk runs twice. Vouchers already correct are skipped by `compare_existing_and_expected_gle`; others are deleted and written again. No GL or Payment Ledger duplicates, because each rewrite deletes first. The archive then holds two copies for the voucher; the report counts only rows created before the run started (`runs.py:150-156`). Proven by `test_killed_process_continues_without_losing_or_doubling` (`test_c_failures.py:95`).
- `compare_existing_and_expected_gle` compares only account, cost centre (when both set), debit and credit (`utils.py:1940-…`). Rows equal in amounts but different elsewhere are not rewritten; rows with equal accounts in a different split are rewritten without an amount change (`test_rows_with_equal_accounts_are_replaced_without_a_change`).
- Seal: only unsealed rows, primary key on `archive_id` (`archive.py:30, 144-155`). A second concurrent seal fails on the key and is retried hourly. With an empty seal table, `for update` locks nothing; the key still prevents double sealing.
- Restart events: the same person cannot ask and execute (`runs.py:82-90`).

## 7. Comparison of the three options

**A. Narrow repost context inside D18.** `admin_policy` allows the ledger rows of a recorded run.
**B. A 2B reposting service.** 2B disables ERPNext's scheduler entries and runs reposts itself, coordinating D18 with the service.
**C. ERPNext / Frappe extension points.** `BEFORE` triggers for the copy; `extend_doctype_class` on RIV for the run; `doc_events` for causes.

| Criterion | A alone | B (full service) | C alone |
|---|---|---|---|
| Removes today's defect | Yes | Only with A's rule inside | **No**: the new rows are still refused |
| Copy before deletion | **Impossible**: D18 never sees the deletion (section 4) | Only with C's triggers | Yes, enforced in the database |
| Security on Desk / REST | Good (no web request can satisfy "background job of a recorded run") | Good | Not relevant (no rights change) |
| Security on console / DB owner | Python checks only; forgeable | Same: the service is Python code the console can call | Detection; triggers can be dropped by the owner (seen by A5 `QUERY_DDL` and `verify`) |
| No change of ERPNext / Frappe files | Yes | Yes, but must replace scheduler jobs (G44 guards `Scheduled Job Type`) and catch every other entry (`restart_reposting`, `execute_repost_item_valuation`, re-enqueue in `execute_reposting_entry`) | Yes |
| Transaction and rollback | ERPNext's | Own; must reproduce chunk commits and index handling | Statement-atomic with the change |
| Parallel reposting | ERPNext's (needs test) | Own locking; can serialise per company | Per connection (`@twob_run`), independent of workers |
| Idempotency | ERPNext's | Own | Copy per statement; duplicates handled by the report |
| Recovery | ERPNext's statuses | Own | Proof's events + `settle` |
| Performance | No cost | No cost | 0.05–0.08 ms per row **[proof]** |
| Upgrade compatibility | Depends on 3 call points | **Worst**: depends on ERPNext internals it copies or wraps | Depends on column lists (regenerated at migrate) and on SQL deletes staying deletes |
| Testability | High | Medium | High (proven by 23 tests) |

**Conclusion.** A and C are not alternatives: C is the only layer that can enforce the copy, A the only one that removes the defect. A full B adds a second scheduler to keep in step with ERPNext and gives no extra protection against the console. The safest design is **C + a narrowed A + three elements of B** (run registry, preflight, restart control), section 8.

## 8. Recommended architecture

### 8.1 Layers

| Layer | Role | Can it be bypassed? |
|---|---|---|
| L-DB: archive triggers on GL, Payment Ledger, Advance Payment Ledger, Stock Ledger | Copy of every deleted or changed row, in the same statement | Only by the database owner dropping triggers; logged by A5 (`QUERY_DDL`) and found by `verify` |
| L-D18: narrowed exception in `admin_policy` | Lets the scheduler write the new rows of a recorded run; refuses everything else | Not from Desk / REST / jobs; yes from the console (as D18 itself today) |
| L-Run: `RecordedRepost` (extend_doctype_class) | Preflight, run registry, restart control, per-chunk recheck, seal | Not from Desk / REST once `restart_reposting` is overridden |
| L-Detect: `verify`, report, readiness, A5 log | Shows every copy, every gap, every row written outside a run | Only by destroying evidence outside the database (A5 file, A6 copy) |

### 8.2 D18 exception: corrected minimal boundary

Proposed function `admin_policy.repost_ledger_row_allowed(doc)`, called by `block_admin_business_action` before refusing. Allowed only if **all** hold:

| # | Condition | Kind | Change against the plan |
|---|---|---|---|
| 1 | `doc.doctype` ∈ {GL Entry, Payment Ledger Entry, Advance Payment Ledger Entry} | Scope | **Stock Ledger Entry removed**: ordinary reposts never insert stock rows (section 5) |
| 2 | Event is `before_submit` | Scope | Unchanged. States explicitly that D18 has no say over deletion |
| 3 | A background job is running (`frappe.local.job` set) and no web request (`frappe.local.request` empty) | Scope | Replaces the stack check, which the console can forge (`test_admin_policy.py:123-131`) |
| 4 | The run marked in this process (`frappe.local`, not `frappe.flags`) is the RIV whose status in the database is `In Progress` | DB state | Ties the rule to a database row, not to a flag alone |
| 5 | The last 2B event of that run is Started / Continued, written after an empty protection check, and the protection check is repeated per chunk (8.3) | DB state | Unchanged, plus recheck |
| 6 | The RIV has a cause row (source document, person, reason) or is a child of such a run | DB state | Unchanged |
| 7 | `doc.company` equals the run's company | Scope | **New**: no row of another company |
| 8 | `recreate_stock_ledgers` and `_recalculate_valuation_rate` are not set on the RIV | Scope | **New**: these change stock rows / source documents by hand |

**Honest classification.** Conditions 1–3, 7 and 8 limit scope and cannot be met from Desk or REST. Conditions 4–6 are database state; Administrator cannot create it through Desk or REST (RIV creation without a cause is refused, `late.py:126-132`), but can from the console. None of them is a security boundary against the console. That is stated, not hidden (R1).

### 8.3 Run control (from option B, inside `RecordedRepost`)

| Element | Mechanism | Closes |
|---|---|---|
| Preflight at "In Progress" | `protection_gaps()` empty; period not closed or being closed; company lock (`GET_LOCK('twob_repost_<company>')`) if parallel reposting stays off | Run without copy; closing during a run |
| Recheck per chunk | Override `db_set` of the RIV class: ERPNext calls it after every SLE batch (`stock_ledger.py:1340`) and every GL chunk (`utils.py:1819`); on a gap, raise → rollback of the next chunk | Trigger dropped mid-run (one chunk late at most) |
| Restart control | Override `restart_reposting`: allowed only when the last two events are "Restart asked" by person 1 and the call by person 2 (DB events); refused for Administrator; `bulk_restart_reposting` and `execute_repost_item_valuation` refused for Administrator | **New finding**: today Administrator can restart through Desk / REST |
| Settings lock | `enable_separate_reposting_for_gl` and `enable_parallel_reposting` must be off until tested; readiness reports drift; settings changes under G44 or dual control | Swallowed child-RIV errors (RIV 1092); untested parallel runs |
| Runs outside 2B | Daily check: archive rows with an empty or unknown `run` and no known cause (payment reconciliation gets a named cause) | Raw SQL changes from the console become visible next day |

### 8.4 Corrections to the migration plan

| Plan section | Correction |
|---|---|
| 3, condition 1 | Remove Stock Ledger Entry; add conditions 7 and 8 |
| 3, condition 3 | Replace the stack check by condition 3 above; delete "a client cannot forge it" for the console |
| 3, "does not change" | Console rows: "refused unless a recorded run is forged in the console; then archived, reported and visible as Administrator cause" |
| 4, Stock Ledger DELETE | Not done by `recreate_stock_ledgers`; only `on_trash` (refused by 2B for posted documents) |
| 4, Advance Payment Ledger | Not deleted by stock reposts; possible duplicate creation to be tested |
| 6 | Add: Administrator restart through Desk / REST must be refused |
| 11, M3 | Avoid the unprotected window: remove `twob_ledger` from the installed apps **without** its `before_uninstall` (e.g. Frappe's `remove-from-installed-apps`; to be checked on a copy), so the triggers stay; then `migrate` with `twob_core`, whose `protect` finds identical triggers |

## 9. Threat model and bypass tests

| # | Attacker / path | Goal | Control | Result expected | Test (new unless marked) |
|---|---|---|---|---|---|
| T1 | Administrator, Desk | Submit a GL row | D18 (no job) | Refused, audit "Administrator Action Refused" | Existing `tests/policy/test_admin_policy.py` + GL row case |
| T2 | Administrator, REST `frappe.client.insert/submit` GL / PLE / APLE | Same | D18 cond. 3 | Refused | One per doctype |
| T3 | Administrator, REST `run_doc_method restart_reposting` / `bulk_restart_reposting` | Rewrite ledgers without two persons | Override (8.3) | Refused | **New gap** |
| T4 | Administrator, Desk: new RIV | Start a rewrite | Cause rule | Refused (`test_repost_by_hand_is_refused`, existing) | Keep |
| T5 | Administrator, REST `execute_repost_item_valuation` | Force the scheduler | Override | Refused for Administrator | New |
| T6 | Background job enqueued by a user, not a repost | Use the exception | Cond. 4–6 | Refused | Job submits a GL row while a run is open for another RIV |
| T7 | Run of company X writes a row of company Y | Mix companies | Cond. 7 | Refused | Forged row inside a real run |
| T8 | Inside a run: Stock Entry / Journal / Stock Ledger row submitted | Widen | Cond. 1 | Refused | One per doctype |
| T9 | RIV with `recreate_stock_ledgers` | New stock rows | Cond. 8 | Refused | New |
| T10 | Ordinary user (each 2B role) | Read / confirm / restart other company's run | `_may_read`, roles | Refused | Matrix per role (G40, G42, G53) |
| T11 | Console: `frappe.flags` set, call `repost()` | Rewrite | Cond. 4–6 | Refused without a run; with a forged run: archived, reported, cause = Administrator | Documents the limit; asserts the trace |
| T12 | Console: raw SQL `DELETE` / `UPDATE` of GL | Silent change | Trigger | Copied with empty run; daily check reports | New check "rows outside runs" |
| T13 | Console: raw SQL `INSERT` of GL | Silent addition | **None in G56** | Seen only in A5 `QUERY_DML_NO_SELECT` log and trial balance | Option: insert register (R5) |
| T14 | DB owner: `DROP TRIGGER`, then change | Change without copy | Preflight, per-chunk recheck, `verify`, A5 `QUERY_DDL` | Run refused; gap and DDL logged | Existing `test_tampering_is_refused_or_reported` + mid-run drop |
| T15 | DB owner: change archive row, recompute hashes and seals | Forge history | Seal anchored in hash-chained audit trail | Detected unless the audit trail is recomputed too; then only A6 off-site copy shows it | Existing tamper tests; off-site comparison is later work |
| T16 | Delete last seal | Hide rows | `verify` anchors | Reported (`test_a_removed_last_seal_is_reported`, existing) | Keep |
| T17 | Restore with another DB user | Writes fail (1449) or protection silently off | Owner check, `protect`, fail closed | Gap reported, repost refused until `protect` | Automated restore test |
| T18 | Period closed while a run waits | Run fails after stock phase | Close refused while runs open; ERPNext refuses Administrator in frozen periods (`general_ledger.py:845-865`) and closed PCV / accounting periods (883, 156) | Close refused | New |

Each test must fail when its control is removed (mutation check, as in the proof).

## 10. Recovery and backup / restore

| Scenario | Behaviour (ERPNext → 2B) |
|---|---|
| Error in GL phase | Chunk rolled back → `log_error` → event Incomplete with stock/GL differences (`runs.py:68-72`) |
| Timeout, deadlock | Status stays In Progress (RIV 704–707), retried by scheduler → event Continued |
| Server restart / killed worker | Uncommitted chunk discarded by the database; status In Progress; `settle` marks the run Incomplete after one hour without progress (`runs.py:104-110`); resume from the saved index; one chunk may repeat (section 6) |
| `JobTimeoutException` interrupts the handler | `log_error` may not run (RIV comment 698–703); `settle` covers it |
| Two runs in parallel | Different items only (RIV 900–915); a voucher with both items is rewritten by both, serialised by `FOR UPDATE` on stock rows (`utils.py:1892`) and deadlock retry; each copy carries its own `@twob_run` (per connection). **Not tested** |
| Seal fails | Rolled back, retried hourly (`runs.py:94-101`) |
| Archive or seal damaged | `verify` reports; never repaired automatically; like the audit trail, recorded, not rewritten |
| Hash chain of the audit trail broken | G55 `verify_chain`; seals anchored there are then unprovable until the A6 copy is compared |

**Backup / restore and the database user [proof].** All triggers keep `DEFINER` of the source user. Plan:
1. Restore with the runbook step that removes `DEFINER` from the dump; triggers are then created by the restoring user.
2. `migrate` → `protect` recreates any trigger whose owner differs from `current_user()` (`archive.py:118-122`).
3. Fail closed: no repost while `protection_gaps()` is not empty.
4. `verify` after restore: every row hash, every seal against the restored audit trail.
5. G55 audit triggers: add the same owner check to `twob_core.audit.protection_gaps` (`audit.py:146-149` checks only event, timing and text). Separate permission.
6. Automated restore test into a network-less database container under a different user name.

## 11. Performance and upgrade compatibility

**Measured [proof]:** +0.05 ms per deleted GL row, +0.08 ms per changed stock row, ~2.1 KB per archived row, on 5,000-row statements on a laptop.

**Projection for one late receipt before 20,000 later movements [inferred]:**
- 20,000 stock rows changed, plus GL and payment rows of up to 20,000 vouchers (2–4 each): about 60,000–100,000 archived rows;
- trigger time: about 5–8 s in total, small against the repost itself;
- storage: about 130–210 MB, because an UPDATE copy stores the full old and the full new row. Proposal: store the new row as changed columns only (R5), to be proven.

**Criteria (plan section 10, M3) plus:**

| Scenario | Criterion |
|---|---|
| 20,000 movements, one item | ≤1.5× repost time without archive; under 15 min; archive growth measured and ≤ the R5 target |
| 20,000 movements, parallel reposting on (if ever enabled) | No lost or doubled copy; deadlocks retried; all runs Completed |
| Per-chunk recheck | ≤ 50 ms per chunk |
| Ordinary posting during a repost | p95 submit time +100 ms at most |
| `verify` on 1 million rows | Under 10 min, no lock on ledger tables |

**Upgrade contracts (each with a failing test):**

| Contract | ERPNext v16.62.0 |
|---|---|
| Ledger rows removed by SQL `DELETE`, not by document deletion | `utils.py:1826-1846` |
| New ledger rows created by `Document.submit` | `general_ledger.py:469`, `utils.py:2274` |
| Stock values changed by `UPDATE` with `is_cancelled = 0` | `stock_ledger.py:1698-1716` |
| `set_status("In Progress")` before work, `set_status("Completed")` at the end, `log_error(...)` after rollback | RIV 655, 679, 689–691 |
| Progress written through `db_set` after every batch / chunk | `stock_ledger.py:1340`, `utils.py:1819` |
| `restart_reposting`, `bulk_restart_reposting`, `execute_repost_item_valuation` are the manual entries | RIV 418, 570, 1049 |
| Scheduler entries `repost_entries`, `run_parallel_reposting` | `hooks.py:532, 548` |
| Child reposts swallow errors | RIV 1092 |
| `frappe.local.job` set in background jobs | Frappe `utils/background_jobs.py` (to confirm on the image) |
| `extend_doctype_class` reaches the RIV class used by `repost()` | Frappe |

**Procedure per update:** diff the files above between tags; run G56, boundary and bypass tests on a copy site; `migrate`; `verify` empty; then other sites.

**Moving `twob_ledger` to `poc/` [code].** The package is importable because `/apps/twob_core` is on the path of all containers. Moving the directory removes the module; a site that still lists the app would fail to load hooks. Order: first remove the app from every site's installed apps and from `sites/apps.txt` (8.4), then move the directory to `poc/g56-ledger-proof/` with its tests and evidence, then run the moved tests' collection guard so they are skipped, not failing. The evidence files (`evidence/g56-proof/*`) stay where they are.

## 12. Open Product Owner decisions

**Still open, unchanged:** L1, L2, L3, L4, L5, L6, L7, L9 (L8 done), M1, M2, M3; Chief Accountant A8, A9, A10.

**New questions from this review (technical recommendations, not decisions):**

| No. | Question | Recommendation |
|---|---|---|
| R1 | Accept that D18 (with or without the exception) refuses on Desk, REST and jobs but only **detects** console and database-owner actions until database accounts are separated? | Yes for dev; tie to L6 for pilot |
| R2 | Stock Ledger Entry out of the exception; `recreate_stock_ledgers` and valuation recalculation refused for scheduler runs? | Yes |
| R3 | Parallel reposting and separate GL reposting kept off and checked until tested? | Yes |
| R4 | Extend G56 to `Repost Accounting Ledger` and `Repost Payment Ledger` (investigation and tests first)? | Yes, as a separate step |
| R5 | Store changed columns only for UPDATE copies; consider a light INSERT register for GL? | Prove both on the copy site before deciding |

## 13. Readiness criteria for implementation

Implementation may start only when:
1. L1, L7, L9 and R1–R3 are decided in writing; L2–L4 at least provisionally (A8–A10 for the final form).
2. The corrected boundary (8.2) is accepted.
3. Written permissions exist (list below).
4. A copy site exists for restore rehearsal and performance tests.

Implementation is complete only when:
1. All 23 proof tests pass in `tests/policy/`, plus every test of section 9 with its mutation case.
2. The full regression passes with the archive on; no assertion weakened.
3. The 20,000-movement case meets section 11.
4. Restore under another database user passes automatically.
5. The M3 move is rehearsed on a restored copy, then done on `ui-run1` with `verify` identical before and after.
6. `Repost Accounting Ledger` / `Repost Payment Ledger` behaviour is known (R4).

**Permissions needed (each separately, in writing):**
1. Code in `twob_core` (`ledger/`, `admin_policy` change after L9, `RecordedRepost` overrides, new audit action).
2. Change of `twob_core.audit.protection_gaps` (G55 owner check).
3. Moving the proof app and tests (`poc/`, `tests/policy/`).
4. A copy site for restore and performance tests.
5. M3 on `ui-run1.localhost`.
6. Each further dev site; `demo.localhost` separately.
7. Late-entry control on (after L3).
8. Local commit.

## 14. Assumptions not accepted and aspects not verified

- Line numbers are from tags `v16.62.0` / `v16.65.0`, not compared with the running image (Docker off).
- Not tested: parallel reposting; separate GL reposting; `Repost Accounting Ledger` and `Repost Payment Ledger` under D18; duplicate Advance Payment Ledger rows; Administrator restart through Desk / REST; 20,000 movements; an ERPNext update; months of use; `remove-from-installed-apps` keeping the triggers.
- `frappe.local.job` as the job marker (condition 3) must be confirmed on the image.
- Whether MariaDB server_audit logs statements executed inside triggers is not known; the plan assumes it logs only client statements.
- `restart_reposting` permissions of 2B roles were taken from the proof notes, not re-read for every role.
- Payment reconciliation writes are archived without a named cause (10 rows in the proof); a cause hook is proposed, not designed.
- `guards.LEDGER_DOCTYPES` (`guards.py:23`) does not list Advance Payment Ledger Entry (pre-existing; outside G56, noted only).
- Settings that change repost behaviour (`Stock Reposting Settings`, `Accounts Settings.delete_linked_ledger_entries`) are not under a 2B guard (searched in `twob_core`, nothing found); whether a 2B role can change them was not checked.
