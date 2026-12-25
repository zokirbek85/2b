# C1 data model and workflow

Date: 2026-12-21. Status: design. Names are proposals. Marks are explained in the [discovery report](C1_DISCOVERY_REPORT.md), section 2.

## 1. Principles

- One ledger: C1 writes no GL or stock rows. ERPNext writes them from one Stock Entry.
- The run holds the facts and the calculation; the Stock Entry holds the posting.
- Amounts are calculated on the server. A client can only send quantities and choices.
- All new code goes to a new app `twob_factory`. It is not created in phase A.

## 2. Documents

| Document | Purpose |
|---|---|
| Ginning run (`TwoB Ginning Run`) | Raw cotton, outputs, cost, result, status |
| Output row | One product of a run with quantity, price and result |
| Cost row | One processing cost of a run |
| Calculation version | Read-only record of every calculation |
| Split-off price (`TwoB Split-off Price`) | Approved price of one product for one company and period |
| Link field on Stock Entry | Points to the run; set only by the server |

## 3. Fields of the ginning run

| Group | Field | Required | Why |
|---|---|---|---|
| General | Company | Yes | Limits of access and accounts |
| | Posting date and time | Yes | Price, period and order of stock movements |
| | Source and target warehouses | Yes | Stock and warehouse rights |
| | Business unit (cost center) | Yes | Results per unit |
| | Shift, note | No | Information |
| Raw cotton | Item, quantity | Yes | Basis of the run |
| | Batch | If the item has batches | Correct cost of the batch |
| | Moisture, trash | No | Material balance; may become required for quality control |
| | Cost | System | Taken from the stock ledger, never typed |
| Outputs | Item, quantity | Yes, at least one product with a price | Basis of the split |
| | Main product mark | Yes, exactly one | Receives the rounding difference |
| | Waste mark | No | Shows that value 0 is intended |
| Losses | Difference in weight | System | Raw cotton minus all outputs |
| | Reason | If above the norm | Control. The norm is not decided |
| Cost | Type, amount, account | Yes, if there is processing cost | GL entry |
| | Supporting document | No | Evidence; the Chief Accountant may make it required |
| Price | Approved price record, price, source, date | System | Copied when calculated, so history can be restored |
| Result | Weight, cost, rounding difference | System | Not editable |
| | Version of the algorithm and of the calculation | System | Repeatable result |
| Links | Stock Entry, approval request | System | Trace |
| | GL and stock rows | Shown, not stored | No second register |
| Control | Status; who entered, confirmed, approved and when | System | Separation of duties |

Outputs heavier than the raw cotton are refused unless the Chief Accountant allows a reason (for example moisture).

## 4. Steps

| Step | Who | What happens | Status after it |
|---|---|---|---|
| 1 | Warehouse staff | Enter raw cotton, outputs and losses | Draft |
| 2 | Warehouse staff | Send for confirmation; quantities are locked | Waiting for quantities |
| 3 | Warehouse manager, another person | Confirm, or return with a reason | Quantities confirmed |
| 4 | Not decided, see below | Enter processing costs | Quantities confirmed |
| 5 | Server | Take approved prices, calculate, store the version, create the draft Stock Entry | Calculated |
| 6 | Warehouse manager | Send the Stock Entry for approval | Waiting for approval |
| 7 | Chief Accountant | Approve, or reject with a reason | Approved |
| 8 | Server | Post with the rights of the requester, as the approval engine does today | Posted |

Step 4: warehouse roles are a poor choice for entering costs. The proposal is the Accountant, but this is an addition to model B and needs a decision.

A change of quantity after step 3 or of cost after step 5 returns the run to the earlier step and voids the approval.

## 5. Approval on one document only

Two solutions were compared:

| Solution | Advantage | Disadvantage |
|---|---|---|
| **Approve the Stock Entry (recommended)** | The approval engine stays unchanged; what is approved is what is posted | The link to the run needs its own protection |
| Approve the run, and post the Stock Entry as a system posting | One screen for the user | Changes the list of recognised system postings in `twob_core`, a security-sensitive part |

Protection of the link, on the server:
- a user cannot set, change or clear it;
- the amounts of the Stock Entry must equal the stored version of the run, before submit and again on submit;
- one run has at most one Stock Entry that is not cancelled. A unique key in the database enforces it, so two parallel requests cannot create two.

If the cost of the raw cotton changes between approval and posting, the fingerprint of the Stock Entry changes and the approval is refused. **[code]** The run is then calculated again.

## 6. Correction and cancellation

A posted run is never edited. A mistake is corrected by cancelling the Stock Entry through an approved request and creating a new run that names the old one. Limits: [risk document](C1_REVALUATION_CANCELLATION_RISK.md).

C1 has no ledger archive of its own. It uses the site-wide solution for gap G56, which must exist first. The run keeps its approved result, so a later change of value stays visible.

## 7. Screens

In `twob_ui`, module Production, in uz-Latn, ru and en:
- list of runs with status, date, company and yield;
- form with quantities, material balance and result; step buttons only for the person who may use them;
- result panel: product, weight, cost, rounding difference, and a note that the method waits for accounting validation;
- links to the Stock Entry, stock ledger and GL rows, each with the reader's own rights.

## 8. Server functions

All accept only POST for changes, check role, company and warehouse, and lock the run before a change: send for confirmation, confirm or return quantities, calculate, create the Stock Entry, preview the result. No function accepts a cost result from the client.
