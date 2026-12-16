# G43 and G53: history only of documents the reader may open

Date: 2026-12-16. Step 3 of the [security hardening plan](security-hardening-plan.md), decision 5 of its section 8. Scope: local development only. G46 is unchanged. No accounting right (A4) was opened.

> **Status: ACCEPTED / CLOSED — DEV ONLY.** The Product Owner accepted G43 and G53 on 2026-12-16. The acceptance covers the implementation and the test results in the local dev environment. It does not mean production-ready or pilot-ready. Skipped tests were not run and do not count as passed. A4 rights stay closed.

| Gap | Before | Now |
|---|---|---|
| **G43** | The rule "history only of readable documents" (G40) applied only to users with a company limit. A System Administrator, and a Chief Accountant without a limit, read salary and payment amounts in the history of documents that were refused to them | The rule applies to every user. Only the account `Administrator` sees everything |
| **G53** (found during this work) | The list of approval requests was open to every business role of the company. A request carries the amount of its document, so warehouse, sales and integration users read single salaries | A request is visible only to a person who may open its document |

## 1. How it works

There is still one mechanism, `twob_core/company_scope.py` from G40. No second permission system was added.

| Part | Role |
|---|---|
| `query_condition` (Frappe hook `permission_query_conditions`) | Adds the condition to every list, count, search, export and report view, in the database query itself |
| `has_permission` (Frappe hook of the same name) | Checks one row opened by its name. It uses the same condition, so a list and a single row cannot disagree. The document type is read from the database, not from what the client sent |
| `REFERENCE` | The three types under the rule: Version (change history), TwoB Approval Log, TwoB Approval Request |
| `_readable_names` | The documents a person may open: the role right, the User Permissions and the hooks of Frappe |
| `_closed_by_a_row` | New. Frappe lists a document but does not open it when a row of its tables points to another company or warehouse. The history follows what can be opened |
| `TECHNICAL_HISTORY` | The exception below |

Frappe core is unchanged. No data is written or migrated.

**The exception.** A System Administrator without a company limit also sees the change history of exactly four types: System Settings, Workflow, Email Account and Custom Field. It covers their history only. It does not open the documents, the approval log or any other type, and it ends with the role.

**Deleted documents.** Their history is hidden from everybody except `Administrator`, because nobody can open the document any more.

## 2. Ways that were checked

Each way was tried by readers with and without the right, on salary assignment, payment, purchase invoice, journal entry and approval request.

| Way | Before, System Administrator | Now |
|---|---|---|
| REST v1 and v2: list, one row, other filters | Open | Closed |
| Client API: get, get_list, get_value, get_count | Open | Closed |
| Desk: list, counters, form, preview, search, link field, print view | Open | Closed |
| Counting with a text filter (guessing an amount) | Open | Closed |
| Version tools (comparison, list of versions), dashboards | Open | Closed |
| CSV and Excel export | Closed, no export right. The Auditor exports only the own scope | Same |
| Timeline and document information in the form | Closed | Same |
| Other company: foreign names in the hands of a limited user | Closed (G40) | Same |
| Background job and background export | Open for lists | Closed |
| *Audit Trail* comparison, the report *Calculated Discount Mismatch*, deleted documents, comments, mail queue, error and access logs | Closed | Same |
| Parameters such as `ignore_permissions`, `user`, `parent`, other spellings of the type | Without effect | Same |

Error messages contain no amounts. 240 parallel requests of allowed and refused readers did not mix.

## 3. Tests

| Check | Result | Evidence (`evidence/sprint-1.3/`) |
|---|---|---|
| New HTTP tests on the **old** code | 29 of 75 fail. A System Administrator gets the history of a closed document in 19 ways | `g43-before-fix-FAILED.log` |
| The same on the new code | 75 of 75 pass | full runs |
| Independent sweep in the bench | Every row that any user sees belongs to a document which Frappe's own check opens for that user; the four types excepted | `twob_core/tests/test_change_history.py` |
| Site built with the old code, then updated | The final check reports the missing protection until `migrate`; afterwards it is active, also after a second `migrate` | `g43-migrate-check.txt` |
| Each rule removed on its own | 23 of 23 noticed. Four were not noticed at first and got their own tests | `g43-mutation-check.txt` |
| Full regression on **two separate new clean sites**, including G40–G42, G44, G45 and G47–G52 | Both green: 119 and 95 tests in the bench, 495 over HTTP. Audit chain intact (4,264 and 4,262 entries) | `g43-full-run1.log`, `g43-full-run2.log` |
| Dev site | All 44,986 log entries unchanged (the older ones with the same SHA-256 as before step 2), no new entry. No salary row is left for System Administrator, Chief Accountant, Director, accountant or warehouse staff; CFO and Auditor keep all 3,500 | `g43-dev-check.txt` |

In each run 23 HTTP tests (22 of A6, 1 payroll measurement) and one bench test were skipped; they were not run and do not count as passed. The bench test needs an earlier access change. It passed in an additional run on the used second site (119 of 119, none skipped, sweep over 63 users and 40,224 documents: `g43-bench-used-site.log`).

**One older test was changed, because the policy changed.** `test_administrators_without_a_company_limit_still_see_every_change` demanded the opposite of the new rule. It is now `test_only_the_administrator_account_sees_every_change` and checks that a System Administrator is refused. No other older test was touched.

**Speed on dev data** (30,257 history rows, 44,986 log rows): a page of 20 rows takes up to about 65 ms, a count up to about 140 ms, a single row under 1 ms.

## 4. What changes for users

- System Administrators see 3,811 instead of 30,257 history rows on dev: access changes, users, approval rules, accounting settings and the four technical types.
- Warehouse, sales, procurement, accounting and integration users see only approval requests of documents they may open. The list of requests waiting for a person's decision is unchanged, because an approver always needed the right to read the document.
- Auditor and CFO see the same history and requests as before for documents they may open.
- **An auditor without a company limit** no longer sees approval log entries about types the role cannot open, for example mail accounts or workflows. A limited auditor never saw them. Entries about people stay visible. No such account exists on dev.

## 5. What remains

- **Update without `migrate`.** Frappe keeps the list of hooks in its cache. After an update the protection of approval requests starts with `migrate` or `clear-cache`. `twob_core.readiness.report` names this state. Both are part of the [runbook](../deployment/installation-runbook.md).
- **Fields with a higher level.** The history shows all changed fields of a readable document, also those that the form hides by field level. On dev this concerns *User* (user type, roles, hash of a used reset key) and one checkbox on purchase documents. Passwords and API secrets are stored as `*****`. No amount is affected. If amounts get a field level later, this must be solved first.
- **The server console and the database** are outside the application (G4, G24).
- G46 is open, as planned.
