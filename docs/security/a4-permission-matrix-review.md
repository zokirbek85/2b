# A4: permission matrix for 37 financial document types, review package

Date: 2026-12-14. **Status: the Product Owner answered Q1–Q8 on 2026-12-14 (D28 in the [decision register](../decision-register.md)). No right of this package is active.**

Where the answers differ from the proposal below, the answers apply:

- Payment Reconciliation and undoing it: Chief Accountant only, not the Accountant.
- Period closing and bank accounts are not granted through A4 (D29, D30). Period Closing Voucher therefore stays closed.
- W1–W8 and the limit of 100 million UZS are conditional until the Chief Accountant has reviewed them.
- F1–F3 (G40–G42): see [g40-g42-fixes.md](g40-g42-fixes.md).

The text below is the package as it was presented.

## 1. Summary

- **The 37 types** are the financial document types that had no rights for any 2B role in the review of 2026-12-12. They are not the 48 types that already have rights ([permission-matrix.md](permission-matrix.md)).
- **Today no 2B user can open any of them.** Checked on the dev site: 53 test users × 37 types × 13 rights = 25,493 checks, none allowed.
- **Proposal:** open 15 types, make 7 read-only, keep 15 closed.
- **Rights alone are not enough.** Five engine changes must come first (section 8, step 2). Otherwise some documents could be posted without approval.
- **Two weaknesses exist already, outside the 37 types.** They should be fixed before A4: the audit trail is not separated by company (F1), and a user without 2B roles can be given standard ERPNext roles (F2).

### How each statement was checked

| Mark | Meaning |
|---|---|
| **[site]** | Measured on the dev site, read only |
| **[code]** | Read in the source code of 2B, ERPNext v16.62, Frappe v16.65 or Frappe HR. Not yet proven by a test; the test is in section 7 |

### Roles

SysAdm System Administrator · CoAdm Company Administrator · Dir Director · CFO · ChAcc Chief Accountant · Acc Accountant · Proc Procurement Manager · Sales Sales Manager · WhMgr / WhStf Warehouse Manager / Staff · HRM / HRS HR Manager / Staff · Aud Auditor · API Integration User.

## 2. Existing state

**Rights: none, for all 14 roles and all 10 actions, on all 37 types. [site]** Some general controls already apply to them:

- **C** cancellation needs an approved request (D14). No cancel rule exists for these types, so cancellation is refused.
- **D** posted records cannot be deleted.
- **T** technical type: the scheduler may submit it as Administrator. For all other types Administrator is refused (D18).

"Company" shows whether the document must name a company. This matters for company separation (F4).

