# G56: M1-B′ decision package for the Product Owner

Date: 2026-12-26. **Decision package only.** No code, test, site, database or audit record was touched to write it. No decision is taken here: every recommendation is the engineering team's, and only the Product Owner (PO) or the Chief Accountant (CA) decides, in writing.

It updates the M1 approval package of 2026-12-23 ([G56_M1_APPROVAL_PACKAGE.md](G56_M1_APPROVAL_PACKAGE.md)) for the state after M1-A′, G57, M3 and M2. That package and the register ([G56_PO_DECISION_REGISTER.md](G56_PO_DECISION_REGISTER.md)) are not changed by this document.

Built on:
- the D18 rule and recovery design: [G56_CORE_MIGRATION_PLAN.md](G56_CORE_MIGRATION_PLAN.md) §3, §5, §9 ("plan §n");
- the code review: [G56_PRE_IMPLEMENTATION_TECHNICAL_REVIEW.md](G56_PRE_IMPLEMENTATION_TECHNICAL_REVIEW.md) ("review §n");
- the M1-A′ reports: [G56_M1A_IMPLEMENTATION_REPORT.md](G56_M1A_IMPLEMENTATION_REPORT.md) §12, [G56_M1A_FINAL_ACCEPTANCE_REPORT.md](G56_M1A_FINAL_ACCEPTANCE_REPORT.md) §9, §15;
- decisions D43, D44, D45 in [decision-register.md](../../decision-register.md); gaps G56, G57, G35 in [security-gaps.md](../../security/security-gaps.md).

## 1. Summary

- **What M1-B′ is.** The control layer on top of the accepted copy layer (M1-A′). It lets a recorded stock repost finish its GL rewrite, it closes the Administrator restart path, and it adds recovery. Without it, every repost that must rewrite GL keeps failing half way under D18 on every site. Stock and GL then disagree. This is today's G56 defect.
- **What has changed since 2026-12-23.**
  - The copy layer exists and is accepted, dev only (D44).
  - The trigger owner checks for both G55 and G56 exist (D43).
  - The proof app is gone from every site (D45).
  - Readiness criteria 2, 5, 7, 12 and 13 of the old package are now met at dev level (section 3).
- **What the PO is asked for** (section 6) comes in three groups:
  - **5 approvals:** L1 (PO part), L9, R1, R2, R3;
  - **2 provisional answers:** L4, L5;
  - **3 confirmations of what the M1-A′ order already implied:** L7, M1, R5 (old row);
  - **plus 2 written permissions:** M1-B′ code including the D18 change, and the test site.
- **The Chief Accountant's answers do not block the start of M1-B′.** They are A8, A9 and A10, plus joint L1 and L5. They block M4 exit, M6 and any pilot. They should be asked now, because they take time. A draft in Uzbek is in Appendix A.
- **Residual risk to accept for dev only:** the console and the DB owner can still bypass the controls. This is detected, not prevented, until DB accounts are separated (G35).

## 2. What M1-B′ builds

All in `twob_core`, on top of `twob_core/ledger/archive.py`. No ERPNext or Frappe core change.

| # | Part | Behaviour | Planned place |
|---|---|---|---|
| 1 | Narrow D18 exception | Administrator may **submit (INSERT)** new GL Entry, Payment Ledger Entry and Advance Payment Ledger Entry rows only inside a recorded repost run, and only if all 8 conditions of plan §3.2 hold. Never DELETE, UPDATE, cancel, Stock Ledger Entry or any other document | `twob_core/admin_policy.py`: a new check called before the refusal |
| 2 | Run registry | Each Repost Item Valuation (RIV) that may rewrite GL gets a cause row (source document, person, reason) and run events (Started, Continued, Incomplete, Completed) in plain tables. The archive's `run` column is filled through `@twob_run`, set at the start of each chunk and reset at its end | new `ledger/runs.py` |
| 3 | Preflight and per-chunk check | A run starts only if `protection_gaps()` is empty. The check is repeated after every chunk through the RIV `db_set` call. A gap raises, so the chunk rolls back and the run stops | `ledger/runs.py` |
| 4 | Two-person restart | Person 1 asks for a restart with a reason; a different person 2 executes it. Administrator is always refused. `restart_reposting`, `bulk_restart_reposting` and `execute_repost_item_valuation` are overridden. **Today Administrator can restart a failed repost from Desk** (review §4) | `ledger/runs.py`, `hooks.py` overrides |
| 5 | Recovery | Runs with no progress for an hour are marked Incomplete. A repeated chunk is counted once in the report. Closing an accounting or stock period is refused while runs of that company wait or are incomplete | `ledger/runs.py` |
| 6 | Settings guard | Parallel reposting and separate GL reposting stay off; any drift is reported (R3) | readiness check |
| 7 | Late-entry days | The code may exist, but it stays **off** until L3 and A10 are answered (M6) | `ledger/late.py` |

