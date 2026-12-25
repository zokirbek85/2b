# C1 test strategy

Date: 2026-12-21. Status: plan. No test exists or has been run. The GL solution (gap G56) is tested separately and before these tests: [risk document](C1_REVALUATION_CANCELLATION_RISK.md), section 12.9. Marks are explained in the [discovery report](C1_DISCOVERY_REPORT.md), section 2.

Site: only `ui-run1.localhost`, after the Product Owner allows test documents there. Every test uses named users, because Administrator cannot post. Tests are never weakened to pass.

## 1. First step of phase B: proof of the risky part

Before any screen is built, four questions are answered with real postings. If one fails, work stops and goes back to the Product Owner.

| No. | Question | Passed when |
|---|---|---|
| P1 | Does the Stock Entry of the recommended form post? | Reference amounts in Stock Entry, stock ledger and GL, to 0.01 UZS |
| P2 | Does the extension act during reposting? | Raw cotton 80m → 90m gives 72,090,225.57 / 20,496,240.60 / 1,413,533.83 |
| P3 | What happens to the GL rows during that repost? | Row names, amounts and creation times before and after are recorded; the result matches the chosen GL option |
| P4 | Does cancelling reverse everything? | Net quantity and value 0; the first GL rows still exist |

## 2. Calculation

| Test | Expected result | Accepted when |
|---|---|---|
| Ordinary split | Reference case | All amounts equal to the tiyin |
| Accuracy ±1 UZS | At least 1,000 random cases against an independent decimal calculation | Every other product within 0.01 UZS; the difference only in the main product |
| Sum | Products = raw cotton + processing | Difference exactly 0.00 |
| Waste with value 0 | Quantity received, value 0 | Other products unchanged; later issue of the waste also has value 0 |
| Quantity 0 | Row not posted | Clear information, no error from ERPNext |
| Total weight 0 | Refused | Nothing is created |
| No approved price | Refused | Message names product and date |
| Overlapping prices | Refused | Second price cannot be approved |
| Large amounts | 90 billion UZS and more | Exact to the tiyin |
| Recalculation | Same input, same result | Amounts equal; the old version still exists unchanged |

## 3. Ledger

| Test | Expected result | Accepted when |
|---|---|---|
| Posting | Run = Stock Entry = stock ledger = GL | Difference 0.00; debit = credit |
| Several runs on FIFO layers | Cost from the right layers | Equal to an independent calculation |
| Cancellation, same month | Net effect 0 | First GL rows exist; reversal rows added |
| Cancellation, next month | Reversal dated in the later month | Difference between stock and GL by date is measured and reported |
| Revaluation of raw cotton | According to the chosen GL option | No GL row disappears without a kept copy, or the operation is refused |
| Part of the fiber sold, no other stock | Cancellation refused | Nothing changed |
| Part of the fiber sold, other stock exists | Allowed or refused by the chosen option | Effect on the sale is shown and recorded |
| Closed period | Refused | Stock ledger and GL both unchanged |
| Period closed while a repost waits | No half result | Stock ledger and GL agree, or the difference is reported |
| Restore | Approved result can be shown later | Equal to the approval, also after a repost |

## 4. Access

| Test | Expected result | Accepted when |
|---|---|---|
| Each of the 14 roles × each action | As in the [role matrix](C1_ROLE_PERMISSION_MATRIX.md) | Every cell checked, also by direct API call |
| Other company | No access | 0 records in list, report, search and API |
| Other warehouse | Refused | Nothing saved |
| Confirming an own entry | Refused | Attempt changes nothing |
| Approving an own request | Refused | Same |
| Setting the link to the run by API | Refused | Link unchanged |
| Changing amounts in the Stock Entry | Refused, approval void | Not posted |
| Administrator | Cannot confirm, approve or post | Refusal is in the audit trail |

## 5. Parallel and repeated requests

| Test | Expected result | Accepted when |
|---|---|---|
| Two "create" requests at once | One Stock Entry | Exactly 1 in the database |
| Two approvals at once | One posting | One set of stock and GL rows |
| Same request repeated | No second effect | Counts unchanged |
| Two runs use the last raw cotton | One succeeds | No negative stock |

## 6. Audit trail and regression

- Every step has an entry with person, time and reason; the chain check reports no gap.
- For the chosen GL option: a repost that changes amounts always leaves the promised evidence.
- All existing tests pass; C2 results are identical before and after.
- Without a ginning link a Stock Entry behaves exactly as before: ordinary Repack, transfer and issue compared with and without the app.
- Deliberate faults (rounded percentages, difference to the wrong product, extension switched off, missing company check) must each be caught by a test.
