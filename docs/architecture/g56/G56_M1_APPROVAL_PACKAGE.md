# G56: M1 approval package for the Product Owner

Date: 2026-12-23. **Decision package only.** No code, test, site, database or audit record was touched. No decision is taken here. Every recommendation below is the engineering team's; only the Product Owner (PO) or the Chief Accountant can decide, in writing.

Built on:
- technical plan v2: [G56_CORE_MIGRATION_PLAN.md](G56_CORE_MIGRATION_PLAN.md) (cited as "plan §n");
- decision register: [G56_PO_DECISION_REGISTER.md](G56_PO_DECISION_REGISTER.md) (cited as "register §n");
- code review: [G56_PRE_IMPLEMENTATION_TECHNICAL_REVIEW.md](G56_PRE_IMPLEMENTATION_TECHNICAL_REVIEW.md) (cited as "review §n");
- origin of L1–L9 and A8–A10: [C1_PO_DECISIONS_REQUIRED.md](../c1-ginning/C1_PO_DECISIONS_REQUIRED.md), sections 3 and 4;
- gaps G56, G55, G35 in [security-gaps.md](../../security/security-gaps.md); D18 in [decision-register.md](../../decision-register.md); G55 fix in [g55-fix.md](../../security/g55-fix.md).

This package does not change the register. Where it proposes something new (the classification in section 3, the L1 sign-off path, the reversed M1 split), the register must be updated after the PO decides.

## 1. Executive summary

- **19 decisions are open**: L1–L7, L9, M1–M3, A8–A10, R1–R5. Only L8 (and P-G56-1..3) are APPROVED BY PO.
- **By who decides:** 10 the PO alone (A), 3 the Chief Accountant alone (B), 5 the PO and the Chief Accountant together (C), 1 only after a test (D). Two of the A items (M3, R5) also have a part that is settled only by measurement.
- **M1 readiness: 0 of 14 criteria fully met.** Six are partly met by the design documents. The rest wait for decisions or permissions.
- **The proposed split (M1-A = D18 exception first, M1-B = triggers later) is not recommended.** The D18 exception is safe only while the triggers make the copy. Built first, it would let a repost delete GL rows with no copy: the original G56 problem, now completing silently instead of failing.
- **Recommended instead: the reversed split.**
  - **M1-A′ (copy layer):** triggers, archive, protection check, seal and verify. It adds no right to anyone and needs fewer decisions.
  - **M1-B′ (control layer):** D18 exception, run registry, two-person restart and recovery. It is built on M1-A′ and refuses to work without it.
  - Both parts are code only. Neither is installed on any working site in M1.
- **The D18 exception never replaces the triggers.** It only allows the INSERT of new GL, Payment Ledger and Advance Payment Ledger rows inside a recorded run. DELETE and UPDATE are never allowed by D18; they are controlled only by triggers.
- **Residual risk the PO must accept for dev:** the console and the database owner can still bypass or remove protection. This is detected, not prevented, until DB accounts are separated (G35). It is not acceptable for pilot or production.

## 2. M1 readiness

Criteria from plan §6. "Partly" means the design is written but not signed off or not tested.

| # | Criterion | State today | What is missing |
|---|---|---|---|
| 1 | D18 exception designed | Partly: eight conditions in plan §3.2 | L9 and R2 decisions; PO sign-off of the rule text |
| 2 | Copy guaranteed by DB triggers | Partly: proven in the proof (`test_copy_and_change_live_and_die_together`, `test_no_run_without_protection`); per-chunk check designed (plan §9) | Per-chunk check never run; owner check of the ledger triggers not in `twob_core` |
| 3 | Two-person retry | Design only (plan §9) | Override of `restart_reposting`, `bulk_restart_reposting`, `execute_repost_item_valuation` not written |
| 4 | Desk / REST retry bypass tests | Listed (plan §5 cases 1, 2) | Tests not written; they must fail on today's code first |
| 5 | Hash and audit integrity | Partly: proof `verify` and seal chain | Audit action `Ledger Archive Sealed` not designed in detail |
| 6 | Recovery and idempotency | Partly: plan §9 table; proof covers kill, failure after stock phase, merged runs | Per-chunk stop, repeated chunk, Advance Payment Ledger duplicates not tested |
| 7 | Backup / restore | Partly: plan §10; restore failure measured (error 1449) | Runbook step not written; automated restore test not designed in detail |
| 8 | Company isolation | Design only (condition 7, reader rules) | Tests per 2B role and foreign company |
| 9 | Parallel reposting | Off today | R3 decision |
| 10 | ERPNext / Frappe compatibility | Partly: contracts listed (plan §11) | Line numbers not compared with the running image (Docker was off during the review); background job marker of condition 3 not confirmed |
| 11 | Performance method | Method written (plan §7) | M3 decision; copy site permission |
| 12 | Rollback plan | Partly: plan §13 | M3 rehearsal on a restored copy not done; the command that removes the app without its `before_uninstall` not confirmed |
| 13 | G55 compatibility | Partly: G55 untouched by design | Owner check for G55 triggers needs its own permission |
| 14 | Decisions | Not met | See section 9 |