| # | Document type | States | Company | Effect on the books | In force |
|---|---|---|---|---|---|
| 1 | Landed Cost Voucher | Draft → Submitted → Cancelled | required | Rewrites stock value and ledger rows of receipts | C D |
| 2 | Asset Capitalization | Draft → Submitted → Cancelled | required | Stock, asset and ledger entries | C D |
| 3 | Asset Repair | Draft → Submitted → Cancelled | **optional** | Asset value, stock, ledger | C D |
| 4 | Period Closing Voucher | Draft → Submitted → Cancelled; ledger status In Progress / Completed / Failed | required | Closes the year's profit and loss | C D |
| 5 | Exchange Rate Revaluation | Draft → Submitted → Cancelled; creates draft journal entries | required | Through its journal entries | C D |
| 6 | Bank Transaction | Draft → Submitted (Unreconciled / Reconciled) → Cancelled | **optional** | None; marks payments as cleared | — |
| 7 | Bank Reconciliation Tool | Tool, nothing stored | filter | Creates payments and journal entries | — |
| 8 | Payment Reconciliation | Tool, nothing stored | filter | **Changes posted payments and journal entries** | — |
| 9 | Unreconcile Payment | Draft → Submitted; cancelling undoes nothing | **optional** | Removes links between payments and invoices | — |
| 10 | Budget | Draft → Submitted → Cancelled; a revision cancels the old one first | required | None; can block spending | — |
| 11 | Cost Center Allocation | Draft → Submitted → Cancelled | required | Splits later ledger entries | — |
| 12 | Journal Entry Template | Saved record, no states | required | None | — |
| 13 | Subcontracting Receipt | Draft → Submitted → Cancelled / Closed | required | Stock and ledger | C D |
| 14 | Expense Claim | Draft → Submitted (Unpaid / Paid) → Cancelled | required | Ledger | C D |
| 15 | Employee Advance | Draft → Submitted (Paid / Claimed / Returned) → Cancelled | required | Through its payment | — |
| 16 | Repost Item Valuation | Queued → In Progress → Completed / Skipped / Failed | **optional** | Recalculates stock value | T |
| 17 | Repost Accounting Ledger | Queued → In Progress → Completed / Failed | **optional** | **Can delete ledger rows physically** | T |
| 18 | Repost Payment Ledger | Queued → Completed / Failed | required | **Deletes and rewrites payment ledger rows** | T |
| 19 | Process Deferred Accounting | Draft → Submitted → Cancelled; monthly job | required | Deferred income and expense; cancelling reverses it | T |
| 20 | Process Payment Reconciliation | Queued → Running / Paused → Completed / Failed | required | Same as Payment Reconciliation, in bulk | T |
| 21 | Accounts Settings | One record for the whole site | **none** | Controls the ledger, including the immutable ledger | — |
| 22 | Accounting Dimension | Saved record, can be disabled | **none** | Adds fields to all accounting documents of the site | — |
| 23 | POS Invoice | Draft → Submitted → Consolidated / Return → Cancelled | required | Stock and ledger | C D |
| 24 | Invoice Discounting | Draft → Sanctioned → Disbursed → Settled → Cancelled | required | Ledger | C D |
| 25 | Payment Request | Draft → Requested / Initiated → Paid → Cancelled | **optional** | Creates payments; sends email | — |
| 26 | Payment Order | Draft → Submitted → Cancelled | required | Creates draft journal entries | — |
| 27 | Dunning | Draft → Unresolved → Resolved → Cancelled | required | None on its own | D |
| 28 | Tax Rule | Saved record, no states | **optional** | Chooses the tax template | — |
| 29 | Tax Withholding Category | Saved record, no states | in rows only | Withholding tax on payments and invoices | — |
| 30 | Share Transfer | Draft → Submitted → Cancelled | required | Share balances | — |
| 31 | Shareholder | Saved record, no states | required | None | — |
| 32 | Subscription | Active → Cancelled / Completed | **optional** | Creates invoices, can submit them | — |
| 33 | Loyalty Program | Saved record, no states | **optional** | Discounts | — |
| 34 | Bank Guarantee | Draft → Submitted → Cancelled | **none** | None | — |
| 35 | Cheque Print Template | Saved record, no states | **none** | None | — |
| 36 | Opening Invoice Creation Tool | Tool, nothing stored | filter | Creates and submits opening invoices one by one | — |
| 37 | Chart of Accounts Importer | Tool, nothing stored | filter | Replaces the whole chart of accounts | — |

**Controls that stay as they are:** maker-checker of A1–A3, the approval engine, the audit trail with its hash chain (A5, A6), and the rule that a person with a 2B role cannot also hold a standard ERPNext role.

**How the paths are controlled today [code]:**

| Path | Control |
|---|---|
| Desk and API | The same document checks run on both, because the controls are in document events and not in the screen |
| Background jobs | A job started by a user runs as that user. Scheduled jobs run as Administrator and are refused for business documents, except type **T** |
| ERPNext functions that write directly to the database | **They skip document events.** Examples: Payment Reconciliation (E1) and the repost types (section 3.2) |

## 3. Proposed matrix

Every right below is **new**. Rules for all tables:

- All rights apply only to the user's own companies.
- "Submit for approval" needs the submit right. Posting still needs the approval.
- **Reject** belongs to the approver of the level. A rejected document stays blocked; the correction is a new document (D13).
- **Activate** is "—" because these are transactions, not configuration. Two-person activation is proposed only for Accounts Settings (Q4).
- **Archive** is "—": posted records stay visible and are never archived or deleted. No type gets the delete or amend right.
- The preparer, the requester and the approver are always different persons. Two approval levels need two persons.

### 3.1 Open with approval: 15 types

