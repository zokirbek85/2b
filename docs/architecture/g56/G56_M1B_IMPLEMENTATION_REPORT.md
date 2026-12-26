# G56 M1-B′: implementation report (control layer)

Date: 2026-12-26. Basis: PO decision D47, which accepted the [M1-B′ decision package](G56_M1B_DECISION_PACKAGE.md) and gave permission to write M1-B′ code in `twob_core` (including the D18 change) and to test it on `g56-core-run1.localhost`.

**Status: ACCEPTED — DEV ONLY by the PO on 2026-12-26 (D48).** Enabled only on the test site; nothing installed on any other site. Open points in section 12 stay open.

## 1. Result

- **The G56 defect is fixed on the test site.**
  - Setup: a receipt entered late, before an issue and a stock count of the same item.
  - Before M1-B′, ERPNext's repost failed half way under D18: stock changed, GL did not (test_17, M1-A′).
  - Now the same repost, run by a real worker through the hourly scheduler job, **completes**. The count's GL follows the new stock value (60,000 → 90,000).
  - Both old GL rows are in the archive under the run, and the report shows no difference between stock and GL (test_20).
- **D18 stays closed for everything else.**
  - **Allowed:** only the submit of new GL Entry, Payment Ledger Entry and Advance Payment Ledger Entry rows. This holds only inside the repost job of a recorded run whose state in the database permits it.
  - **Refused, as before:**
    - a repost started from the console, Desk, REST or any other job;
    - any cancel or change after submission;
    - any Stock Ledger Entry;
    - any other document.
- **Every repost run is recorded.**
  - Each run has a source (document and person), events and the database connection that wrote them.
  - A run starts only if the archive protection has no gap.
  - Before every commit of a run the protection is checked again, and a gap rolls the transaction back.
- **Restart needs two different persons** (Chief Accountant or CFO of the company). Every ERPNext restart path is closed for Administrator and for everyone else.
- **Tests:**
  - 10 new integration tests pass on the test site (section 5); test_30 (real Payment Ledger rewrite) was added after D48.
  - Mutation check: 6 of 6 removed protections were caught (section 6).
  - Full regression: in-bench 160 + 114 + 2 OK; API / browser **950 passed, 0 failed, 23 skipped** (section 7).
- **The other 23 site DBs:** ledgers, triggers, tables and reposts unchanged. Two of them got one audit entry each from the known G32 scheduler refusal (section 8).

## 2. Files

| File | Change |
|---|---|
| `apps/twob_core/twob_core/ledger/runs.py` | **New** (408 lines): run registry, preflight, commit guard, D18 exception conditions, two-person restart, closing of ERPNext restart paths, recovery (`settle`), period-closing block, report |
| `apps/twob_core/twob_core/admin_policy.py` | D18: calls `runs.ledger_row_allowed` before refusing; docstring lists the new narrow exception |
| `apps/twob_core/twob_core/hooks.py` | `extend_doctype_class` for Repost Item Valuation; `override_whitelisted_methods` for `bulk_restart_reposting` and `execute_repost_item_valuation`; `doc_events`: RIV `before_submit` (cause), Period Closing Voucher and Stock Closing Entry `before_submit` (block), source markers on 9 stock document types; hourly `runs.settle` |
| `apps/twob_core/twob_core/ledger/archive.py` | Two more append-only tables (`twob_g56_run_event`, `twob_g56_cause`), created and protected like the archive; docstring. The copy triggers and their version (`g56-m1a-1`) are unchanged |
| `apps/twob_core/twob_core/twob_core/doctype/twob_approval_log/twob_approval_log.json` | Three audit actions: `Ledger Run Incomplete`, `Ledger Run Restart Requested`, `Ledger Run Restarted` |
| `tests/g56_core/test_m1b_runs.py` | **New**: tests 20–29 |
| `tests/g56_core/test_m1a_repost.py` | test_17: the assertion "no run identifier (M1-B′)" replaced by the stricter "every copy of the item's documents names its cause (the run, or the late receipt)"; docstring |
| `tests/g56_core/test_m1a_archive.py` | test_18: the fixed count of 6 refusal triggers replaced by the exact set derived from the protected tables (now 5 tables, 10 triggers) |
| `tests/g56_core/conftest.py` | M1-B′ results go to `evidence/g56-m1b/integration-results.json`, M1-A′ results stay in their own file |

