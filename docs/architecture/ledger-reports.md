# Ledger reports (C2): ОСВ, account card, шахматка

Status: **IMPLEMENTED / PENDING ACCOUNTING VALIDATION** (local development, 2026-12-21). C2 is not closed. Open before acceptance: the Chief Accountant's answers (section 6), the NAS / IFRS book separation, and a run on the NAS chart. Not production-ready, not pilot-ready.

| Report | Name in the system | Shows |
|---|---|---|
| ОСВ | TwoB Trial Balance | Opening, turnover and closing balance per account, debit and credit; subtotals by group; a click on an account opens its card |
| Account card | TwoB Account Card | Opening balance, every entry with document, counterparty, corresponding account and running balance; the document opens beside the report |
| Шахматка | TwoB Correspondence Sheet | Turnover by debit account (rows) and credit account (columns); a click on an amount opens its documents |
| Entries behind a cell | TwoB Correspondence Entries | The documents of one cell; without accounts, every correspondence of the period |

Code: `apps/twob_uz/twob_uz/ledger/` (`source.py` reads, `pairs.py` finds correspondence, `reports.py` builds the reports), report records in `twob_uzbekistan/report/`. ERPNext and Frappe are not changed. The menu lines are in `twob_ui`.

## 1. One source

All reports read ERPNext's GL Entry through one `Scope` object. There is no second register and nothing is written. Amounts are summed as decimals to the tiyin.

- **Opening** = entries dated before the period.
- **Turnover** = entries dated within the period, without pairs cancelled within it (section 2).
- **Closing** = opening + debit − credit, calculated, never read from elsewhere.
- **Debit and credit balances** are kept apart per counterparty: one customer's debt and another customer's advance on the same account are both shown. A switch nets them.
- The report states debit = credit for opening, turnover and closing. With a filter that shows only a part of the ledger the check is not made, and the report says so.

## 2. Cancelled documents

2B keeps ERPNext's immutable ledger on. A cancelled document leaves its first rows as they are and adds swapped rows dated on the day of cancellation. Adding up all rows would count such a document twice.

| Case | Result |
|---|---|
| Posted and cancelled within the period | The pair is left out of the turnover. The report says how many documents. The card can show them, marked and not counted |
| Posted in November, cancelled in December | November does not change. The reversal is turnover of December, on the opposite side, marked in the card |
| The period covers both months | The pair is inside the period and is left out |
| A part of the document reversed | Only the reversed rows leave the turnover |

A reversal is recognised by ERPNext's own remark **and** by a first row of the same document with the same account, counterparty, cost center, currency and swapped amounts. A remark alone removes nothing.

## 3. Corresponding accounts

ERPNext does not store correspondence. Its `against` field is a text for people and can be wrong. The rules, applied to the complete document:

1. One debit account or one credit account: exact.
2. Several on both sides: `against` is used only to split the document into separate operations (for example revenue and cost of sales), and only if **every** resulting group balances on its own and has one account on one side.
3. Otherwise the amount is shown as **"Not determined"**, in its own row and column. It is never divided by proportion. The sheet shows the total of such amounts.

## 4. Rights

- Report roles: CFO, Chief Accountant, Accountant, Director, Auditor. No right was added; the reports use the existing GL Entry rights and the permission policy is unchanged (v1.7).
- The server checks the role, the GL Entry right, the company and every account and cost center passed in a filter. All rows are read with the reader's own permissions.
- The Company Administrator and all other roles are refused by the server. ERPNext's General Ledger and Trial Balance stay closed. A4 is not touched.
- Export to a file needs the `export` right on GL Entry, which only the Auditor has. Unchanged.

## 5. Verification

- `apps/twob_uz/twob_uz/tests/test_ledger_reports.py`, 19 tests. Rows are written and reversed by ERPNext's own posting functions. After each scenario the three reports are compared account by account. Covered: the PoC oracle (`expected_tb()`), a random ledger over two months, and 100,000 ledger rows in one month.
- `tests/policy/test_ledger_reports.py` and `test_ledger_reports_browser.py`: real documents posted and cancelled through the approval engine, balances recomputed from raw rows, all roles, two companies, the browser path from ОСВ to the document.
- Six deliberate faults were put into the code to see whether the tests notice. Five were caught at once. The sixth (believing `against` when only one group balances) was not, so a test was added for it.
- Evidence: `evidence/sprint-1.4-c2/`.

## 6. For the Chief Accountant to confirm

Each is built one way and can be changed in one place.

1. **Cancellation in a later month** is shown as opposite-side turnover of that month. The alternative is a negative (red storno) amount on the original side. The balance is the same, the turnover differs.
2. **Cancellation within one month** is left out of the turnover. The alternative is to show both.
3. **Debt and advance of one counterparty on the same account** are netted. On different accounts they stay separate.
4. **Opening entries and period closing entries** are ordinary entries by their date. Period closing itself is still open (D29).

## 7. Known limits

- **Finance books are not separated.** The C2 criterion also asks for a NAS / IFRS book switch; it was not in the PO's order of 2026-12-21 and is not built. No finance book is in use. Before one is, this must be added, or both books would be added together.
- The chart is ERPNext's standard chart. The reports order and show account numbers when they exist, and the tests use NAS-style numbers, but the real NAS chart (A2) has not been run through them.
- Шахматка has no counterparty, currency or cost center filter: a filter would cut documents apart and make the correspondence unreliable.
- With a currency filter the amounts are in the currency of the account; revaluation in so'm has no such amount.
- Printing uses the standard report print. A statutory print form is not built.

Full regression on `ui-run1.localhost`, 2026-12-21: 276 in-bench tests OK; 919 HTTP and browser tests passed, 0 failed, 23 skipped (22 need the A6 audit vault, 1 is the payroll load test). Audit chain intact, no protection gaps.