## 3. Classification of all open decisions

| Category | Meaning | Items |
|---|---|---|
| **A** | Technical or security decision the PO can take alone | L6, L7, L9, M1, M2, M3 (criteria), R1, R2, R3, R5 (old row) |
| **B** | Accounting policy; needs the Chief Accountant's written answer | A8, A9, A10 |
| **C** | Needs the PO and the Chief Accountant together | L1, L2, L3, L4, L5 |
| **D** | Can be decided only after a technical test | R4; also the measured parts of M3 (pass / fail) and R5 (form of the new row) |

Already decided, not counted: P-G56-1, P-G56-2 (candidate only), P-G56-3, L8.

**Why L1 is C, not A.** The register (§5) lists L1 as a PO decision. L1 accepts that posted GL rows are rewritten with a complete copy, as an exception to "posted entries are never edited or deleted". That rule is a CLAUDE.md non-negotiable (PO), but whether such a ledger is acceptable for statutory books under BHMS/NAS and NFRS from 2027 is accounting policy (Chief Accountant). **Proposal:** the PO's approval is enough to write M1 code; the Chief Accountant's confirmation is required before M4 exit and before any pilot. This is a new recommendation and not yet in the register.

**Why L4 and L5 are C.** L4 depends on A9 (who confirms a correction). L5 is about which evidence is sufficient for a changed source document. A provisional PO answer is enough for M1 because both are set in configuration or can be extended later.

## 4. Decisions: recommendation, alternative, consequence of rejection

Responsible: **PO** = Product Owner; **CA** = Chief Accountant; **PO + CA** = both in writing; **Eng → PO** = engineering tests, then the PO decides.

### 4.1 GL solution (L)

| ID | Question | Recommendation | Alternative | If rejected | Responsible | Status | Cat. |
|---|---|---|---|---|---|---|---|
| L1 | Does "rewritten, with a complete unchangeable copy and a confirmed report" satisfy "posted entries are never edited or deleted"? | Yes, as a documented exception for stock revaluation only | Corrections only as new entries: back-dated stock documents and cancellations refused after the next movement, or a custom reversal-based repost (large, close to rewriting ERPNext logic) | M1 as designed stops. The alternatives either block late entries entirely or need a new design | PO + CA (PO enough for M1 code; CA before M4 exit and pilot) | TECHNICAL RECOMMENDATION | C |
| L2 | Confirmation after the recalculation or before? | After, within the allowed days; before, for ginning runs and very late entries | Always before: a hold state per run with a preview | "Always before" needs a new hold-and-preview design; M4 exit is delayed | PO + CA (after A8, A9) | PENDING CHIEF ACCOUNTANT | C |
| L3 | Days late allowed without extra approval | Set with the Chief Accountant (the proof tested 3) | A fixed value chosen by the PO for dev only | M6 cannot start; late-entry control stays off | PO + CA (after A10) | PENDING CHIEF ACCOUNTANT | C |
| L4 | Who approves late entries and confirms runs? | Chief Accountant; CFO as second person | Chief Accountant only, with a deputy | Roles change in configuration; little code effect | PO + CA (A9 may change it) | TECHNICAL RECOMMENDATION | C |
| L5 | For changed source documents: comparison with the approval, or a full copy? | Comparison in the first version | Full copy of source documents and their child tables | Triggers on child tables of nine document types; larger M1 and more performance work | PO + CA (provisional PO answer enough for M1) | TECHNICAL RECOMMENDATION | C |
| L6 | Database owner detected but not prevented, until DB accounts are separated? | Dev yes; pilot and production no | Prevention already in dev | Prevention needs G35 (DB account separation), which may not start without permission; G56 is blocked until then | PO | TECHNICAL RECOMMENDATION | A |
| L7 | Which app holds the solution? | `twob_core` (`twob_core/ledger/`) | Keep a separate app permanently | A separate app must be installed on every site and company from the start (G47, G49); plan §2 and §13 rewritten | PO | TECHNICAL RECOMMENDATION | A |
| L9 | D18 exception for new ledger rows of a recorded repost | Yes, narrowed: GL Entry, Payment Ledger Entry, Advance Payment Ledger Entry; INSERT (`before_submit`) only; eight conditions of plan §3.2 | No exception; refuse late and cancelled stock documents once later movements exist | Today's defect stays: every repost that changes GL fails half way; stock and GL disagree. The alternative is a strict back-dating lock, hard for daily work | PO | TECHNICAL RECOMMENDATION | A |