Not touched: ERPNext / Frappe core, G55 code (`audit.py`), C1, C2, `poc/`, any other site.

## 3. What was built

### 3.1 ERPNext facts checked in the running image (v16.62.0)

| Fact | Place | Consequence |
|---|---|---|
| `repost()` sets In Progress, commits, reposts stock and GL, sets Completed; on error it rolls back, calls `log_error`, then sets Failed (or In Progress for timeouts and deadlocks) | `repost_item_valuation.py:645-737` | The run hooks are `set_status` and `log_error` |
| The GL loop **commits each chunk before** it writes `gl_reposting_index` with `db_set` | `erpnext/accounts/utils.py:1793-1824` (commit 1817, `db_set` 1820) | A check in `db_set` (plan §9) would come after the commit. M1-B′ checks **before every commit** instead (3.3) |
| `restart_reposting` is a whitelisted document method with a write permission check only | `repost_item_valuation.py:417-433` | Administrator could restart a failed repost from Desk; now closed (3.5) |
| `bulk_restart_reposting`, `execute_repost_item_valuation` are whitelisted functions | `:569-583`, `:1048-1074` | Overridden (3.5) |
| A background job is marked by `frappe.local.job` (method, kwargs); the scheduler runs `run_scheduled_job` with the Scheduled Job Type name | `frappe/utils/background_jobs.py:322`, `scheduled_job_type.py:71-80` | Condition 3 (3.4) |
| GL, Payment Ledger and Advance Payment Ledger rows are written by `submit()`, so D18's `before_submit` sees them | `general_ledger.py`, `accounts/utils.py:2274` | The exception is needed for exactly these three |

### 3.2 Run registry

- **Cause.** Every RIV gets a cause row when it is submitted:
  - a stock document posted or cancelled by a named user: that document, Submit or Cancel, and the user. The 9 stock document types mark themselves as the source in `before_submit` / `before_cancel` and clear it in `on_submit` / `on_cancel`, after ERPNext has created the RIV;
  - a child repost inside a run ("Part of");
  - a manual RIV of a named user;
  - install, patch and migrate ("Framework").
  - **An RIV without a named person is refused**, for example Administrator on the console (test_26).
- **Events** (append-only, refused UPDATE and DELETE by trigger): Refused, Started, Continued, Completed, Incomplete, Restart asked, Restarted. Each event stores the user and the database connection that wrote it.
- **`@twob_run`.** Set at the start of a run, reset at its end or failure, so every archive copy names its run (test_20, test_17). While a stock document is posted or cancelled, it carries that document (`Purchase Receipt MAT-PRE-…`). Posting a late document shifts later stock rows at once, before any repost, and those copies now name it (as the proof did).

### 3.3 Preflight and commit guard

- **Preflight**, in the RIV's `set_status("In Progress")`. The run is refused when:
  - `protection_gaps()` is not empty;
  - parallel or separate GL reposting is on (R3);
  - `recreate_stock_ledgers` or `recalculate_valuation_rate` is set (R2);
  - the RIV has no cause.

  A refusal writes the event "Refused", which is committed, and fails the RIV before anything is changed (tests 21, 22).
- **Commit guard.** During a run, `protection_gaps()` runs in `before_commit` of every transaction.
  - A gap raises inside the commit, and ERPNext's error path rolls the whole transaction back, so a ledger row deleted while a trigger was missing is never committed (test_25).
  - A trigger cannot be dropped and re-created inside our transaction, because our DELETE holds the table's metadata lock until we commit.
  - The guard chain is re-armed after each commit and ends after the commit that follows Completed.

### 3.4 D18 exception (`runs.ledger_row_allowed`, called by `admin_policy.block_admin_business_action`)

All conditions must hold. Any doubt refuses, and D18 then refuses and logs as before.

| # | Condition | Kind |
|---|---|---|
| 1 | GL Entry, Payment Ledger Entry or Advance Payment Ledger Entry. **Not Stock Ledger Entry** (R2) | Scope |
| 2 | Event `before_submit` only | Scope |
| 3 | A background job running the repost job (`repost_entries`, directly or through the scheduler wrapper), no web request, inside `repost()` | Python (forgeable on the console, R1) |
| 4 | The run marked in this process is an RIV that is submitted and **In Progress in the database** | DB state |
| 5 | The run's last event is Started / Continued, **written by this database connection** | DB state |
| 6 | The run has a cause | DB state |
| 7 | The row's company is the run's company | Scope |
| 8 | No recreate / recalculate on the RIV | Scope |
| 0 | The archive is enabled on the site | Scope |

