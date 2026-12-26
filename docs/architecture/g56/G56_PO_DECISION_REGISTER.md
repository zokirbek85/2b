# G56: register of Product Owner and Chief Accountant decisions

Date: 2026-12-23. **One place for every G56 decision.** Documentation only: no decision is taken here. A recommendation of the engineering team is never a decision; only the Product Owner's written word changes a status to APPROVED BY PO or REJECTED BY PO.

Related documents:
- technical plan: [G56_CORE_MIGRATION_PLAN.md](G56_CORE_MIGRATION_PLAN.md);
- code review and evidence: [G56_PRE_IMPLEMENTATION_TECHNICAL_REVIEW.md](G56_PRE_IMPLEMENTATION_TECHNICAL_REVIEW.md);
- origin of L1–L9 and A8–A10: [C1_PO_DECISIONS_REQUIRED.md](../c1-ginning/C1_PO_DECISIONS_REQUIRED.md), sections 3 and 4;
- gap: G56 in [security-gaps.md](../../security/security-gaps.md) (High, OPEN).

## 1. Statuses

| Status | Meaning |
|---|---|
| OPEN | Question known, no recommendation yet |
| TECHNICAL RECOMMENDATION | The engineering team proposes an answer; the Product Owner has not decided |
| PENDING CHIEF ACCOUNTANT | Cannot be decided before the Chief Accountant answers |
| APPROVED BY PO | Approved in writing by the Product Owner (date and source given) |
| REJECTED BY PO | Rejected in writing by the Product Owner |
| BLOCKED | Cannot be decided until another item is decided or tested |

## 2. Decisions already taken by the Product Owner

Only these are decided. Source: the Product Owner's messages of 2026-12-21, recorded in the C1 documents.

| ID | Decision | Status | Date |
|---|---|---|---|
| P-G56-1 | The GL rewriting problem is handled separately from C1 and before it | APPROVED BY PO | 2026-12-21 |
| P-G56-2 | Options 2 + 1 (unchangeable copy + measured restriction of late entries) are the **main candidate**, explicitly **not final** | APPROVED BY PO (as candidate only) | 2026-12-21 |
| P-G56-3 | Registered as gap G56, High, OPEN | APPROVED BY PO | 2026-12-21 |
| L8 | Technical proof on `ui-run1.localhost` only | APPROVED BY PO, carried out | 2026-12-21 |

**Update 2026-12-26 (D47).** The PO accepted the M1-B′ decision package ([G56_M1B_DECISION_PACKAGE.md](G56_M1B_DECISION_PACKAGE.md)):

| ID | Status since 2026-12-26 |
|---|---|
| L1 | APPROVED BY PO for the code (PO part); the Chief Accountant's confirmation is still required before M4 exit and before any pilot |
| L9 | APPROVED BY PO |
| R1 | APPROVED BY PO for dev (detected, not prevented); pilot and production need a separate requirement (unchanged) |
| R2, R3 | APPROVED BY PO |
| L4, L5 | APPROVED BY PO provisionally (as recommended); final after A9 / with the Chief Accountant |
| L7, M1, R5 (full old row) | APPROVED BY PO (confirmation of what M1-A′ built) |

The tables below keep the state of 2026-12-23 for the record; where they differ, this update applies. A8–A10, L2, L3, L6, M2 (done, D45), M3 and R4 are unchanged.

The Product Owner's later orders (2026-12-23) asked for documents only. They list the R1–R5 recommendations and say expressly that they are not approvals. They change no status here.

## 3. Register

Columns: ID; question; technical recommendation; PO decision; status; basis; effect on implementation; tests needed.

### 3.1 GL solution (L)