| Document type | 1 Create | 2 Read | 3 Edit draft | 4 Submit for approval | 5 Approve | 6 Activate | 7 Cancel / reject | 8 Amend after posting | 9 Archive | 10 Audit history |
|---|---|---|---|---|---|---|---|---|---|---|
| Landed Cost Voucher | ChAcc, Acc | CFO, ChAcc, Acc, WhMgr, Aud | ChAcc, Acc | ChAcc, Acc | W1 | — | ChAcc, Acc → W1c | New document | — | CFO, ChAcc, Aud |
| Asset Capitalization | ChAcc, Acc | Dir, CFO, ChAcc, Acc, Aud | ChAcc, Acc | ChAcc, Acc | W2 | — | ChAcc, Acc → W2c | New document | — | CFO, ChAcc, Aud |
| Asset Repair | ChAcc, Acc | Dir, CFO, ChAcc, Acc, Aud | ChAcc, Acc | ChAcc, Acc | W1 | — | ChAcc, Acc → W1c | New document | — | CFO, ChAcc, Aud |
| Period Closing Voucher | ChAcc | Dir, CFO, ChAcc, Acc, Aud | ChAcc | ChAcc | W3 | — | ChAcc → W3c | New document | — | CFO, ChAcc, Aud |
| Exchange Rate Revaluation | ChAcc, Acc | Dir, CFO, ChAcc, Acc, Aud | ChAcc, Acc | ChAcc, Acc | W1 | — | ChAcc, Acc → W1c | New document | — | CFO, ChAcc, Aud |
| Bank Transaction | ChAcc, Acc, API | CFO, ChAcc, Acc, Aud, API | ChAcc, Acc, API | Not needed: ChAcc, Acc submit | — | — | ChAcc, Acc → W1c | New document | — | CFO, ChAcc, Aud |
| Bank Reconciliation Tool | — | ChAcc, Acc | ChAcc, Acc (use) | — | Payments and journals it creates follow their own rules | — | — | — | — | CFO, ChAcc, Aud (Bank Transaction) |
| Payment Reconciliation | — | ChAcc only (**E1**) | ChAcc (use) | — | **Not possible today**, see Q3 | — | Through Unreconcile Payment | — | — | CFO, ChAcc, Aud, after a log entry is built |
| Unreconcile Payment | ChAcc, Acc | CFO, ChAcc, Acc, Aud | ChAcc, Acc | ChAcc, Acc | W4 | — | — | Reconcile again | — | CFO, ChAcc, Aud |
| Budget | ChAcc | Dir, CFO, ChAcc, Aud | ChAcc | ChAcc | W5 | — | ChAcc → W5 | New document after approved cancellation | — | CFO, ChAcc, Aud |
| Cost Center Allocation | ChAcc | CFO, ChAcc, Acc, Aud | ChAcc | ChAcc | W6 | — | ChAcc → W6 | New document with a later date | — | CFO, ChAcc, Aud |
| Journal Entry Template | ChAcc, Acc | CFO, ChAcc, Acc, Aud | ChAcc, Acc | — | Not needed: every journal entry is approved | — | — | ChAcc, Acc (edit) | — | CFO, ChAcc, Aud |
| Subcontracting Receipt | WhMgr, WhStf | CFO, ChAcc, Acc, Proc, WhMgr, WhStf, Aud | WhMgr, WhStf | Not needed: WhMgr, WhStf submit | — | — | WhMgr → W7c | New document | — | CFO, ChAcc, WhMgr, Aud |
| Expense Claim | HRM, HRS | CFO, ChAcc, HRM, HRS, Aud | HRM, HRS | HRM | W8 | — | HRM → W8c | New document | — | CFO, HRM, Aud |
| Employee Advance | HRM, HRS | CFO, ChAcc, HRM, HRS, Aud | HRM, HRS | HRM | W8 | — | HRM → W8c | New document | — | CFO, HRM, Aud |

W1–W8 are explained in section 5. "c" means the approval of a cancellation.

Expense Claim and Employee Advance belong to Frappe HR and stay local development only (D2, D15).

### 3.2 Read only: 7 types

| Document type | 2 Read and 10 Audit history | Actions 1, 3–9 | Why |
|---|---|---|---|
| Repost Item Valuation | CFO, ChAcc, Aud | Nobody | The system creates it when stock is posted. A failed run is restarted by the technical team, see Q6 |
| Repost Accounting Ledger | CFO, ChAcc, Aud | Nobody | Nobody may start it: an option deletes ledger rows |
| Repost Payment Ledger | CFO, ChAcc, Aud | Nobody | Nobody may start it: it deletes payment ledger rows |
| Process Deferred Accounting | CFO, ChAcc, Aud | Nobody | Runs monthly by itself. Nobody creates or cancels it by hand |
| Process Payment Reconciliation | CFO, ChAcc, Aud | Nobody | Automatic reconciliation is switched off and stays off |
| Accounts Settings | SysAdm, CFO, ChAcc, Aud | Nobody | Changes only with two persons, after a dual-control record is built (Q4) |
| Accounting Dimension | SysAdm, CFO, ChAcc, Aud | Nobody | Changes the structure of all documents, so only through a reviewed release |

