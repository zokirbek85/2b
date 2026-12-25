# C1 role and permission matrix

Date: 2026-12-21. Marks are explained in the [discovery report](C1_DISCOVERY_REPORT.md), section 2.

**Decided by the Product Owner on 2026-12-21 and confirmed again the same day: model B.** Warehouse staff enter the data, the warehouse manager confirms the quantities, the Chief Accountant approves the final calculation. No right is granted by this document.

## 1. Why the other models were not chosen

| | A | **B (chosen)** | C |
|---|---|---|---|
| Creates | Warehouse manager | Warehouse staff | Chief Accountant |
| Confirms quantities | Nobody | Warehouse manager | Warehouse manager enters them |
| Final approval | Chief Accountant | Chief Accountant | Chief Accountant, own document |
| Conflict of interest | Medium: one person sets the quantities | Lowest | High |
| Persons in the audit trail | 2 | 3 | 1 for the calculation |
| Fit with 2B | Partly | Yes | No: approving an own document is refused by the engine |

## 2. Proposed rights in model B

C create, R read, W change, F confirm, A approve. Empty = no access.

| 2B role | Ginning run | Quantities step | Split-off price | Stock Entry (unchanged) |
|---|---|---|---|---|
| Warehouse Staff | C R W (own warehouses, draft only) | | | As today; Repack is not among its operations |
| Warehouse Manager | R | F | | As today; Repack allowed |
| Accountant | R, cost rows (**not decided**) | | C R W (**not decided**) | R |
| Chief Accountant | R | | R A | R, approves the request |
| CFO | R | | R | R |
| Director | R (**not decided**) | | | |
| Auditor | R | | R | R |
| Other roles | | | | As today |

The rights for late stock entries and for the ledger archive are not part of this matrix; see the [risk document](C1_REVALUATION_CANCELLATION_RISK.md), section 12.6.

No role gets a right to BOM, Work Order, Job Card, Landed Cost Voucher or reposting. A4 stays closed.

## 3. Separation of duties

| Rule | Exists today |
|---|---|
| Who entered the run cannot confirm its quantities | No, new check in C1 |
| Who requested or created the Stock Entry cannot approve it | Yes, `assert_can_act` |
| One person cannot approve two levels | Yes, same function |
| Who entered a price cannot approve it | New document, same engine |
| Administrator cannot confirm, request, approve or post | Yes for approval and posting; the confirmation step needs the same check |

If one person holds both warehouse roles, the first rule still applies, because it compares persons and not roles.

## 4. Approval rules

Existing rules on `ui-run1` for company "2B Test Co": **[data]**

| Rule | Levels | Effect on C1 |
|---|---|---|
| Stock variance (Repack or Manufacture with a value difference) | Warehouse Manager, then Chief Accountant | A run with processing cost falls under it. The manager who requests cannot be level 1, so a **second** warehouse manager is needed |
| Stock Entry cancel | Warehouse Manager, then Chief Accountant | Only the Warehouse Manager may cancel a Stock Entry, so cancelling also needs a **second** manager |

A Repack without processing cost has no value difference and would need **no approval at all** under the present rules. **[code]**

Proposal: a separate C1 rule for posting, with one level, Chief Accountant, for every Stock Entry that belongs to a ginning run, with or without a value difference. The quantities are already confirmed in the run. For cancelling, a similar rule or a second manager; not decided.

Rules are configuration under two-person control. Phase B needs permission to create and activate the C1 rule on `ui-run1`. A condition that uses the link to the run is safe only if users cannot set the link ([data model](C1_DATA_MODEL_AND_WORKFLOW.md), section 5); otherwise any Repack could avoid the stricter rule.

## 5. Company and warehouse limits

- Stock Entry: `validate_stock_scope` checks company, warehouse and operation type. **[code]**
- Run and price: the same limits must be built for the new documents: list, form, report, API and link search.
- A reference to an item price, warehouse, batch or account of another company is refused on the server.

## 6. Audit trail

Recorded with person, time and reason: entry, sending, confirmation or return, calculation with version, request, approval or rejection, posting, cancellation, price approval. The hash-chained log is used; whether its list of actions accepts the two new steps (confirm, return) must be checked in phase B. **[assumption]**
