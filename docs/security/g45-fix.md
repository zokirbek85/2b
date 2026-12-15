# G45: one administrator could act as two persons

Date: 2026-12-15. Scope: local development only. No A4 right was granted. Authorised by the Product Owner on 2026-12-15 (D31).

Code: [credentials.py](../../apps/twob_core/twob_core/credentials.py) (new), [access.py](../../apps/twob_core/twob_core/access.py), [emergency.py](../../apps/twob_core/twob_core/emergency.py), [audit.py](../../apps/twob_core/twob_core/audit.py), [admin_policy.py](../../apps/twob_core/twob_core/admin_policy.py), [hooks.py](../../apps/twob_core/twob_core/hooks.py). Database: one new field (`account_recovery` on TwoB Access Change) and three new log actions. No data is changed or removed by the migration. No Frappe or ERPNext core change.

> **Clarification added on 2026-12-15 (G50).** The conclusion of this document, that only the owner sets the sign-in data of an account, held for changes of the *User document*, for system administrators and for the ways listed in section 1. The later audit showed that it did **not** hold for `Administrator` on a site where web access is allowed: through the Setup Wizard, the outgoing mail account, OAuth tokens, API keys of other document types, the mail queue and the list of installed apps. These ways are closed in [g50-g44-fix.md](g50-g44-fix.md). The text, the tests and the acceptance evidence below describe the state of G45 at its acceptance and are unchanged.

## 1. Cause

Every maker-checker rule of 2B compares user names: the approver must be another user than the requester. Nothing protected the accounts themselves. Whoever could sign in under a second name could approve their own request. All of the following worked on dev before the fix:

| Way into the second account | Who |
|---|---|
| Set the password of the other account (nine entry points: REST v1 and v2, client API, Desk form, bulk edit, `change_password`) | System Administrator, Administrator |
| The same for the Chief Accountant, CFO or Director, and so approve documents | System Administrator, Administrator |
| Link an own external login (e.g. Google) to the other account | System Administrator, Administrator |
| Merge the other account into the own one. Frappe then also rewrites the names in the audit trail, so the log shows one person as requester and approver | Administrator (proven) |
| Set an API key or a reset key | Administrator |
| Work under another name (`impersonate`) | Administrator |
| Create an account, keep its password, and let a colleague approve the administrator role for it | System Administrator |
| Make a further administrator from the server console at any time (`bootstrap_admin`) | Server operator |

## 2. Rules now

| # | Requirement of the Product Owner | Rule |
|---|---|---|
| 1 | No administrator changes the password of another | Password, API key, reset key, external login and reset redirect of an account with roles are set only by its owner. Checked on the User document, so every interface and background job meets it. Applies to business users too, because they approve documents |
| 2 | Recovery follows maker-checker | **Account recovery** is an access change: one administrator requests, another approves. Then the old password, keys and sessions are removed and a link is mailed to the address of the account. The link is never shown to an administrator. Without outgoing e-mail the approval is refused and nothing changes |
| 3 | The approver is independent | Neither the requester nor the owner of the account can decide. Both administrators are checked again at approval, with the right for the roles the account holds |
| 4 | No self-approval by another session, API or interface | The check uses the signed-in user, never a value sent by the client. Impersonation, renaming and merging of accounts are refused. Decisions are locked, so simultaneous ones are handled one after another |
| 5 | Same control for roles, administrator rights and recovery | One procedure (`TwoB Access Change`) for all three. When an account gets its first 2B role or an administrator role, all earlier sign-in data is removed, so the creator's password ends |
| 6 | Emergency recovery is not a bypass | `emergency.recover_account` works only in an open emergency window on the server console, and only if fewer than two other System Administrators exist. The operator gets no link and no password. `bootstrap_admin` stops when two System Administrators exist; it accepts a password only on a test site |
| 7 | Every attempt is in the audit trail | New actions: *Credential Change*, *Credential Change Refused*, *Access Change Refused*. Refusals are written after the rollback they cause |

"Forgot password" by e-mail stays for business users: the link goes only to their own address. It is refused for administrators, and so is Frappe's login by e-mailed link.

## 3. Tests

[test_account_takeover.py](../../tests/policy/test_account_takeover.py) (HTTP, with a local test mail server) and [test_credentials.py](../../apps/twob_core/twob_core/tests/test_credentials.py) (in bench).