L9 depends on L1: if L1 is rejected, L9 has no purpose.

### 4.2 Migration (M)

| ID | Question | Recommendation | Alternative | If rejected | Responsible | Status | Cat. |
|---|---|---|---|---|---|---|---|
| M1 | Archive as plain tables without DocTypes; screens later in `twob_ui` | Yes | DocTypes with read-only permissions | Each DocType needs G40, G44, G53 rules and REST, report and import paths closed; more attack surface | PO | TECHNICAL RECOMMENDATION | A |
| M2 | Proof app moved to `poc/` instead of deleted | Yes, after M3 on every site that has it | Leave it in `apps/` unused | Deleting would lose PoC evidence (CLAUDE.md). Leaving it risks a second copy of the same triggers being imported | PO | TECHNICAL RECOMMENDATION | A |
| M3 | Performance criteria of plan §7 (1.5×, 15 minutes, +100 ms p95, and the others) | Accept as targets now; pass or fail only after measurement in M4 | Other limits set by the PO | M4 has no exit criterion until limits are set | PO (criteria); Eng → PO (result) | TECHNICAL RECOMMENDATION | A, then D |

### 4.3 Chief Accountant (A)

| ID | Question | Recommendation | Alternative | If not answered | Responsible | Status | Cat. |
|---|---|---|---|---|---|---|---|
| A8 | When is a correction booked in the current period and when in the earlier one (also from 2027, NFRS)? What is material? | None from engineering (accounting policy) | — | L2 stays pending; M4 exit blocked; corrections may later need new entries instead of rewriting | CA | PENDING CHIEF ACCOUNTANT | B |
| A9 | Who confirms a correction in the ledger? | None | — | L2 and L4 stay provisional | CA | PENDING CHIEF ACCOUNTANT | B |
| A10 | How many days late may a stock document be entered? | None | — | L3 and M6 blocked | CA | PENDING CHIEF ACCOUNTANT | B |

### 4.4 Review questions (R)

| ID | Question | Recommendation | Alternative | If rejected | Responsible | Status | Cat. |
|---|---|---|---|---|---|---|---|
| R1 | Console and database owner | Dev: detection and audit until DB accounts are separated. Pilot and production: separate security requirement; detection alone is not enough | Prevention required now | Same as L6: blocked on G35 | PO | TECHNICAL RECOMMENDATION | A |
| R2 | Stock Ledger Entry in the D18 exception? | Exclude; `recreate_stock_ledgers` and valuation recalculation refused for scheduler runs | Include SLE | Wider exception; Administrator could insert stock rows inside a run; more tests and more risk | PO | TECHNICAL RECOMMENDATION | A |
| R3 | Parallel reposting and separate GL reposting | Off until each is tested; drift reported | Switch on now | Untested concurrency on shared vouchers; child repost errors swallowed (RIV line 1092); a parallel test must come first | PO (keep off); Eng → PO (switch on later) | TECHNICAL RECOMMENDATION | A |
| R4 | `Repost Accounting Ledger` and `Repost Payment Ledger` | Separate analysis and stage; not in M1 | Include in M1 | M1 grows by an untested area; the conflict must first be reproduced on a copy site | Eng → PO | TECHNICAL RECOMMENDATION | D |
| R5 | Content of the copy | Full old row always; report shows only changed columns; form of the new row (full or changed columns) decided after measurement | Store only changed columns of the old row | A reduced old row is not a complete copy and removes the basis of L1 | PO (old row); Eng → PO (new row) | TECHNICAL RECOMMENDATION | A, then D |