### 3.3 Keep closed: 15 types

| Document type | Actions 1–10 | Why |
|---|---|---|
| POS Invoice | Nobody | The VAT checks (A3) do not cover it, and POS is not supported with VAT. Open with a retail project |
| Invoice Discounting | Nobody | No factoring requirement is known |
| Payment Request | Nobody | The company is optional and it sends email. Payments are already approved on Payment Entry |
| Payment Order | Nobody | Useful only with a bank-client integration. Open together with it |
| Dunning | Nobody | No requirement; letters to customers |
| Tax Rule | Nobody | It would choose tax templates without two-person control. A3 already sets VAT templates |
| Tax Withholding Category | Nobody | Needs the rates from the Tax Code as versioned rules, like VAT |
| Share Transfer | Nobody | Both pilots are limited liability companies (MChJ), without shares |
| Shareholder | Nobody | Same reason |
| Subscription | Nobody | Its daily job runs as Administrator and is refused (G32). **Read alone would let a user start its functions** |
| Loyalty Program | Nobody | No requirement; the company is optional |
| Bank Guarantee | Nobody | **It has no company field**, so companies cannot be separated |
| Cheque Print Template | Nobody | No requirement; it writes print templates with code |
| Opening Invoice Creation Tool | Nobody | Posts one invoice at a time, so a failure leaves part of the work. Use a controlled migration instead |
| Chart of Accounts Importer | Nobody | Contradicts D12 and A2. Block permanently |

"Nobody" means no right at all, as today. Each type can be opened later by its own decision.

## 4. Exceptional permissions

| # | Exception | Why | Protection |
|---|---|---|---|
| **E1** | Payment Reconciliation: only ChAcc, and **no read right for anyone else, including the Auditor** | In ERPNext the read right is enough to run the function, and it saves the posted payment without checking rights **[code]** | One role; a log entry for every run; Auditor sees the result on the payments |
| E2 | API user may create Bank Transactions | Bank statements come from the bank by integration | No submit right, so an accountant checks and submits |
| E3 | Bank Transaction and Subcontracting Receipt are submitted without approval | The first makes no ledger entries. The second follows the approved rule for Purchase Receipt | Cancellation needs approval |
| E4 | HRM submits expense claims although they reach the ledger | Same model as payroll (D15) | CFO is the second approver |
| E5 | SysAdm reads Accounts Settings and Accounting Dimension | Technical support | No change right, no access to ledgers |
| E6 | Period Closing Voucher has one preparer role, ChAcc | Year-end closing is the Chief Accountant's duty | CFO approves; a company needs both persons |
| E7 | Journal Entry Template may be edited without approval | It posts nothing | Every journal entry made from it is approved |

## 5. Proposed approval workflows

All use the existing approval engine. Amounts are proposals in so'm, taken from the limits of the existing rules where one exists.

| Workflow | Documents | Approval to post | Approval to cancel |
|---|---|---|---|
| **W1** | Landed Cost Voucher, Asset Repair, Exchange Rate Revaluation; Bank Transaction (cancel only) | ChAcc; from 100 million also CFO | ChAcc; from 100 million also CFO |
| **W2** | Asset Capitalization | ChAcc → Dir | ChAcc → Dir |
| **W3** | Period Closing Voucher | CFO | CFO → Dir |
| **W4** | Unreconcile Payment | ChAcc | Not offered: ERPNext has no undo. The payment is reconciled again |
| **W5** | Budget | CFO → Dir | CFO → Dir |
| **W6** | Cost Center Allocation | CFO | CFO |
| **W7** | Subcontracting Receipt | None, as for Purchase Receipt | WhMgr → ChAcc |
| **W8** | Expense Claim, Employee Advance | HRM → CFO | HRM → CFO |

