# G46: people see only the people who share a company with them

Date: 2026-12-16. Step 4 of the [security hardening plan](security-hardening-plan.md), decision 6 of its section 8. Scope: local development only. No accounting right (A4) was opened.

> **Status: ACCEPTED / CLOSED — DEV ONLY.** The Product Owner accepted G46 on 2026-12-16. The acceptance covers the implementation and the test results in the local dev environment. It does not mean production-ready or pilot-ready. Skipped tests were not run and do not count as passed. A4 rights stay closed.
>
> Limits that stay open:
> - The browser test `test_vat_in_the_desk_form` failed in full run 2 and can fail again now and then (section 5).
> - In each full run 23 HTTP tests and 1 bench test were skipped.
> - The e-mail address in `owner`, `modified_by` and `_liked_by` of shared master data is readable across companies (section 7).
> - A System Administrator without a company limit sees every account (section 2).

## 1. Cause

An account (`User`) has no company field, so Frappe's company limits never applied to it. Every signed-in person could search the names, e-mail addresses and phone numbers of all accounts of all companies. Several functions of Frappe also read accounts without any check, so even a person without a role received them.

## 2. The rule

A person sees themselves and the **enabled** accounts that share at least one company with them.

| Reader | Sees |
|---|---|
| Business user, company administrator, auditor with companies | Themselves and enabled people of the same companies |
| Person in two companies | The people of both |
| Account without a company, also a business role without a company limit | Only themselves |
| 2B System Administrator **without** a company limit | Every account, also disabled ones. They create accounts and grant companies. No new right: they had it before |
| 2B System Administrator **with** a company limit | As a company user |
| Nobody | Disabled accounts, accounts whose company was taken away. This takes effect at once, without a new sign-in |

Sub-companies count in both directions, so if A sees B, B sees A. A company permission that applies to one document type only does not make a colleague.

## 3. How it works

There is still one mechanism, `twob_core/company_scope.py` (G40, G43). No second permission system was added, no right was granted, no data is written or migrated, and Frappe and ERPNext are unchanged.

| Part | Role |
|---|---|
| `company_scope.visible_users` | The rule above, in one place. Everything below uses it |
| Hooks for `User` and `Contact` (`query_condition`, `has_permission`) | Lists, link fields, counts, search, export, reports, workers and a single record opened by its id |
| `overrides/people.py`, 30 functions | The functions of Frappe, ERPNext and Frappe HR that read accounts without a check: mentions, viewers, form, timeline, mail avatars, notifications, group counts, assignment, sharing, approver lists. The original runs; hidden people are left out or refused |
| `guard_links`, `guard_mentions` | Ids that a person types into a document or comment. Frappe copies the full name of a linked person, so a typed id was enough to read it. The refusal is the same as for an account that does not exist |
| `realtime/handlers.js` | Live messages over the websocket: who has a document open, new comments, changes in a list |
| `readiness.report` | Names a site whose cache still holds the old list of hooks |

**Contacts.** Frappe makes a contact with name, e-mail and phone for every account. These follow their account. A contact linked to a customer or supplier is business data and stays visible, also if its address belongs to an account.

**Authors in shared documents.** Customers, suppliers and items are shared by all companies. In the form and timeline an author from another company now appears as "Another user" (uz: "Boshqa foydalanuvchi", ru: "Другой пользователь"). The entry itself stays. Text written by a person keeps its words; only account ids in it are replaced.

## 4. Ways that were checked

| Way | Before | Now |
|---|---|---|
| 1. User list and link fields: REST v1 and v2, client API, Desk list, counts, grouping, project members | All accounts | Own companies |
| 2. Mentions, by first or last name; typed id in a comment | All accounts, also for a person without a role; a foreign person received a notification | Own companies; a foreign id is refused |
| 3. Viewers of a document: server function and live message | Names and e-mails of everybody, also of `Administrator` | Own companies. The right to the document is checked separately |
| 4. Contacts: list, e-mail field, address and phone rows, single contact, vCard, print | All accounts with phone numbers | Own companies |
| 5. Form, timeline, saving a shared document, mail avatars, typed id in a task, assignment, live list messages | Open | Closed |
| Export of people | Refused, no role has the right | Same |
| Background job | All accounts | Own companies |
| Global search | Accounts and contacts of accounts were not found | Same |
| Changed parameters, other letter case, id of another person, parallel requests | Open | Without effect |

