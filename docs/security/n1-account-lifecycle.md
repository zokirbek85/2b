# N1: account lifecycle

Date: 2026-12-18. Order of the Product Owner "N1: account lifecycle security hardening" (D38). Found by the [security baseline audit](security-baseline-audit-g40-g55.md). Scope: local development only. No A4 right was opened. ERPNext and Frappe are unchanged. N2 (API keys), the separation of database accounts and D8 were not started.

**Status: ACCEPTED / CLOSED — DEV ONLY** (PO, 2026-12-18, D40). The acceptance covers the implementation and the test results below, on the evidence of commits `2214761` (code), `e5aa9f9` (tests), `76d2c4e` (evidence), `ad5908a` (docs). The remaining limits of section 5 stay. Not a production-ready or pilot-ready status.

## 1. Cause

Whether an account is enabled is the field `enabled` of Frappe's User document. 2B protected:
- roles and user permissions (G41, G42, two persons);
- sign-in data (G45, only the owner).

`enabled` was outside both protections. Proven on the old code (`n1-before-fix-FAILED.log`):

- One 2B System Administrator enabled a disabled account through REST, `frappe.client.set_value`, the Desk form and bulk update. The old roles came back with it.
- Disabling worked through the same four ways, without a reason and without an entry in the 2B audit trail. Only Frappe's change history (`Version`) recorded it.
- One administrator could disable the other System Administrators.
- ERPNext enables and disables the account linked to an employee from the employee status, with `ignore_permissions`.

## 2. Decisions of the Product Owner (2026-12-18, before the implementation)

| Question | Answer |
|---|---|
| Minimum of enabled System Administrators | **Two**, so that two persons can always decide. Inside an emergency window of the server console (D18) one may remain, never none |
| Validity of an enable request | **72 hours** |
| ERPNext's employee status | **Blocked**: it never changes the account |

## 3. What changed

| Part | Change | File (`apps/twob_core/twob_core/`) |
|---|---|---|
| Guard | Every change of `enabled` outside the 2B lifecycle is refused, whoever asks: REST, Desk, bulk update, data import, background job, ERPNext employee status, migrate and patches, Administrator, `bench disable-user`. The check runs in `User.before_validate`, which Frappe runs even when validation is skipped. Only the installation of a new site is exempt. Each refusal is an entry "Access Change Refused" | `lifecycle.py` `guard_enabled`, `hooks.py` |
| Disable | `disable_account(user, reason)`: immediate, by one administrator; the reason is mandatory; entry **"Account Disabled"** with who, whom, when and why. Sessions, the API key and OAuth tokens end in the same transaction. Live messages stop, because the websocket service checks the account at each message (G54). The owner's password stays | `lifecycle.py` |
| Who may disable | A 2B System Administrator; a 2B Company Administrator only for accounts inside all of their companies and never an administrator (the G42 rule). Administrator only from the server console inside an emergency window | `lifecycle.py`, `access.py` rules reused |
| Enable | `request_account_enable(user, reason)` by one administrator. The decision goes through the usual `approve_access_change` / `reject_access_change` by a **different** administrator. Requester and decider must both be allowed to handle the account and its companies. Checked again at approval: still disabled, no role outside the 2B policy (G47), both persons still allowed. Entries: "Access Change Requested", "Access Change Approved" or "Rejected", **"Account Enabled"** | `lifecycle.py`, `access.py` (`_decide` hands an enable request to `lifecycle.decide_enable`) |
| No old roles | The approved enable removes every business role; the entry "Account Enabled" names them. A role is given again only by its own two-person access change. The first role again removes the old sign-in data (G45) | `lifecycle.py` `apply_enable` |
| Wrong state | Enabled already, a second open request, a decided request: refused. A request older than 72 hours is marked **Expired** when somebody tries to approve it or asks again; the attempt is recorded | `lifecycle.py` |
| Two System Administrators | A disable that would leave fewer than two enabled System Administrators is refused (one inside an emergency window). The account itself is counted too: nobody disables the own account below the minimum. All System Administrator accounts, then actor and target, are locked in one fixed order. A request whose actor was disabled in the meantime is refused | `lifecycle.py` |
| Data model | TwoB Access Change: field `enable_account`, status `Expired`. TwoB Approval Log: actions `Account Disabled`, `Account Enabled`. Column types unchanged; no stored row changed | two DocType files |

**Found during the implementation.** Frappe's own logout of a disabled account (`sessions.delete_session`, called from `User.validate`) commits the transaction. That released the locks before the account was written. In the first version, the parallel test ended with **one** System Administrator: three of five simultaneous disables passed.

Now 2B ends the sessions itself in the same transaction and keeps Frappe's logout out of the save. Since then the parallel test has passed in three rounds on each of three sites.

## 4. Tests