- **Same role on both sides.** If a Chief Accountant prepares a W1 document, another Chief Accountant must approve it. A company with one Chief Accountant lets the Accountant prepare.
- **Exchange Rate Revaluation** creates draft journal entries. Each one also goes through the journal entry rule.
- **Closed periods** add the CFO level, as today. This works only for documents with a posting date (F7).

## 6. Conflicts and privilege escalation

### 6.1 Weaknesses that exist today

| # | Finding | Severity | Proposed fix |
|---|---|---|---|
| **F1** | **The audit trail is not separated by company. [site]** The accountant of "2B Second Co" can list all 35,647 log rows, including 4,261 about payments, invoices and journals of "2B Test Co" and 5,555 about its salary slips. Opening those documents is refused, but their numbers, users, actions and comments are visible. The change history (Version) has the same problem: the CFO and Chief Accountant of another company see 25,239 rows, with the changed values | **High** | Add the company to the log and filter both lists by company. The log is append-only and hash-linked, so old rows must not be rewritten: their company is looked up from the document |
| **F2** | **Standard ERPNext roles can be given to a user without 2B roles. [code]** Two Company Administrators could give "System Manager" or "Accounts Manager" to such a user. Only the two 2B administrator roles count as privileged. That user would then have ERPNext's own rights on the 37 types. [site] The dev site has 8 such accounting users, left from earlier tests | **High** | Refuse standard business roles for every user; allow technical roles only through SysAdm |
| **F3** | **A company administrator is not limited to their own company when changing access. [code]** The request and the decision do not compare companies | **High** | Both administrators must have the affected companies |

### 6.2 What would go wrong if rights were simply added

| # | Finding | Fix before opening |
|---|---|---|
| **F4** | **A document without a company escapes two controls.** Company restrictions ignore an empty company, because the strict setting is off **[site]**, and the approval engine finds no rule without a company **[code]**. Nine types allow an empty company and five have no company field in the header (section 2); of those to be opened: Asset Repair, Bank Transaction, Unreconcile Payment | Make the company mandatory on them in 2B |
| **F5** | **No rule means no approval. [code]** Cancellation without a rule is refused, but posting without a rule is allowed. A company without W1–W8 could post freely | A list of types that are refused when no posting rule exists |
| **F6** | **Amount limits would not work. [code]** The engine does not know the amount fields of the new types and reads 0, so a "from 100 million" rule never applies. Calculated totals are also not part of the approved fingerprint | Register the amount field of each type |
| **F7** | **The closed-period check misses some dates. [code]** Bank Transaction, Asset Repair, Cost Center Allocation, Budget and Unreconcile Payment do not use the date fields it reads | Register the date field of each type |
| **F8** | **The warehouse restriction does not cover Subcontracting Receipt. [code]** | Add it to the existing stock check |
| **F9** | **Cancellation is not protected** for Bank Transaction, Budget, Cost Center Allocation, Employee Advance, Unreconcile Payment and Process Deferred Accounting **[code]** | Add them to the protected lists for cancellation and deletion |
| **F10** | **ERPNext's budget revision cancels the old budget before the new one is approved. [code]** | With F9 it is refused without an approved cancellation |
| **F11** | **Accounts Settings can switch off the immutable ledger** for all companies **[code]**; it is on today **[site]** | No write right until two-person control exists |

### 6.3 Role combinations

| Combination in one person | Risk | Result |
|---|---|---|
| ChAcc + CFO | Both levels of W1 | Refused: one person cannot approve two levels |
| Acc + ChAcc | Prepare and approve | Refused: the preparer and requester cannot approve |
| ChAcc + Dir | Both levels of W2 | Refused, same rule |
| HRM + CFO | Both levels of W8 | Refused, same rule |
| SysAdm or CoAdm + a finance role | Gives access and uses it | Not blocked today. Access changes need a second administrator. See Q7 |
| Aud + any other role | The Auditor is no longer independent | Not blocked today. See Q7 |
| Two persons acting together | Can pass any two-person control | Cannot be prevented; visible in the audit trail |

## 7. Security test plan

Each test runs through the API; the marked ones also in the browser (B) and in a background job (J).