## 5. Answers needed from the Chief Accountant

Written, signed and dated. Engineering does not answer these and does not guess.

| # | Question | Decides | Blocks |
|---|---|---|---|
| A8 | Current period or earlier period for corrections (BHMS/NAS now, NFRS from 2027); materiality limit | L2 | M4 exit |
| A9 | Who confirms a correction in the ledger | L2, L4 | M4 exit (L4 final) |
| A10 | Days late allowed for a stock document | L3 | M6 |
| L1 (joint) | Is a GL rewritten by ERPNext, with a complete unchangeable copy and a confirmed report, acceptable for statutory books? | L1 final | M4 exit, pilot |
| L5 (joint) | Is comparison with the approved amount enough evidence for a changed source document, or is a full copy needed? | L5 final | M4 exit |

The questions are best added to the open Chief Accountant form ([C1_PO_DECISIONS_REQUIRED.md](../c1-ginning/C1_PO_DECISIONS_REQUIRED.md), section 4) so that one signed form covers them. That document is not changed by this package.

## 6. D18: separation of controls

| Control | Mechanism | Who enforces it | Can Desk / REST bypass? | Can the console bypass? |
|---|---|---|---|---|
| **INSERT** of new GL, PLE, APLE rows by Administrator | D18 exception: all eight conditions of plan §3.2 must hold; `before_submit` only; never cancel or change after submission | `twob_core/admin_policy.py` (new function called before refusal) | No: conditions 3–6 need a background job and database rows that Desk and REST cannot create | Yes, by creating a real recorded run (leaves RIV, cause row with user Administrator, run events, archive rows, A5 lines) |
| **DELETE** of GL, PLE, APLE, SLE rows | `BEFORE DELETE` trigger copies the full old row in the same statement; failure of the copy fails the delete | Database | No | Only the DB owner, by dropping the trigger (detected: A5 `QUERY_DDL`, per-chunk check, daily `verify`) |
| **UPDATE** of GL, PLE, APLE, SLE rows | `BEFORE UPDATE` trigger copies old and new row when an accounting column changes | Database | No | As DELETE |
| **Identification of the run** | Conditions 4–6: RIV `In Progress` in the database; last run event Started / Continued written after an empty protection check; cause row | Database state, read by `admin_policy` | No | Yes, only by making a real run (traced) |
| Python job check (condition 3) | Background job running, no web request | Python | No | Yes (forgeable); **never treated as a guarantee** |
| **Retry** | Person 1 writes "Restart asked"; a different person 2 executes; Administrator always refused; `restart_reposting`, `bulk_restart_reposting`, `execute_repost_item_valuation` overridden | `twob_core/ledger/runs.py` overrides | No (after the overrides; **today Administrator can restart**, RIV line 418) | Yes (traced) |
| **Coupling** | The exception refuses whenever `protection_gaps` is not empty (condition 5) and the check is repeated per chunk | `admin_policy` + `ledger/archive.py` | — | Console can drop a trigger between chunks; the next chunk stops |

**What D18 never does:** allow a DELETE or UPDATE, allow a Stock Ledger insert, allow a cancel, give a new right to any 2B role, or work when the triggers are missing. The triggers do not depend on D18; removing the D18 exception leaves the copy guarantee intact.

**Residual risk (console and DB owner).** Neither the exception nor the triggers can stop someone who holds the database owner's credentials. Every such action is traced, and the daily "rows outside recorded runs" check reports raw SQL changes. A row **inserted** by raw SQL is not seen (there is no INSERT trigger). Prevention needs separate DB accounts (G35). R1 and L6 ask the PO to accept this **for dev only**.

## 7. M1-A / M1-B or a single M1

### 7.1 The proposed split is not safe

| Problem | Reason |
|---|---|
| Exception before copy | M1-A would contain the D18 exception without the triggers. If that code ran on any site, a repost would delete GL and payment rows and write new ones with **no copy**: the G56 problem completes silently instead of failing as today. |
| Conditions depend on M1-B | Condition 5 needs an empty protection check, which comes from the triggers and the owner check (M1-B). Conditions 4–6 need the run registry. Without them the exception has nothing real to check, or is reduced to Python flags. |
| "Unit tests" give false comfort | Conditions 4–6 read database state. Tests without the triggers and the registry would only test mocks. |
| Retry left open | Two-person retry in M1-B means the Administrator restart bypass stays open while the exception exists. |

