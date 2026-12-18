# G40–G42: fixes before A4 (stage 1)

> **Status: ACCEPTED / CLOSED — DEV ONLY** (PO, 2026-12-18, D39), on the evidence of the [security baseline audit](security-baseline-audit-g40-g55.md). G48 (order of the audit chain, [g45-fix.md](g45-fix.md)) was accepted with the same decision.

Date: 2026-12-14. Scope: local development only. No A4 right was granted or prepared. Product Owner decision Q8 (D28): these three weaknesses are closed and tested before A4.

Code: [company_scope.py](../../apps/twob_core/twob_core/company_scope.py) (new), [access.py](../../apps/twob_core/twob_core/access.py), [hooks.py](../../apps/twob_core/twob_core/hooks.py). No database structure change, no migration of data, no change to `policy.json`, no ERPNext or Frappe core change.

## 1. G40: audit trail and change history by company

**Cause.** Frappe limits a user to a company through link fields. An audit row points to its document with a doctype and a name, so Frappe did not limit it.

**Rule.** A user with a company limit sees a row of TwoB Approval Log or Version only if they may read the document it is about. The same condition serves lists, counts, exports and opening one row.

| Case | Result for a user with a company limit |
|---|---|
| Document of an own company that the user may read | Visible |
| Document of another company | Hidden |
| Document type the user has no read right on (e.g. payroll for an accountant) | Hidden in Version. In the log visible only if it belongs to an approval request of the own company, which the user could already read |
| Settings without a company (frameworks, rule versions, security settings) | Visible if the user may read that type |
| Deleted or unknown document | Hidden, unless an approval request of the own company exists |
| Log rows about a user (access changes) | Visible to those who may read access changes, if all companies of that user are own companies |
| TwoB Access Change, User Permission lists | Same company limit |

Users without a company limit and Administrator see what they saw before. Log rows are not rewritten, so the hash chain and the A6 vault are not affected.

**Consequence for audit.** Rows about site-wide technical records (Administrator sessions, workflows, property setters) are no longer visible to an auditor who is limited to one company. An auditor without a company limit sees them. Measured: the company auditor lost no row about a document of the own company.

**Speed** (about 40,000 log rows, dev): whole list 0.1–0.3 s, first page at most 0.11 s.

## 2. G41: standard roles

**Rule.** Only roles of 2B and the technical roles in `policy.json` (today `Desk User`) can be granted, to any user. Checked on the request and again on approval. Removing a standard role stays possible.

Two further ways were found while testing and closed:

- **Spelling.** MariaDB treats `2B system administrator` as the same role; the checks in Python did not. A Company Administrator could request it, and the approved change gave the System Administrator role. Names are now replaced by the stored name before any check. The same applies to users, document types and companies.
- **Has Role row.** Administrator could insert a role row directly, next to the User document, without a second person. Now refused.

Existing standard-role users on dev (C3 test users and the setup user) were not changed. They must not exist on a pilot site.

## 3. G42: company administrators

**Rule.** An administrator with a company limit handles a change only if the user's present companies, the companies in the change and the result are all own companies.

- Refused: a user of another company; adding another company; removing the last company (no company means all companies); a role for a user without a company; a user who has access to all companies; a warehouse, cost center or other value of another company.
- A Company Administrator who has no company at all handles nobody.
- Both persons are checked when the change is approved: the one who approves and the one who requested. Rejecting needs the same company right.
- System Administrators without a company limit work across companies as before.

## 4. Tests

| What | Where |
|---|---|
| HTTP: REST, client API, Desk list, counter, form, group count, CSV export; allowed and refused for each rule | [test_company_isolation.py](../../tests/policy/test_company_isolation.py) |
| In bench: sweep over every user with a company limit against plain SQL, real worker (list, background export, access request), deleted documents, forged documents, role profile, requests written before the rule | [test_company_scope.py](../../apps/twob_core/twob_core/tests/test_company_scope.py) |

Results (2026-12-14, dev site), logs in `evidence/sprint-1.3/`:

| Check | Result | Evidence |
|---|---|---|
| New tests before the fix | Failed, as expected | `g40-g42-before-fix-FAILED.log` |
| Full regression, two runs | Each: 44 + 95 in bench and 243 over HTTP passed, 23 skipped (22 A6 tests, which need `TWOB_A6=1`, and 1 payroll scale measurement) | `g40-g42-full-run1.log`, `g40-g42-full-run2.log` |
| Sweep over all test users with a company limit (79 and 80 users) | No audit row of another company visible | same logs |
| Each rule removed in turn (20 rules) | 19 caught at first; a test was added for the last one, then caught | `g40-g42-mutation-check.txt` |
| Hash chain after the tests | Intact, 40,795 entries | `verify_chain` |

Not run: the A6 tests (A6 was not changed) and an installation on a fresh site.

Two existing tests were adapted because they relied on the old behaviour:

- `test_requester_target_and_self_cannot_decide` used a company administrator to reject a change about a System Administrator. That is now refused (and asserted); the rest of the test is the same for two affected users.
- The C3 tests gave standard roles through an access change. They now create these local users from the server console ([standard_users.py](../../apps/twob_core/twob_core/tests/standard_users.py)); the C3 assertions are unchanged.

## 5. Found on the way, not changed

These are outside G40–G42 and need a decision: G43–G46 in [security-gaps.md](security-gaps.md). The most important is **G45**: one System Administrator can set the password of another and so act as both persons of a dual control.
