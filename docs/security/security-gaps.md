# Remaining Security Gaps after Sprint 1.2

Status at 2026-12-11 (end of Sprint 1.2). Each gap has a status, the evidence for that status, and a target. **Closed** means implemented and covered by automated tests that pass on the dev stack (`evidence/sprint-1.2/full-test-run.txt`). It does not mean production-ready: production deployment needs separate authorization, and the production hardening items below remain. "Partially closed" names what is still open.

PO priorities for Sprint 1.2 (in order): 1 dual authorization of rule changes, 2 dual authorization of role/permission changes, 3 Administrator hardening, 4 direct DB access controls and auditability, 5 browser verification of the approval panel, 6 complete automated payroll approval tests.

## Status of the Sprint 1.1 gaps

| # | Gap | Status | Evidence / what remains |
|---|---|---|---|
| G1 | Payroll approval not enforceable (no Frappe HR) | **Closed in local dev** (D15) | hrms v16.60.3 in the dev image only. Payroll run, Post Payroll (slips + accrual JE), salary changes, slips outside payroll and payroll cancellation are approval-gated; 7 API tests incl. the full payroll-to-ledger flow (`tests/policy/test_payroll.py`). Not for production or distribution before the D2 legal opinion ([licence review](../legal/frappe-hr-licence-review.md)). Uzbek statutory payroll components (V3) not yet built. |
| G2 | Rule administration not four-eyes | **Closed** (priority 1) | Dual control: drafts are not effective until a second authorized person activates them; Administrator and the editor cannot activate; forged activation fields are discarded; active rules cannot be deleted. Same for TwoB Security Settings. 4 API tests + in-bench Administrator test. |
| G3 | System Administrator can grant roles, also to themselves | **Closed** (priority 2) | All role and User Permission changes go through TwoB Access Change (request + approval by a different administrator; not the affected user; admin roles only by System Administrators). Direct edits refused for everyone, Administrator included; Role Permission Manager cannot change 2B rights. 6 API tests. |
| G4 | Break-glass `Administrator` | **Partially closed** (priority 3) | Cannot approve (web, in-process, RQ background job), activate configuration, or decide access changes; every web session logged; `twob_admin_web_access = "deny"` refuses login and all web/API requests (tested, needs a backend restart). **Open:** console access (`bench execute`, `bench console`, patches) is outside the application and can run any code, including `frappe.set_user` impersonation. Production: no shell access for application administrators, vaulted credential, MFA at the host, code review of every patch. |
| G5 | Direct database access bypasses application controls | **Partially closed** (priority 4) | Audit log hash chain: SQL `UPDATE`/`DELETE` detected (in-bench tests), daily verification job. MariaDB `server_audit` on in dev: root/other DB users' DDL/DML/DCL logged (tested). **Open:** the application's own DB users are excluded from the DB audit (volume), so SQL typed through `bench mariadb` (which uses the site user) is not DB-audited; the audit file lives in the DB container's volume (root can erase it); see G24 for chain rewrite. Production: separate DB admin accounts, no app-user shell access, audit log shipped off-host. |
| G6 | System-posting detection relies on ERPNext/HRMS function names | Open | Fail-closed. hrms routines added (`submit_salary_slips_for_employees`, `make_accrual_jv_entry`) and covered by tests. Re-check on every upgrade (R22). |
| G7 | ERPNext code that checks standard role names | Open | Fail-closed. Inventory still to do. |
| G8 | Asset restore not approval-gated | Open | ERPNext's restore cancels the disposal Journal Entry, which is now cancel-governed, so a restore should fail closed without an approved cancellation of that JE. **Not tested.** A dedicated "Restore" purpose is not built. |
| G9 | Cancellation not approval-gated | **Closed** (D14) | Cancel purpose on 23 financial, stock, asset and payroll doctypes; mandatory reason; separation of duties; configurable levels; closed-period extra level; reversal rows with immutable ledger; full trail. 10 API tests + payroll and UI tests. |
| G10 | Item-level discount condition | Open | Pilot-specific rule. |
| G11 | UI approval panel not browser-verified | **Closed** (priority 5) | Playwright (headless Chromium) drives the real Desk as accountant / chief / chief2: send for approval, approve, request cancellation (empty reason refused), approve cancellation, history, reject, corrected copy. 2 tests, 8 screenshots in `evidence/sprint-1.2/ui/`. |
| G12 | Pending-approvals dashboard performance | Open | — |
| G13 | No notifications | Open | — |
| G14 | Multi-company users not separately tested | Open | — |
| G15 | Data Import "submit after import" not exercised | Open | — |
| G16 | ru currency symbol in print | Open | C2. |