**Not in M1-B′:** `Repost Accounting Ledger` and `Repost Payment Ledger` (R4, a later stage); any 2B role change; the archive screens (later, `twob_ui`); installation on any working site (M5, separately per site).

## 3. M1-B′ readiness

Criteria of plan §6, with today's state.

| # | Criterion | State on 2026-12-26 | Missing for M1-B′ |
|---|---|---|---|
| 1 | D18 exception designed | Partly: 8 conditions in plan §3.2 | L9, R2 approval; PO sign-off of the rule text |
| 2 | Copy guaranteed by DB triggers | **Met (dev):** 14 triggers, fail closed, owner check (D44) | — |
| 3 | Two-person restart | Design only (plan §9) | Code; the bypass tests must first fail on today's code |
| 4 | Desk / REST restart bypass tests | Listed (plan §5) | Written and run |
| 5 | Hash, seal, audit | **Met (dev):** seal chain, `verify`, `Ledger Archive Sealed` and `Damaged` (D44) | Run identifier in the report (part 2) |
| 6 | Recovery and idempotency | Partly: plan §9 | Per-chunk stop, repeated chunk, Advance Payment Ledger duplicates tested |
| 7 | Backup / restore | **Met (dev):** root import, then the `twob_*` keys of site config, then `bench migrate` (§14 of the acceptance report) | Runbook text for pilot; run tables included in the next restore test |
| 8 | Company isolation | Design only | Tests per 2B role and foreign company |
| 9 | Parallel reposting | Off today | R3 approval |
| 10 | ERPNext / Frappe compatibility | Partly: lines read from tags | Recheck in the running image at the start of M1-B′ (`db_set` per chunk, the background job marker of condition 3) |
| 11 | Performance method | Written (plan §7) | M3 criteria; measured in M4 |
| 12 | Rollback | **Met (dev) for M1-A′;** for M1-B′, removing the exception returns D18 to today's behaviour, and the copy layer stays | — |
| 13 | G55 compatibility | **Met (dev):** G57 owner check (D43) | — |
| 14 | Decisions | Not met | Section 6 |

## 4. Open decisions for M1-B′

Responsible parties:
- **PO:** the Product Owner;
- **CA:** the Chief Accountant;
- **PO + CA:** both, in writing;
- **Eng → PO:** engineering measures or tests, then the PO decides.

Status is as in the register; none is approved.

### 4.1 Needed before M1-B′ code starts

