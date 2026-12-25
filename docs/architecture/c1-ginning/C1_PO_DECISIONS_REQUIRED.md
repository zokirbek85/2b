# C1 decisions required

Date: 2026-12-21.
**Status: C1 — A PHASE DOCUMENTATION COMPLETED / PENDING GL ARCHITECTURE DECISION**

## 1. Already decided (Product Owner, 2026-12-21)

| Decision | Limit |
|---|---|
| C1 is the next module | |
| Relative market value is the basis of the design | Not an accounting policy until the Chief Accountant confirms it |
| Model B for roles: Warehouse Staff enter data, the Warehouse Manager confirms quantities, the Chief Accountant finally approves the calculation. Confirmed again on 2026-12-21 | No right is granted yet |
| The GL problem is handled separately from C1 and before it (former P2) | Design only |
| The gap is registered as an open risk, G56 (former P3) | Not closed |
| Options 2 and 1 together are the **main candidate** for the GL problem | **Not finally approved.** Technical proof on `ui-run1` only |
| These seven documents | No commit |

**Not decided:** the final GL solution. The accounting method of C1 waits for the Chief Accountant.

## 2. Needed from the Product Owner before phase B

| No. | Question | Proposal of the engineering team |
|---|---|---|
| P1 | Final approval of the GL solution | See the separate list in section 3 |
| P4 | Who enters processing costs? | Accountant |
| P5 | Who enters split-off prices? | Accountant enters, Chief Accountant approves |
| P6 | Approval rules for C1: one level for posting; for cancelling a similar rule or a second warehouse manager? | One level, Chief Accountant, for posting; for cancelling two persons, not both warehouse managers |

P2 and P3 are answered. P7 is now L7.

## 3. GL solution: separate decisions of the Product Owner

Design: [risk document](C1_REVALUATION_CANCELLATION_RISK.md), section 12. These decisions do not depend on C1.

| No. | Question | Proposal of the engineering team |
|---|---|---|
| L1 | Does "rewritten, with a complete unchangeable copy and a confirmed report" satisfy the rule "posted entries are never edited or deleted"? | Yes, as a documented exception for stock revaluation only |
| L2 | Is confirmation **after** the recalculation enough, or must it come before? | After, within the allowed days; before, for posted ginning runs and later entries. Needs answers A8 and A9 |
| L3 | How many days late may a stock document be entered without extra approval? | To be set with the Chief Accountant (A10) |
| L4 | Who approves later entries and confirms results? | Chief Accountant; CFO as second person |
| L5 | Is the comparison with the approval enough for changed source documents, or is a full copy needed? | Comparison in the first version |
| L6 | Is it acceptable that a database owner is detected but not prevented, until database accounts are separated? | For development yes; for pilot and production no |
| L7 | Which app holds it? | `twob_core`, not `twob_factory` |
| L8 | May a technical proof be made on `ui-run1.localhost` only? | **Permitted on 2026-12-21 and carried out** ([results](../../../evidence/g56-proof/README.md)). The next step needs a new decision |
| L9 | May a recorded and protected repost write ledger rows although it runs as `Administrator` (exception to D18)? Without it every late or cancelled stock document that changes GL amounts leaves stock ledger and GL different | Yes, only for ledger rows and only inside a run recorded by the archive |

## 4. Needed from the Chief Accountant

| No. | Question | Needed for |
|---|---|---|
| A1 | Is relative market value accepted, for raw cotton and processing cost alike? | Final status of C1 |
| A2 | Which price sources are accepted, with or without VAT, and what applies without a price? | Price document |
| A3 | Which processing costs, on which accounts? | Cost rows |
| A4 | How are costs known only at month end treated? | Workflow |
| A5 | Does the rounding difference go to fiber? | Algorithm |
| A6 | How are waste and losses above the norm treated? | Special cases |
| A7 | Which accounts, and does the cost pass through a production account? | GL entries |
| A8 | When is a correction made in the current period and when in the earlier one, from 2027 as well? What is material? | GL option |
| A9 | Who confirms a correction in the ledger? | GL option |
| A10 | How many days late may a stock document be entered? | GL option |

A numbers here are question numbers; they are not the security tasks A1–A6 of the project.

A8 to A10 affect the GL decisions L1 to L4. The other answers may come during phase B, but C1 stays pending accounting validation until all are given.

## 5. Permissions needed for phase B

Phase B of C1 starts only after the GL solution is decided and proved. Each permission separately and in writing:
1. creating the app `twob_factory` in the repository;
2. installing it on `ui-run1.localhost` only;
3. creating test documents there;
4. creating and activating the C1 approval rules there;
5. any local commit.

Phase B starts with a proof of the risky part ([test strategy](C1_TEST_STRATEGY.md), section 1). If it fails, work stops and returns to the Product Owner.

## 6. Not part of C1

C2, A1–A4, N1, N2, G40–G55, separate database accounts, API keys, BOM and Work Order rights, production or pilot systems.