| Check | Result | Evidence (`evidence/sprint-1.3/`) |
|---|---|---|
| New tests on the **old** code | 15 failed, 4 errors, 3 passed (HTTP); bench 1 failure, 4 errors. The failures are the weakness itself: enabling alone through REST, client, Desk and bulk update; disabling without reason through the same ways. The errors: the new functions do not exist yet | `n1-before-fix-FAILED.log` |
| New code, HTTP (22) | Enabling alone refused in 4 ways. Disabling without the lifecycle refused in 4 ways. Disable is immediate, recorded, and ends session and key. Reason mandatory (3 cases). Who may disable. Enable needs a second administrator and gives no role back; a role again needs its own access change. The approver must hold the company. Wrong state, 72 hours, rejection is final. Nobody enables the own account. Employee status. Two System Administrators remain. Parallel disabling never goes below two (3 rounds) | `n1-full-run1.log`, `n1-full-run2.log` |
| New code, bench (6) | Every direct way refused: Administrator, skipped validation, background job, data import, migrate and patch. Other fields of a disabled account stay editable. Administrator disables only in an emergency window. The window keeps the last System Administrator. Without a window two remain. The approved enable gives no role back | same |
| Clean sites `n1-run1`, `n1-run2` | Right after installation and after two migrates: guard registered, new field and actions present, audit triggers in place, chain intact, live messages in force, policy drift 0, Administrator refused on the web | `n1-clean-site-run1.txt`, `n1-clean-site-run2.txt` |
| Full regression on both new clean sites, with G40–G55 | **Both green.** 877 HTTP tests passed, 23 skipped, 0 failed; 160 (1 skipped) + 95 bench tests OK; audit chain intact (4,599 and 4,592 entries) | `n1-full-run1.log`, `n1-full-run2.log` |
| Dev site | One `migrate`. The 44,986 old audit entries have the same SHA-256 before and after (also over all 22 columns). Triggers in place. The chain reports the same 18 old problems; nothing was repaired. Six enabled System Administrators | `n1-dev-check.txt` |

In each full run 23 HTTP tests and 1 bench test were skipped, as before. They do not count as passed.

The parallel test, the WebSocket stop (`test_an_ended_account_receives_nothing`) and the G46 people tests ran in both full runs.

**Existing tests that changed.** Three places wrote `enabled` directly, a way that N1 now refuses. They use the lifecycle now; no assertion was removed:

| Place | Before | Now |
|---|---|---|
| `tests/policy/test_live_messages.py`, ended account | REST `enabled = 0` | `disable_account` with a reason; same assertions (nothing received, connection closed) |
| `tests/lib/people.py`, the disabled person of G46 | REST `enabled = 0` | `disable_account` |
| `twob_core/tests/test_new_site.py`, G47 | "an account with 2B roles comes back as before": enabled by one save | That save is now **refused** (N1). The approved path (`apply_enable`) is not stopped by G47. The first part (an account with System Manager is not enabled again, message names the role) is unchanged |

**Evidence history.** `n1-before-fix-FAILED.log` was taken with the first version of the employee test. That test then expected the employee link to work. The application refuses the link itself, because ERPNext adds its role Employee (G41), so the test was changed to assert exactly that.

Two test-site states were caused by earlier probes, not by N1:
- `sales@policy.test` had been disabled by the audit probe, so `test_forgotten_password_link` failed once on `audit-run1`. It passed after the account was enabled with the test helper.
- The first, faulty parallel round left three test administrators disabled on `audit-run1`; they were enabled with the test helper.

## 5. What remains

- **Raw database writes** (`frappe.db.set_value`, `db_set`, SQL) from server code or the console are not seen by the guard. This is the same limit as G33. The test helpers use such writes on test sites only (`allow_tests`, console, `*.test` accounts).
- **Deleting an account** (only Administrator; no 2B role has the right) disables it as part of Frappe's deletion. An account with entries in the audit trail is not deleted (G55). Production: `twob_admin_web_access = deny`.
- **On a site with exactly two System Administrators** one of them can be disabled only inside an emergency window from the server console, or after a third administrator was added. This is the PO's choice; G45 recommends three.
- **User permissions stay** after an enable; only roles are removed. Without a role they open nothing.
- **An expired request** is marked Expired only when somebody acts on it. Until then the list shows it as Pending, but it cannot be approved.
- **No button in the Desk yet.** Disabling and enabling are API functions (`twob_core.lifecycle.disable_account`, `request_account_enable`, then the usual approve or reject). The User form still shows the checkbox; saving a change is refused with the way to go.
- **Messages are English only,** like the other 2B security messages. uz-Latn and ru are still to be done.
- **`bench disable-user`** is refused; in an emergency use `twob_core.lifecycle.disable_account` inside an emergency window.
- Not a production-ready or pilot-ready status.