| ID | Question | Recommendation | Alternative | If rejected | Responsible | Status |
|---|---|---|---|---|---|---|
| L1 | Does "rewritten by ERPNext, with a complete unchangeable copy and a confirmed report" satisfy "posted entries are never edited or deleted"? | Yes, as a documented exception for stock revaluation only. PO approval is enough to write the code; the CA confirms before M4 exit and before any pilot | Corrections only as new entries. Back-dated stock documents and cancellations would be refused once later movements exist | M1-B′ as designed cannot be built. Today's defect stays, or a strict back-dating lock is needed | PO now; CA later | TECHNICAL RECOMMENDATION |
| L9 | A D18 exception for new ledger rows of a recorded repost? | Yes, narrowed: INSERT of GL, Payment Ledger and Advance Payment Ledger rows only, under all 8 conditions of plan §3.2 | No exception, with the back-dating lock above | Same as L1 | PO | TECHNICAL RECOMMENDATION |
| R1 | Console and DB owner | Dev: detected and audited, not prevented, until DB accounts are separated (G35). Pilot and production: a separate security requirement; detection alone is not enough | Prevention now | M1-B′ waits for G35, which needs its own permission | PO | TECHNICAL RECOMMENDATION |
| R2 | Stock Ledger Entry in the exception? | No. A RIV with `recreate_stock_ledgers` or valuation recalculation is refused | Include it | Wider exception: Administrator could insert stock rows inside a run | PO | TECHNICAL RECOMMENDATION |
| R3 | Parallel and separate GL reposting | Off until each is tested; drift reported | On now | Untested concurrency; child repost errors swallowed (review §5) | PO | TECHNICAL RECOMMENDATION |
| L4 *(provisional)* | Who confirms runs and approves late entries? | Chief Accountant; CFO as second person | CA only, with a deputy | Configuration only, little code effect | PO now; final after A9 | TECHNICAL RECOMMENDATION |
| L5 *(provisional)* | Changed source document: comparison with the approved amount, or a full copy? | Comparison in the first version | Full copy of source documents and their child tables | Triggers on child tables of nine document types; larger work | PO now; final PO + CA | TECHNICAL RECOMMENDATION |

### 4.2 Confirmations of what the M1-A′ order implied

The M1-A′ order described exactly these choices, and D44 accepted the result. The register still lists them as recommendations, because no written decision names them.

| ID | Choice already built | Recommendation | Responsible | Status |
|---|---|---|---|---|
| L7 | The solution lives in `twob_core` (`twob_core/ledger/`) | Confirm | PO | TECHNICAL RECOMMENDATION (built) |
| M1 | Archive as plain tables, not DocTypes | Confirm | PO | TECHNICAL RECOMMENDATION (built) |
| R5 (old row) | The full old row is always kept | Confirm; the form of the new row is decided after M4 measurement | PO; Eng → PO | TECHNICAL RECOMMENDATION (built) |

### 4.3 Not blocking the start, blocking later stages

| ID | Question | Responsible | Blocks |
|---|---|---|---|
| A8 | Current or earlier period for corrections (BHMS/NAS now, NFRS from 2027); materiality | CA | L2, M4 exit |
| A9 | Who confirms a correction in the ledger | CA | L2, L4 final, M4 exit |
| A10 | How many days late a stock document may be entered | CA | L3, M6 |
| L2 | Confirmation after or before the recalculation | PO + CA after A8, A9 | M4 exit |
| L3 | Days late without extra approval | PO + CA after A10 | M6 |
| L6 | Same as R1, for the record | PO | Pilot gate |
| M3 | Performance criteria of plan §7 | PO; Eng → PO for the result | M4 exit |
| R4 | `Repost Accounting Ledger`, `Repost Payment Ledger` | Eng → PO | A later stage, pilot |

## 5. Risks the PO is asked to accept for M1-B′ (dev only)