| ID | Question | Technical recommendation | PO decision | Status | Basis | Effect on implementation | Tests needed |
|---|---|---|---|---|---|---|---|
| L1 | Does "rewritten, with a complete unchangeable copy and a confirmed report" satisfy "posted entries are never edited or deleted"? | Yes, as a documented exception for stock revaluation only | — | TECHNICAL RECOMMENDATION | ERPNext rewrites by design (review §3); the copy is enforced in the database (review §6) | Without it G56 cannot be implemented at all; CLAUDE.md non-negotiable needs a documented exception | Copy of every deleted / changed row; report per document; confirmation by a non-causer |
| L2 | Confirmation after the recalculation, or before? | After, within the allowed days; before, for ginning runs and later entries | — | PENDING CHIEF ACCOUNTANT (A8, A9) | Reposts run in the scheduler; "before" needs a preview step ERPNext does not have | "Before" adds a hold state per run (new design); "after" is in the proof | Confirmation only for a completed run without differences; refused for causers |
| L3 | Days late allowed without extra approval | To be set with the Chief Accountant | — | PENDING CHIEF ACCOUNTANT (A10) | Proof tested 3 days | Value of `twob_late_days`; M6 waits for it | Late-entry tests with the chosen value; full regression with control on |
| L4 | Who approves late entries and confirms runs? | Chief Accountant; CFO as second person | — | TECHNICAL RECOMMENDATION (A9 may change it) | Proof roles `2B Chief Accountant`, `2B Chief Financial Officer` | Role set in `late.py` / `runs.py` | Role matrix incl. foreign company and Administrator refusal |
| L5 | For changed source documents: is comparison with the approval enough, or a full copy? | Comparison in the first version | — | TECHNICAL RECOMMENDATION | Source documents change by `db_update` / `db_set`, not seen by the archive (review §5) | Full copy needs triggers on child tables of nine document types (not designed) | Report shows `matches_approval = false` for a changed document |
| L6 | Database owner detected but not prevented, until DB accounts are separated? | Dev yes; pilot and production no | — | TECHNICAL RECOMMENDATION | Same as R1; prevention needs gap G35 | Pilot blocked until accounts are separated or another prevention exists | Trigger drop detected (preflight, per-chunk, `verify`, A5 `QUERY_DDL`) |
| L7 | Which app holds the solution? | `twob_core` (`twob_core/ledger/`) | — | TECHNICAL RECOMMENDATION | D18, audit trail and approvals are in `twob_core` | Code location for M1 | Install / migrate on a new site |
| L8 | Technical proof on `ui-run1` | — | Permitted | APPROVED BY PO (2026-12-21) | — | Done | Done (23 tests) |
| L9 | D18 exception for ledger rows of a recorded repost | Yes, **narrowed**: GL Entry, Payment Ledger Entry, Advance Payment Ledger Entry only; conditions in plan §3 | — | TECHNICAL RECOMMENDATION | Without it every repost that changes GL fails (review §4) | Change of `admin_policy.py`; D18 policy text | One test per condition, with mutation; bypass tests of plan §5 |

**Contradiction recorded.** The original L9 proposal ([C1_PO_DECISIONS_REQUIRED.md](../c1-ginning/C1_PO_DECISIONS_REQUIRED.md) §3, and the first plan) said "ledger rows" and included Stock Ledger Entry. The review found that ordinary reposts never insert stock rows; the recommendation is now narrower (R2). The C1 document is not changed by this task; when L9 is decided, its wording must follow this register.

### 3.2 Migration (M)

| ID | Question | Technical recommendation | PO decision | Status | Basis | Effect on implementation | Tests needed |
|---|---|---|---|---|---|---|---|
| M1 | Archive as plain tables without DocTypes; reading only through checked server functions; screens later in `twob_ui` | Yes | — | TECHNICAL RECOMMENDATION | Plain tables are not reachable by REST, list views, imports or reports | No G40/G44/G53 rules per DocType needed; screens are later work | REST and report paths cannot reach the tables; reader roles and companies |
| M2 | Proof app moved to `poc/` instead of deleted | Yes, after it is removed from every site | — | TECHNICAL RECOMMENDATION | CLAUDE.md: preserve PoC evidence | Move only after M3; tests skipped, not failing | Test collection after the move |
| M3 | Performance criteria (plan §7) | Accept as targets, measured by the method of plan §7 | — | TECHNICAL RECOMMENDATION | Proof measured trigger cost only | Gate for M4 | 20,000-movement case and others of plan §7 |

### 3.3 Chief Accountant (A)

The Chief Accountant's written answer is needed. The engineering team does not answer these.