### 3.5 Restart

- **Whitelisted `twob_core.ledger.runs.restart(run, reason)`:**
  - person 1 asks for the restart of a Failed run (event and audit "Restart Requested");
  - a **different** person 2 executes it (event and audit "Restarted"; the RIV is Queued again);
  - both must hold 2B Chief Accountant or 2B Chief Financial Officer (L4, provisional) and belong to the run's company;
  - Administrator, Guest, other roles and other companies are refused;
  - a reason of at least 5 characters is required.
- **Closed** while the archive is enabled:
  - ERPNext's `restart_reposting`: allowed only when called by the 2B restart;
  - `bulk_restart_reposting`;
  - `execute_repost_item_valuation` for Administrator.
- Automatic retries of timeouts and deadlocks (status stays In Progress) continue without a new approval and write "Continued", as planned (plan §9).

### 3.6 Recovery, period closing, report

- **`settle`** (hourly): a run whose RIV has made no progress for an hour while its last event is Started / Continued is marked Incomplete, with an audit entry, once (test_27).
- **Period closing:** a Period Closing Voucher or Stock Closing Entry is refused while RIVs of its company are Queued, In Progress or Failed (test_26, function level).
- **`get_report(run)`:** events, causes, per document the archive copies and old / new GL by account, and the documents whose stock and GL differ. Readable by Chief Accountant, CFO and Auditor of the run's company only (test_28).

### 3.7 Only where the archive is enabled

Every function checks `archive.enabled()` (site config `twob_g56_archive`). On the other 23 sites:
- D18 refuses as before;
- the RIV hooks do nothing;
- ERPNext's restart paths work as before.

The code directory is shared, so the other sites run this code, but none of its effects.

## 4. Deviations from the plan

| Plan | Built | Why |
|---|---|---|
| Per-chunk check through the RIV `db_set` (plan §9) | Check in `before_commit` of every transaction of a run | ERPNext commits a GL chunk before it calls `db_set` (3.1); the commit guard is earlier and stricter |
| Late-entry code may exist but stay off (`late.py`) | Not built | M6, waits for L3 / A10; nothing depends on it |
| Settings drift "reported" | Drift **refuses** the run (event Refused names it) | Fail closed is stricter than a report |
| Confirmation of a completed run (proof `confirm`) | Not built | L2 is pending the Chief Accountant (A8, A9) |

## 5. Integration tests (real MariaDB, real workers, `g56-core-run1`)

Results with evidence: [evidence/g56-m1b/integration-results.json](../../../evidence/g56-m1b/integration-results.json).