| Check | Result | Evidence (`evidence/sprint-1.3/`) |
|---|---|---|
| Attack tests on the old code | 32 failed, 10 passed, 9 errors. The complete attack (one person, two approvals) **succeeded** | `g45-before-fix-FAILED.log` |
| The same tests now, and those added later | 55 of 55 pass; the attack is refused | `g45-full-run1.log`, `g45-full-run2.log` |
| Full regression on a new site, twice in a row, with the G40-G42 tests | both green: in the bench 56 and 95 tests, over HTTP 298 passed and 23 skipped. Run 1 also skips one bench test that needs an earlier access change; it passes in run 2 | the same |
| Audit chain after each run | intact | end of both logs |
| Remove each of 26 rules in turn, with a fresh copy of the database every time | every removal makes a test fail | `g45-mutation-check-1.txt`, `-2.txt` |

The first removal round found four rules without a test; three tests were added or extended for them (`-2.txt`). The 23 skipped tests are 22 of A6 (they switch the database audit off for a moment) and the payroll measurement; G45 does not touch either.

### Found by the regression

Earlier runs failed. Their logs are kept with the suffix `-FAILED`.

- **The audit chain reported damage after parallel refused attempts (G48).** The order of the entries was a time taken before the lock. This was older than G45, but G45 logs every refusal, so an attacker could have caused false alarms on purpose. The order is now set under the lock and always moves forward. No old entry and no check was changed. Proof on the old code: `g45-chain-order-before-fix-FAILED.log`.
- **Tests that depended on old data of the dev site**: test administrators left behind (the new bootstrap rule then refused a third one), users created with roles directly, and the hourly limit for reset links. The test setup was corrected; no rule was relaxed.
- **One recovery test failed now and then.** Its search pattern cut off the first character of a link key that starts with `3`. Corrected after the first two full runs; then 60 of 60 repetitions passed on dev, and the acceptance runs below include the correction. The link itself was always valid.
- **G47 and G49** are gaps of a new installation. They are registered, not changed.

### Acceptance runs

Requested by the Product Owner on 2026-12-15, after the last correction of a test. Commit `9775c94` (the code and tests are those of `62e04db`), a new site, no uncommitted code.

| Check | Result | Evidence (`evidence/sprint-1.3/`) |
|---|---|---|
| Full regression, run 1 and run 2 | both green: 56 + 95 in the bench, 298 passed and 23 skipped over HTTP | `g45-acceptance-run1.log`, `g45-acceptance-run2.log` |
| The 55 attack tests once more on their own | 55 passed | `g45-acceptance-attack-tests.log` |
| Audit chain of the new site after each of the three | intact | end of each log |
| Audit trail of `dev.localhost` before and after | identical (44,980 entries, same SHA-256) | `g45-acceptance-dev-audit-log.txt` |

## 4. Incident on the dev site

The attack tests were first run against the **old** code on `dev.localhost`. The merge attack succeeded and Frappe rewrote the name of the test administrator `g45.admin@policy.test` to `sysadmin@policy.test` in existing log entries. `verify_chain` reports these entries as changed, as designed. The entries were **not** repaired: the Product Owner decided on 2026-12-15 that the trail is neither changed nor restored by hand. The chain checks in the regression therefore fail on the dev site (`g45-dev-run-FAILED.log`: 2 tests in the bench and 19 over HTTP; one more failed on the hourly limit). The full regression was run on a separate new site.

The attacks also changed the passwords of three test approvers and gave one test user the Auditor role; both were put back.

## 5. What remains

- **Server access.** A person with root or console access can set a password in the database or with Frappe's own command line. The application cannot prevent this (G33); the database audit (A5, A6) records it.
- **Mailbox.** Whoever reads the mailbox of an account can use a recovery link. Administrators need a personal mailbox that no colleague manages. The approver must check the address of a new account before approving.
- **E-mail is required** before a pilot: without it there is no recovery.
- **Three System Administrators are recommended.** With two, the loss of one password leaves only the emergency procedure.
- **Accounts made before this fix** may have a password that their creator knows. On a pilot site every account must be new or go through a recovery.
- **Refused approvals of documents** (approval engine) and refused activations of settings are blocked as before but not logged; only access and account attempts are.