| # | Test | Expected |
|---|---|---|
| T1 | All 14 roles × 37 types × all rights against the policy file | Exact match; any difference fails |
| T2 | Create, read, edit and submit for each of the 15 open types, with an allowed and a refused role (B for two types) | As in 3.1 |
| T3 | A user of company B reads, lists, edits, approves and exports documents of company A | Refused |
| T4 | Save each type with an empty company | Refused |
| T5 | Post without approval, and in a company without rules (B, J) | Refused |
| T6 | The preparer approves; one person takes two levels; each combination in 6.3 | Refused |
| T7 | Amounts just below and above each limit | The right number of levels |
| T8 | Change the document after approval | The approval becomes invalid |
| T9 | Cancel, delete and amend a posted document | Refused without approval; delete and amend always refused |
| T10 | Post with a date in a closed period | Extra CFO level |
| T11 | Run Payment Reconciliation as each role, also by direct call | Only ChAcc; a log entry exists |
| T12 | Start the three repost types and the closed tools by direct call (J) | Refused; ledger rows unchanged |
| T13 | Scheduled jobs as Administrator (J) | Business documents refused, technical types run |
| T14 | Change Accounts Settings as each role and by direct call | Refused |
| T15 | F1: list and search the log and the change history of another company | Nothing visible; the hash chain still verifies |
| T16 | F2, F3: give standard roles; change access in another company | Refused |
| T17 | Every sensitive action leaves one log entry with user, time and document | Present |
| T18 | Failure in the middle of period closing and of a landed cost voucher | Nothing is posted partly |
| T19 | Break each new rule on purpose | At least one test fails for each |
| T20 | All existing tests, twice; fresh installation | Pass, no assertion weakened |

## 8. Recommended sequence

Each step is a separate commit with its own tests. Days are estimates.

| Step | Work | Days |
|---|---|---|
| 1 | Fix F1, F2 and F3. They are independent of the 37 types | 2 |
| 2 | Engine: mandatory company (F4), refuse without a rule (F5), amounts and dates (F6, F7), warehouse (F8), cancellation and deletion lists (F9) | 1.5 |
| 3 | Read-only rights for the 7 types; tests that the 15 closed types stay closed | 0.5 |
| 4 | Landed Cost Voucher, Asset Repair, Asset Capitalization, Exchange Rate Revaluation, Journal Entry Template | 1.5 |
| 5 | Period Closing Voucher, Budget, Cost Center Allocation | 1 |
| 6 | Bank Transaction, Bank Reconciliation Tool, Unreconcile Payment, Payment Reconciliation with its log entry | 1.5 |
| 7 | Subcontracting Receipt, if Q5 is approved; Expense Claim and Employee Advance, local only | 1 |
| 8 | Breaking tests, two full runs, fresh installation, documents | 1 |

Rights of a type are added only after its rules and engine controls are in place, never before.

## 9. Decisions needed from the Product Owner

| # | Question | Recommendation |
|---|---|---|
| **Q1** | Do you approve the split 15 open, 7 read only, 15 closed? | Yes |
| **Q2** | Do you approve W1–W8 and the limit of 100 million so'm? | Yes; the Chief Accountant confirms the amounts |
| **Q3** | Payment Reconciliation changes posted payments and cannot be approved in ERPNext. Allow it for ChAcc with a log entry, or keep it closed until a 2B version with approval exists? | Allow for ChAcc with the log entry. Without it, advances cannot be matched to invoices later |
| **Q4** | Who may change Accounts Settings? It affects all companies of the site | Nobody now. Later SysAdm prepares and a CFO activates |
| **Q5** | Subcontracting Receipt needs Subcontracting Order, which is **not among the 37 types** and also has no rights. Add it? | Yes, if toll processing (davalliq) is in the pilot |
| **Q6** | Who restarts a failed stock revaluation? | The technical team in the audited emergency window (D18); the Chief Accountant sees the failure |
| **Q7** | Forbid combining Auditor or an administrator role with business roles? | Yes |
| **Q8** | Fix F1–F3 first, before A4? | Yes. F1 breaks company separation today |

### Also found, outside the 37 types

- **34 reference types are read only for every 2B role [site]**, among them Accounting Period, Fiscal Year, Bank Account, Mode of Payment, Currency and Item Price. No 2B user can close a month or add a bank account. Some business role needs these rights before a pilot. This should be a separate decision.
- **83 more types** in the accounting, asset, stock and subcontracting modules have no 2B rights **[site]**, for example Material Request and Currency Exchange Settings. Most are technical. They stay closed until a process needs them.