| # | Test | Result |
|---|---|---|
| 20 | Main case: recorded run by the scheduler job completes; GL rewritten; old rows archived under the run; cause = late receipt and its user; no D18 refusal; report clean; verify clean | PASS |
| 21 | Trigger dropped by the DB superuser: run refused before any change (event Refused names the gap); `protect()` restores | PASS |
| 22 | Separate GL reposting on: run refused (R3) | PASS |
| 23 | Console repost refused by D18 and marked Incomplete. Every restart path refused (Administrator: document method, bulk, repost now, 2B restart; chief: document method, bulk, no reason; accountant; auditor; chief of another company). The same person cannot ask and execute. chief asks, cfo executes, the job completes the run | PASS |
| 24 | D18 exception: full forged console context allowed (GL, PLE, APLE, also via the scheduler wrapper), the R1 residual; each condition broken alone refuses (22 mutations); rolled back without trace | PASS |
| 25 | Commit guard: GL row deleted in a run transaction while the delete trigger is missing; the commit is refused, the row is still there, no copy | PASS |
| 26 | RIV submitted by Administrator on the console refused (no named person); period closing refused while runs of the company fail; hooks registered | PASS |
| 27 | `settle`: only the stale run marked Incomplete, once, one audit entry | PASS |
| 28 | Report: auditor, chief, cfo of the company allowed; auditor of the other company, accountant, warehouse manager, chief of another company, Administrator refused | PASS |
| 29 | After all tests: no protection gap, no new verify problem | PASS |
| 30 | *(added 2026-12-26 after D48, on the PO's permission)* Stock sales invoice (`update_stock`, receivable 30,000) re-costed by a late receipt (FIFO: stock GL −20,000 → −40,000). The run completes; the invoice's Payment Ledger row is deleted (copy under the run) and submitted again: still exactly one row, same amount, outstanding unchanged, no Advance Payment Ledger row, no D18 refusal, verify clean | PASS |

## 6. Mutation check

[mutation-check.txt](../../../evidence/g56-m1b/mutation-check.txt), script [scripts/mutation.py](../../../evidence/g56-m1b/scripts/mutation.py). Each protection was removed from `runs.py`, its test run, the file restored and compared byte for byte (identical every time).

| Protection removed | Test that failed |
|---|---|
| Condition 3 (repost job) | test_24 |
| Condition 5 (event of this connection) | test_24 |
| Condition 7 (company) | test_24 |
| Refusal of an RIV without a named person | test_26 |
| Preflight (refuses nothing) | test_21 |
| Closing of ERPNext's `restart_reposting` | test_23 |
| Payment Ledger Entry left out of the exception *(added with test_30)* | test_30 |

- **Preflight mutation.** With the preflight removed and the GL delete trigger missing, the **commit guard** stopped the run at its first commit (`ProtectionLost`). Nothing was rewritten and there were no GL copies.
- **Restart mutation.** In that round Administrator's restart really went through, so RIV `fuhek1uts7` was left Queued on the test site. It has a cause and runs normally as a recorded run.
- **Not mutation-tested: the commit guard itself.** Removing it would really delete a GL row without a copy, even on the test site. Its effect is shown directly by test_25.

## 7. Full regression

Log: [full-run.log](../../../evidence/g56-m1b/full-run.log), script [full-run.sh](../../../evidence/g56-m1b/full-run.sh), the same as the M1-A′ acceptance run.

| Part | Result |
|---|---|
| In-bench twob_core | 160 tests OK |
| In-bench twob_uz | 114 tests OK |
| In-bench twob_ui | 2 tests OK |
| API / browser (pytest, all of `tests/`) | **950 passed, 0 failed, 0 errors, 23 skipped** |
| Of these, G56 and G57 | M1-A′ 21, M1-B′ 10 ([integration-results.json](../../../evidence/g56-m1b/integration-results.json)), G57 6 (they run only on this site) |

- **Skipped:** the same 23 as in every earlier full run (22 A6 tests need `TWOB_A6=1`; 1 payroll measurement needs `TWOB_PERF_SLIPS`).
- **Count:** 973 tests, the 963 of the M1-A′ acceptance run plus the 10 new ones.
- **The first full run** ([full-run-1.log](../../../evidence/g56-m1b/full-run-1.log)) had 2 failures, both M1-A′ tests whose expectations M1-B′ changes:
  - **test_18** counted 6 refusal triggers; there are 10 now. Its check now derives the exact set from the protected tables.
  - **test_17**: copies made by posting the late receipt itself had no run. Fixed in the code (`@twob_run` names the posted stock document, section 3.2), and the test's check is limited to the item's own documents. `repost_entries()` also takes up other runs still queued on the site, and their copies correctly carry their own run names.
- **Also fixed in the tests:** test_27 first took old failed runs of the site and ran out of them after two runs. It now makes its own two runs.
- After these fixes the G56 and G57 suites passed 31 of 31 twice, the mutation check was repeated (6 of 6, file restored identically), and the full run above was repeated from the start.

## 8. Other sites and the environment

Evidence: [sites-before.tsv](../../../evidence/g56-m1b/sites-before.tsv) (before migrate), [sites-after.tsv](../../../evidence/g56-m1b/sites-after.tsv) (after the last full run), script [scripts/fingerprints.sh](../../../evidence/g56-m1b/scripts/fingerprints.sh). It is read only. Per DB it records tables; triggers with owner; GL, SLE and RIV rows with a hash of name, modified and amounts or status; and audit log rows and the newest entry.

| DB | Site | Difference |
|---|---|---|
| `_727c5b910106a5c0` | `g56-core-run1` (test site) | Expected: +2 tables, +4 triggers (run registry), GL, SLE, RIV and audit rows of the tests |
| `_0fb7d336bc873eed` | `g46-run1` | +1 audit entry at 13:15:42: "Administrator Action Refused", Process Subscription, background job |
| `_c277244fecc87706` | `g55-run7` | +1 audit entry at 13:16:00, the same |
| the other 21 | — | identical |

- **The two audit entries** are the known G32 behaviour: ERPNext's daily scheduler job submits a Process Subscription as Administrator, and D18 refuses it.
  - They were written when the scheduler caught up after I started the 2B dev DB, which had been stopped for 21 hours.
  - On these sites the archive is off, and the doctype is outside the exception, so M1-B′ played no part.
- **Environment:**
  - Docker had restarted shortly before this work began, and the 2B dev DB, queue, workers and frontend were stopped. I started only these 2B dev containers.
  - The backend, workers and scheduler were restarted several times to load the code.
  - The containers of ASPTEX, gold_ai, kip_tarozi, the audit stack and the old PoC (`twob-erpnext`, whose queue-short container was restarting by itself) were not touched.
- **Backup** of the test site before migrate: `20261226_131529`. Only the test site was migrated.

## 9. Security limits and remaining risks

| Risk | State |
|---|---|
| Console and DB owner (R1) | Condition 3 can be forged on the console (test_24 shows the full forged context passes). A real run needs a submitted RIV with a cause and an event of the same connection; every such act leaves the RIV, cause, events with connection, archive rows with DB user, and A5 log lines. Detected, not prevented, until G35. Dev only |
| "Started" lost when the guard fires at the first commit | The event rolls back with the transaction; "Incomplete" with the error `ProtectionLost` and the audit entry remain |
| Real Payment Ledger rewrite | **Tested** (test_30, added after D48): rewritten by a real run without a duplicate; mutation caught |
| Advance Payment Ledger | ERPNext v16.62 writes an advance row only from a GL row that carries an advance reference (`erpnext/accounts/utils.py`, `create_payment_ledger_entry` → `get_advance_ledger_entry`). Only payment documents (Payment Entry against an order, Journal Entry) pass one, and GL Entry has no column that would keep it. A stock repost therefore never writes advance rows. On the test site all 16 advance rows belong to Journal Entries, and test_30 shows none appears. The duplicate risk (package risk 5) does not arise through stock reposts; it belongs to `Repost Payment Ledger` / `Repost Accounting Ledger` (R4) |
| Period-closing block | Tested at function level, not with a real Period Closing Voucher |
| Two-person restart roles | L4 provisional (Chief Accountant, CFO); final after A9 |
| Performance | The commit guard runs `protection_gaps()` on every commit of a run; not measured (M4) |
| `Repost Accounting Ledger`, `Repost Payment Ledger` | Outside (R4); their deletions are still copied |
| Restarts of the dev bench | The backend, workers and scheduler of the 2B dev stack were restarted several times to load the code (about 25 seconds each); other projects' containers were not touched |

## 10. Acceptance criteria (proposed)

| # | Criterion | State |
|---|---|---|
| 1 | The main case completes with every rewritten row archived under the run | Met (test_20) |
| 2 | D18 refuses everything outside a recorded run; one test per condition with mutation | Met (tests 23, 24, mutation 3 of 3 conditions tried) |
| 3 | No run without protection; protection lost during a run rolls back | Met (tests 21, 25) |
| 4 | Restart only by two different qualified persons of the company; Administrator and ERPNext paths refused | Met (test_23) |
| 5 | Recovery of killed runs | Met (test_27) |
| 6 | Company isolation of report and restart | Met (tests 23, 28) |
| 7 | Full regression without new failures, no weakened test | Met (950 / 0 / 23; two M1-A′ checks made exact, not looser) |
| 8 | Other sites unchanged | Met (21 identical; 2 with one known G32 refusal each, not caused by M1-B′) |
| 9 | Real PLE / APLE rewrite | Met for PLE (test_30); APLE is never written by a stock repost (section 9) |
| 10 | Performance | Not done (M4) |

## 11. Rollback

- **Code:** revert the files of section 2 (git). On the other sites nothing was enabled, so nothing else changes.
- **Test site:** without `runs.py`, D18 refuses again and the archive works as M1-A′. The two new tables stay and are protected (append-only); dropping them needs the PO's word.
- **Backup before migrate:** `20261226_131529` on the test site.

## 12. Open points for the PO

1. Acceptance of M1-B′ (dev only).
2. ~~A real repost that rewrites Payment Ledger and Advance Payment Ledger rows~~: done after D48 (test_30, section 5; advance rows: section 9).
3. ~~Commit and push of M1-B′~~: done (`3ce816d`). Test_30 and its evidence are a separate commit, on the PO's word.
4. M4 (performance, copy site), M5 (other sites, one by one), and the Chief Accountant's answers (Appendix A of the package) remain open.