Who sees whom, per company and channel, before and after: `evidence/sprint-1.3/g46-company-matrix.txt`.

## 5. Tests

| Check | Result | Evidence (`evidence/sprint-1.3/`) |
|---|---|---|
| New HTTP tests on the **old** code | 248 of 319 fail | `g46-before-fix-FAILED.log` |
| The same on the new code | 319 of 319 pass | full runs |
| Sweep in the bench: the rule for every pair of accounts against plain SQL | No difference | `twob_core/tests/test_people_visibility.py` |
| Site built and used with the old code, then updated | The final check asks for `migrate`; afterwards the protection is active, also after a second `migrate` | `g46-migrate-check.txt` |
| Each rule removed on its own | 59 of 59 noticed. Three were not noticed at first and got their own tests | `g46-mutation-check.txt` |
| Full regression on **two separate new clean sites**, including G40–G45 and G47–G53 | Runs 1 and 3 green: 814 HTTP tests passed, 138 + 95 bench tests OK (1 bench test skipped), audit chain intact. Run 2 was not green, see below | `g46-full-run1.log`, `g46-full-run3.log`, `g46-full-run2-FAILED.log` |
| Dev site | `clear-cache` and restart only. The old audit log entries are unchanged (same SHA-256), no new entry, no hook missing. 74, 16 or 3 of 134 enabled people are visible to the users of the three test company groups | `g46-dev-check.txt` |

**Run 2** had one failure: the browser test `test_vat_in_the_desk_form` lost its page while the form was being saved (813 passed). Repeated alone it passed 12 of 12 times. Under load the same error appeared with the G46 code (2 of 40 attempts) and without it (1 of 40), so it is a timing weakness of the test and not caused by G46. The test was not changed and may fail again now and then. Details: `g46-run2-failure-check.txt`.

In each run 23 HTTP tests (22 of A6, 1 payroll measurement) were skipped. They were not run and do not count as passed. No older test was changed or removed.

**Speed** with 5,000 additional accounts and contacts: lists, counts and a single record take about 30 to 95 ms.

## 6. What changes for users

- Assignment, mention and approver fields offer only people of the own companies.
- **A business user without any company** now sees only themselves and cannot assign or mention anybody. If somebody works for all companies, give them the companies explicitly.
- A leaver (disabled account) disappears from search. In old documents their entries read "Another user"; the approval log still names them. Old documents with their name can still be saved.
- A company administrator who requests access for a new person types the e-mail address, because a person without a company is not in the list.
- An HR manager links an employee to an account only after the account has received its company.

## 7. What remains

- **The fields `owner`, `modified_by` and `_liked_by` of shared master data** hold the e-mail address of the person. Somebody who may read a customer can read there who created, changed or liked it, also from another company. No name or phone number is shown. These are columns of the document; Frappe has no hook to hide them, and a changed value would damage the document when it is saved. The way out is an address without a person's name as account id, or separate master data per company. Both are decisions of the Product Owner.
- **The audit trail keeps names.** Approval log, approval status and access changes name the persons to readers who may read that record. This is their purpose.
- **Tasks and notifications that existed before** keep the name that was copied into them, for their own recipient only.
- **New gap G54 (outside this order; since fixed in dev, see [g54-fix.md](g54-fix.md)):** when a document is saved, the live list message tells its **number** to everybody who has the list of that type open, also in another company. The document itself stays closed (403), and the address of the person was removed from the message with G46. Found and measured during this work.
- **Update:** run `migrate` (or `clear-cache`) and restart the web workers, the queue workers **and the websocket service**; the last one loads `realtime/handlers.js` only at its start. Frappe also offers a realtime service written in Python, which does not load this file. 2B uses the Node service; the other one must not be used before it has the same rule.
- The server console and the database are outside the application (G4, G24).