Splitting by layer is useful only in the **reverse order**: copy first, control second.

### 7.2 Recommended: reversed split

| | **M1-A′: copy layer** | **M1-B′: control layer** |
|---|---|---|
| Purpose | Make a complete copy of every deleted or changed ledger row; detect any gap | Let recorded reposts finish; close the retry bypass; recovery |
| Entry conditions | L7, M1, R5 (old row) APPROVED BY PO; readiness criteria 2, 5, 7, 10, 13 at design level; written permission for M1-A′ code and a test site | M1-A′ exit; L1 (PO), L9, R1, R2, R3 APPROVED BY PO; provisional PO answer for L4, L5; readiness criteria 1, 3, 4, 6, 8, 9 met; written permission for M1-B′ code including the D18 change |
| Files (planned) | New `apps/twob_core/twob_core/ledger/__init__.py`, `ledger/archive.py` (trigger text, `protect`, `protection_gaps` with owner check, seal, `verify`); entries in `twob_core/hooks.py` (`after_migrate` protect, hourly seal, daily verify); new audit action `Ledger Archive Sealed`; new `tests/policy/test_ledger_archive.py` and the copy-related part of `test_ledger_failures.py` | `twob_core/admin_policy.py` (new `repost_ledger_row_allowed`, called before refusal); new `ledger/runs.py` (run registry, `extend_doctype_class` for RIV, per-chunk check in `db_set`, restart overrides) and `ledger/late.py` (cause rows; late-entry days **off** until M6); `twob_core/hooks.py` (`extend_doctype_class`, `override_whitelisted_methods`, stock `doc_events`); settings fields in `TwoB Security Settings`; new tests for D18 boundary, bypass, recovery, company limits, `test_late_entries.py` |
| Not touched | `admin_policy.py`, G55 code (`audit.py`), ERPNext / Frappe core, C1, C2, `twob_ledger` | G55 code (unless its separate permission is given), ERPNext / Frappe core, C1, C2, `twob_ledger` |
| Security boundary | Adds no right to anyone. D18 unchanged: reposts that change GL still fail as today, but every row they touch is copied before the rollback | Exception limited to INSERT of three row types in a recorded run; refuses if M1-A′ protection has a gap; Administrator restart refused on Desk and REST |
| Tests | 23 proof tests moved (copy part); missing column; wrong trigger owner; trigger dropped; tampering; removed seal; restore under another user (design); in-bench trigger, seal and verify tests | One test per D18 condition and per row of plan §3.3, each with mutation; bypass tests (Desk, `run_doc_method`, `bulk_restart_reposting`, `execute_repost_item_valuation`) written first and failing on today's code; per-chunk stop; kill and repeated chunk; Advance Payment Ledger duplicates; company limits per 2B role; the 12 threat cases of plan §5 |
| Acceptance | All M1-A′ tests pass on the test site; each protection test fails when its protection is removed; full regression unchanged with M1-A′ installed (no new failures, no weakened tests) | All tests pass on the test site, mutation checks included; full regression green; the main case (late receipt before later movements) completes with every rewritten row archived, sealed and reported |
| Rollback | Code not installed on any working site; revert the listed files; test site removed only on the PO's word | Same; M1-A′ stays in place. If the D18 rule must be withdrawn, removing the exception returns D18 to today's behaviour without touching the copy layer |
| Separate PO permission | **Yes**: M1-A′ code; test site | **Yes**: M1-B′ code; D18 change in `admin_policy.py` |

**Installation rule.** Neither part is installed on `ui-run1`, `demo.localhost` or any other working site during M1. Installation happens in M3 with both parts together. M1-A′ may be installed alone only on the M1 test site.

**Test site.** M1 tests cannot run without a site. `ui-run1` already carries `twob_ledger` with the same trigger names, so M1 must use a new throw-away dev site. Creating it needs a separate permission.

### 7.3 Comparison

| | Proposed split (A then B) | Single M1 | Reversed split (A′ then B′) |
|---|---|---|---|
| Safe if work stops after the first part | **No** | — | Yes |
| Can start before L1 and L9 are decided | Yes, but unsafe | No | Yes (A′) |
| Size of each review | Small | Large | Small |
| Matches "copy before control" | No | Yes | Yes |
| Recommendation | Not recommended | Acceptable | **Recommended** |