| ID | Question | Technical recommendation | PO decision | Status | Basis | Effect on implementation | Tests needed |
|---|---|---|---|---|---|---|---|
| A8 | When is a correction made in the current period and when in the earlier one (also from 2027, NFRS)? What is material? | None (accounting policy) | — | PENDING CHIEF ACCOUNTANT | Statutory BHMS/NAS, NFRS from 2027 | Decides L2; may require corrections as new entries instead of rewriting | Depends on the answer |
| A9 | Who confirms a correction in the ledger? | None | — | PENDING CHIEF ACCOUNTANT | — | Decides L2 and L4 | Role tests |
| A10 | How many days late may a stock document be entered? | None | — | PENDING CHIEF ACCOUNTANT | — | Decides L3 and M6 | Late-entry tests |

### 3.4 New questions from the review (R)

| ID | Question | Technical recommendation | PO decision | Status | Basis | Effect on implementation | Tests needed |
|---|---|---|---|---|---|---|---|
| R1 | Console and database owner | **Dev:** detection and audit until DB accounts are separated. **Pilot / production:** a separate security requirement; detection alone is **not** sufficient | — | TECHNICAL RECOMMENDATION | Console runs with the DB owner's credentials; 2B's own D18 test forges the stack check (`test_admin_policy.py:123-131`); raw SQL bypasses all hooks (review §1, §9) | D18 text must say "refused on Desk, REST and jobs; detected on console"; pilot gate tied to L6 / G35 | Console repost leaves archive rows, cause = Administrator, audit entries; raw SQL change reported by the daily "rows outside runs" check; trigger drop logged |
| R2 | Stock Ledger Entry in the D18 exception? | **Exclude.** `recreate_stock_ledgers` and valuation recalculation refused for scheduler runs | — | TECHNICAL RECOMMENDATION | Ordinary reposts only UPDATE stock rows (`stock_ledger.py:1698-1716`); only recreation inserts them (review §5) | Smaller exception; recreation needs a separate manual procedure if ever needed | SLE submit inside a run refused; RIV with `recreate_stock_ledgers` refused |
| R3 | Parallel reposting and separate GL reposting | **Off** until each is tested; drift reported by readiness | — | TECHNICAL RECOMMENDATION | Parallel runs untested; separate GL reposting swallows errors of child reposts (RIV line 1092) | Readiness check of `Stock Reposting Settings`; settings change under dual control | Settings drift reported; later: parallel test (plan §5 T9) |
| R4 | `Repost Accounting Ledger` and `Repost Payment Ledger` | Separate analysis, tests and a later stage; not in M1 | — | TECHNICAL RECOMMENDATION | Both delete and rewrite ledger rows and probably meet the same D18 conflict (**not tested**) | M1 scope excludes them; triggers still copy their deletions | Reproduce the conflict on a copy site; then design |
| R5 | Content of the copy | Keep the **full old row** as the copy. The report shows only the columns that changed. Storage and performance measured separately | — | TECHNICAL RECOMMENDATION | Proof stores full old and full new row, about 2.1 KB per row; 20,000 movements ≈ 130–210 MB (projection) | Whether the new row is stored in full or as changed columns is decided after measurement; the old row stays full in every variant | Report diff per column; size per 1,000 rows; hash covers what is stored |

**R5 against the review.** The review proposed storing the new row as changed columns only. The order of 2026-12-23 states the recommendation as "full old row; report shows changed columns". Both keep the full old row; the open part (new row full or reduced) is left to measurement.

## 4. Dependencies

```
A8, A9 ─► L2 ─► (confirmation design)       A10 ─► L3 ─► M6
A9 ─────► L4
L1 ─┐
L9 ─┼─► M1 may start (with R1–R3 and the M1 readiness criteria of the plan)
L7 ─┘
L6 = R1 for pilot/production ─► pilot gate (G35)
R4 ─► later stage, not M1
M3 ─► M4 exit
```

## 5. Items that block M1

M1 (code in `twob_core`) may start only after:
- APPROVED BY PO for L1, L7, L9, R1, R2 and R3;
- at least a provisional PO answer for L4 and L5 (they shape code; they can be changed later by configuration);
- M1 readiness criteria of plan §6 met;
- the separate written permission for M1.

L2, L3, A8–A10, M2, M3 and R4 do not block the start of M1, but block M4 exit (L2), M6 (L3) or later stages.