## New gaps found in Sprint 1.2

| # | Gap | Impact | Current mitigation | Proposed action | Target |
|---|---|---|---|---|---|
| G17 | Frappe's standard **Submit / Cancel buttons stay visible** on governed documents (refused server-side with a clear message). | Low (usability) | Server-side refusal; approval panel offers the right action. | Hide or relabel the standard buttons for governed documents in the panel script. | Sprint 1.3 |
| G18 | **Site config is cached by web workers**: `twob_admin_web_access` takes effect after a backend restart. | Low | Set before start in production; tested with restart. | Document in the deployment runbook; optional check at startup. | Deployment runbook |
| G19 | **Partial payroll posting.** Frappe HR submits slips behind per-slip savepoints, skips failing or negative-net slips, and posts the rest. | Medium | **Implemented and tested in Sprint 1.3B / B1 (2026-12-12):** Frappe HR bulk submission refused on 2B; payroll posted only by the atomic 2B routine; a Journal Entry failure after all slips were submitted rolls back every slip, entry and the final approval (`test_accrual_failure_rolls_back_every_slip`). | Remaining: the full failure-injection suite (slip validation failure mid-run, negative net pay, failure during posting) is B2. | Sprint 1.3B |
| G20 | **Payroll cancellation** is tested up to the approval request (direct cancel refused for HR Manager and Administrator; reason mandatory; 2 levels). Executing an approved cancellation of a posted payroll (slips + accrual JE reversal through HRMS) is not yet tested end-to-end. | Medium | Cancel is fail-closed. | End-to-end payroll cancellation test incl. accrual JE reversal. | Sprint 1.3 |
| G21 | **Console bootstrap** (`bootstrap_admin`, `bootstrap_activate`) is single-person by design (a new site has no second administrator). | Medium | Console only (refused in web requests), always logged as `Bootstrap`. | Production runbook: bootstrap witnessed and recorded; alert on any later `Bootstrap` entry. | Before pilot |
| G22 | **Uzbek statutory payroll** (PIT, social tax, INPS) not configured; the test structure uses a placeholder 12 % deduction. | High for V3 | Approval and posting controls are component-independent. | V3 with accountant-confirmed rates; separately funded package (R20). | Phase 2 |
| G23 | `Desk User` is the only technical role allowed with 2B roles. Other Frappe technical roles (e.g. for printing, reports, Workspace Manager) are not allowed yet. | Low | Least privilege. | Review needs with the pilots; add to `technical_roles` only by code review. | With pilots |
| G24 | A **database superuser can rewrite the audit chain consistently** (recompute all hashes). Detection needs a reference point outside the database. | Medium | DB audit of non-application DB users; chain verified daily. | Export the chain head hash daily to an off-host, append-only store (or sign it); verify against it. | Before pilot |

## Not gaps (verified behaviours worth knowing)

- Direct edit of `User.roles` by a 2B System Administrator without permlevel-1 rights is silently ignored by Frappe (no change happens); with the rights, it is refused by the guard. Both outcomes are tested as "roles unchanged".
- ERPNext refuses to set a frozen-accounts date while backdated stock reposting is queued; the closed-period test processes the queue first.