| # | Risk | Level | Proposed acceptance | Not acceptable for |
|---|---|---|---|---|
| 1 | The console and the DB owner can create a real recorded run, or drop triggers between chunks. This is detected (run rows, archive with DB user and connection, A5 log, the next chunk's check), not prevented | High | Dev, until G35 | Pilot, production |
| 2 | Condition 3 (background job, no web request) is a Python check and can be forged on the console. It is never counted as a guarantee; conditions 4–6 rest on database rows | Medium | Dev | — |
| 3 | GL rows are still rewritten by ERPNext. The protection is a complete copy and a report, not immutability (L1) | High | Dev now; CA confirmation before pilot | Pilot without CA |
| 4 | A row inserted by raw SQL is not seen (no INSERT trigger) | Medium | Same as risk 1 | Pilot, production |
| 5 | Advance Payment Ledger rows may be duplicated by ERPNext during a repost (inferred, not tested) | Medium | Until tested in M1-B′ | Pilot |
| 6 | `Repost Accounting Ledger` and `Repost Payment Ledger` stay outside (R4); their deletions are still copied by the triggers | Medium–High | Until the R4 stage | Pilot |
| 7 | Performance not measured yet | Medium | Until M4 | Pilot |

## 6. Minimal approvals and permissions to start M1-B′

Each in writing. The PO can answer with the item numbers.

1. **APPROVED BY PO:** L1 (PO part), L9, R1 (dev part), R2, R3.
2. **Provisional PO answer:** L4, L5.
3. **Confirmed by PO:** L7, M1, R5 (old row).
4. **Permission: M1-B′ code** in `twob_core`, including the D18 change in `admin_policy.py` and the RIV overrides, as in section 2.
5. **Permission: the test site.**
   - Recommended: keep using `g56-core-run1.localhost`. It already carries M1-A′ and was the M1-A′ acceptance site.
   - Alternative: a new throw-away site, which gives a clean start but needs the fresh-site seeding fixed first (acceptance report §15.4).
6. **Unchanged:** no installation on `ui-run1`, `demo.localhost` or any other working site (M5); no commit or push without the PO's word.

**Recommended order after the approvals:**
1. The bypass tests are written first and must fail on today's code.
2. Then come the run registry and preflight, then the D18 exception, then restart and recovery.
3. Every protection test is checked by mutation (it must fail when its protection is removed).
4. Full regression runs at the end.
5. The result goes into an implementation report, and then to the PO for acceptance, as with M1-A′.

**To send to the Chief Accountant now** (with the PO's word): the questions of Appendix A. They do not hold up M1-B′. Without the answers, M4 cannot finish and no pilot can start.

## 7. Items not verified

- The states in section 3 come from the M1-A′ evidence and the documents, not from a new run.
- The ERPNext line references are from the tags `v16.62.0` / `v16.65.0`; they are rechecked in the running image at the start of M1-B′.
- File names in section 2 are proposals.
- Whether the Chief Accountant agrees that L1 and L5 need a joint decision is itself unknown.

## Appendix A. Questions for the Chief Accountant (draft, Uzbek)

Written for the Chief Accountant; plain accounting terms, no technical names. To be sent only on the PO's word, preferably added to the open form of [C1_PO_DECISIONS_REQUIRED.md](../c1-ginning/C1_PO_DECISIONS_REQUIRED.md) §4, so that one signed form covers them.

> **Bosh buxgalterga savollar: ombor tannarxini qayta hisoblash**
>
> Agar ombor hujjati kechikib kiritilsa yoki bekor qilinsa, tizim keyingi harakatlarning tannarxini qayta hisoblaydi. Bunda o‘sha harakatlarning buxgalteriya yozuvlari (provodkalari) qayta yoziladi. Har bir eski yozuvning to‘liq nusxasi o‘zgartirib bo‘lmaydigan arxivda saqlanadi, va har bir qayta hisoblash bo‘yicha hisobot tuziladi.
>
> 1. **(L1)** Shunday tartib statutor hisob uchun maqbulmi: eski provodkalar qayta yoziladi, lekin to‘liq nusxasi va tasdiqlangan hisoboti saqlanadi? Hozir BHMS/NAS, 2027 yildan NFRS bo‘yicha. Agar maqbul bo‘lmasa, tuzatish faqat yangi provodka bilan qilinishi kerakmi?
> 2. **(A8)** Kechikkan yoki bekor qilingan hujjat sababli tuzatish qaysi davrda aks ettiriladi: joriy davrdami yoki hujjat sanasi bo‘lgan o‘tgan davrdami? Qaysi summadan boshlab tuzatish muhim hisoblanadi?
> 3. **(A9)** Bunday tuzatishni kim tasdiqlaydi? Tavsiya: Bosh buxgalter, ikkinchi shaxs moliya direktori.
> 4. **(A10)** Ombor hujjatini ko‘pi bilan necha kun kechiktirib kiritish mumkin, qo‘shimcha ruxsatsiz?
> 5. **(L5)** Asosiy hujjat (masalan, nakladnoy) keyin o‘zgarsa, uni tasdiqlangan summa bilan solishtirish yetarlimi, yoki hujjatning to‘liq nusxasi ham saqlanishi kerakmi?
>
> Javoblar yozma, imzo va sana bilan.