If the PO prefers fewer permission steps, a single M1 is the safe alternative. It needs all decisions of section 9 before it starts.

## 8. Risks the PO is asked to accept

None of these is accepted until the PO says so in writing.

| # | Risk | Level | Proposed acceptance | Not acceptable for |
|---|---|---|---|---|
| 1 | Console and DB owner can bypass the exception or drop triggers; detected, not prevented (R1, L6) | High | Dev only, until G35 | Pilot, production |
| 2 | GL rows are still rewritten by ERPNext; the protection is a complete copy and a report, not immutability (L1) | High | Dev now; CA confirmation before pilot | Pilot without CA confirmation |
| 3 | Today's defect (reposts that change GL fail; stock and GL disagree) stays on every site until M3 / M5 reaches it | High | Until M5, with differences reported where G56 runs | — |
| 4 | Confirmation after the recalculation inside the allowed days (L2) | Medium | Until A8, A9 | Pilot without CA answer |
| 5 | Up to one hour between copy and seal (seal by `settle`) | Low | Dev and pilot; seal per chunk is an option | — |
| 6 | A row inserted by raw SQL is not seen (no INSERT trigger) | Medium | Same as risk 1 | Pilot, production |
| 7 | Archive growth with full rows (projection 130–210 MB per 20,000 movements) | Medium | Until measured in M4 (R5) | — |
| 8 | A trigger failure (dropped column, wrong owner after restore) stops postings of that ledger (fail closed) | Medium | Accepted by design; `protect` in migrate, emergency switch | — |
| 9 | `Repost Accounting Ledger` and `Repost Payment Ledger` stay outside M1 (R4); they probably still meet the D18 conflict; their deletions are copied by the triggers | Medium–High | Until the R4 stage | Pilot |
| 10 | ERPNext line numbers read from tags `v16.62.0` / `v16.65.0`, not from the running image | Low–Medium | Until rechecked at the start of M1 | — |
| 11 | Advance Payment Ledger rows may be duplicated by ERPNext during a repost (inferred) | Medium | Until tested in M1-B′ | Pilot |

## 9. Implementation permissions and minimal approvals

### 9.1 Minimal approvals to start M1

**Reversed split: M1-A′**
1. APPROVED BY PO: L7, M1, R5 (old row part).
2. Written permission: M1-A′ code in `twob_core`.
3. Written permission: one new throw-away dev site for M1 tests.

**Reversed split: M1-B′** (after M1-A′ exit)
1. APPROVED BY PO: L1 (for code; CA confirmation later), L9, R1, R2, R3.
2. Provisional PO answer: L4, L5.
3. Written permission: M1-B′ code including the D18 change in `admin_policy.py`.

**Single M1:** the union of both lists before any code is written.

A8–A10, L2, L3, M2, M3 and R4 do not block the start of M1. They block M4 exit (L1 CA confirmation, L2, L5 final, M3), M6 (L3, A10) or later stages (R4).

### 9.2 Permissions for the whole migration

Each separately and in writing:

| # | Permission | Phase |
|---|---|---|
| 1 | Code in `twob_core`: copy layer (M1-A′) | M1 |
| 2 | Code in `twob_core`: control layer, D18 change, RIV overrides (M1-B′) | M1 |
| 3 | A new throw-away dev site for M1 tests | M1 |
| 4 | Owner check for the G55 triggers in `twob_core.audit.protection_gaps` | M1 or later |
| 5 | A restored copy site for the M3 rehearsal, restore test and performance tests | M3, M4 |
| 6 | M3 on `ui-run1.localhost` | M3 |
| 7 | M2: move the proof app and its tests to `poc/` | M2 |
| 8 | M5: each further dev site; `demo.localhost` separately | M5 |
| 9 | M6: late-entry control on | M6 |
| 10 | R4 investigation on the copy site | Later stage |
| 11 | Each local commit | Any |
| 12 | Update of the decision register with the PO's decisions and this classification | After M0 |

## 10. Items not verified

- Readiness states in section 2 come from the documents and the proof evidence, not from a new run.
- Planned file names in section 7.2 are proposals; they will be fixed at the start of M1.
- Whether the Chief Accountant agrees that L1 needs a joint decision is itself unknown.
