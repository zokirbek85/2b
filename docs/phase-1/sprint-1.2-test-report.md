# Sprint 1.2: Test Report (D13 clarifications, D14 cancellation, D15 payroll, security gaps 1–6)

Run: 2026-12-11 on the local dev stack (`twob-dev`, site `dev.localhost`, image `twob/erpnext-dev:16.62.0-hr`: Frappe 16.65.0, ERPNext 16.62.0, Frappe HR 16.60.3). Raw output: [evidence/sprint-1.2/full-test-run.txt](../../evidence/sprint-1.2/full-test-run.txt). Reproduce with `scripts/test.sh --control`.

## Result

| Suite | What it exercises | Result |
|---|---|---|
| In-bench `twob_core/tests/test_bypass.py` | Direct `submit()`, `ignore_permissions`, Administrator, real RQ jobs (from 1.1) | 4 / 4 passed |
| In-bench `twob_core/tests/test_security.py` (new) | Administrator approve in-process and **in a real RQ background job**; Administrator activate / decide access; log immutable through the ORM; **direct SQL UPDATE and DELETE on the audit log detected** | **8 / 8 passed** |
| In-bench `twob_uz` (V5) | — | 4 / 4 passed |
| API `tests/policy/test_approvals.py` | 1.1 suite adapted to D13 (+2 new tests) | **35 / 35 passed** |
| API `tests/policy/test_cancellation.py` (new, D14) | Cancellation approval | **10 / 10 passed** |
| API `tests/policy/test_security_controls.py` (new) | Dual control, access changes, Administrator hardening, audit chain, DB audit | **14 / 14 passed** |
| API `tests/policy/test_payroll.py` (new, D15) | Payroll approval and payroll-to-ledger | **7 / 7 passed** |
| Browser `tests/policy/test_ui_approval_panel.py` (new) | Playwright / headless Chromium in the real Desk | **2 / 2 passed**, 8 screenshots |
| API `tests/policy/test_stock_assets_accounts.py`, `test_matrix.py` | 1.1 suites (matrix v1.1 incl. payroll rows) | 14 / 14, 33 / 33 passed |
| API `tests/c3/test_approval_invariant.py`, `tests/v5/test_uzs_api.py` | C3, V5 | 10 / 10, 4 / 4 passed |
| **Total on the 2B dev site** | | **145 passed, 0 failed, 0 skipped** (129 API incl. 2 browser + 16 in-bench) |
| Control: C3 on `vanilla.localhost` (ERPNext only) | Same tests | 6 failed / 4 passed, as expected |

Negative tests assert both the refusal and the absence of side effects (docstatus unchanged, no GL rows, roles unchanged, request still Pending).

## Requirement → evidence

### D13 clarifications

| Requirement | Tests |
|---|---|
| Final approval auto-posts | `test_outgoing_payment_approved_by_chief_is_posted` and every approve-and-post test |
| Posting uses the original requester's permissions, re-validated at posting time; approver's rights never transferred | `test_requester_rights_are_revalidated_at_posting_time` (role removed by access change after the request → final approval fails, request stays Pending, nothing posted; after re-grant the post is by the requester: `modified_by` = requester); `test_requester_without_posting_right_cannot_request`; `test_approved_cancellation_posts_reversal_entries_with_full_audit_trail` (`modified_by` = requester) |
| Strictest matching rule applies | `test_currency_specific_rule` (USD 10,000 matches both "PI USD" (1 level) and "PI large" (2 levels) → "PI large" applies), `test_business_unit_rule` (1.1 tests, unchanged) |
| Rejected documents permanently blocked; correction is a new document referencing the rejected one | `test_rejected_document_cannot_be_posted_or_rerequested`, `test_rejected_document_is_permanently_blocked_and_corrected_as_new_document`, `test_rejected_cancellation_is_permanently_blocked`, browser `test_reject_and_corrected_copy_in_the_browser` |
| Administrator cannot approve, incl. API and background jobs | API: `test_direct_cancel_is_blocked…`, `test_approved_cancellation…` (admin approve refused), `test_full_payroll_to_ledger…`; in-bench: `test_administrator_cannot_approve_in_process`, `test_administrator_cannot_approve_from_background_job` (RQ worker, job fails with PermissionError, request stays Pending) |
| 2B users hold no standard business roles; technical roles allowed | `test_2b_users_get_no_standard_business_roles_but_technical_roles_are_allowed` (Accounts User/Manager, Stock Manager, System Manager, HR Manager refused at request time; Desk User granted; all 10 key test users checked), `test_matrix.py` role-separation tests |

### D14 cancellation approval

| Requirement | Tests |
|---|---|
| No direct cancel, for anyone (incl. Administrator) | `test_direct_cancel_is_blocked_for_everyone_including_administrator`, payroll and stock variants |
| Mandatory reason | `test_cancellation_reason_is_mandatory` (None, "", spaces), browser: empty reason refused |
| Separation of duties | `test_approved_cancellation…` (requester → SelfApprovalError; wrong role; Administrator), `test_stock_document_cancellation…` |
| Configurable levels by doctype / amount | `test_large_cancellation_needs_chief_then_cfo` (≥ 100m → 2 levels), stock rule WM + Chief, payroll HRM + CFO |
| No direct deletion | `test_posted_document_is_never_deleted` |
| Reversal entries, ledger history kept | `test_approved_cancellation…`: original GL rows still present, the same number of reversal rows added, net zero |
| Closed period needs additional authorization | `test_closed_period_cancellation_needs_additional_authorization` (frozen-accounts date → extra CFO level; reversal rows dated in the open period) |
| Full audit trail | `test_approved_cancellation…`: `Requested` → `Final Approval` → `Cancelled` (with reason and ledger row count) on the original document; request carries purpose, reason, `posted_on`; browser screenshot 05 |
| Change after request invalidates | `test_changed_posted_document_invalidates_pending_cancellation` |

### D15 Frappe HR / payroll

| Requirement | Tests |
|---|---|
| Payroll approval | `test_payroll_entry_needs_approval_and_creates_draft_slips_only` |
| Complete payroll-to-ledger workflow | `test_full_payroll_to_ledger_after_post_payroll_approval`: slips approved → HRM2 → CFO → slips submitted, accrual JE posted as **System Posting**, GL debit = gross pay on Salary account, tax withheld credited, balanced; request used once |
| Approval-bypass prevention | same test (`submit_salary_slips` without approval leaves slips in draft, no JE), `test_salary_slip_cannot_be_posted_directly`, `test_administrator_cannot_post_payroll` |
| Salary changes | every payroll test hires through an approved Salary Structure Assignment (HRM + CFO; direct submit refused; self-approval refused) |
| Recalculations | `test_recalculation_after_approval_request_invalidates_it` (slip changed → request invalidated, nothing posted; fresh request posts the recalculated slips) |
| Payroll permissions | `test_payroll_permissions_are_separated` (accountant/warehouse/sales/procurement cannot read slips; CFO and Chief Accountant read-only; HR has no ledger access; HR Staff cannot submit or create structures) |
| Payroll cancellation needs approval | `test_payroll_cancellation_needs_approval` (direct cancel of slip, payroll entry and accrual JE refused; reason mandatory; 2 levels) — end-to-end execution of an approved payroll cancellation not yet tested (gap G20) |

### Security gaps 1–6

| Priority | Tests |
|---|---|
| 1 Dual authorization of rule changes | `test_rule_change_takes_effect_only_after_a_second_person_activates_it` (draft not effective; editor, Administrator and non-activator refused; later disable stays pending until activated), `test_engine_owned_activation_fields_cannot_be_forged`, `test_active_rule_cannot_be_deleted`, `test_security_settings_change_needs_second_person`, in-bench `test_administrator_cannot_activate_configuration` |
| 2 Dual authorization of role and permission changes | `test_direct_role_and_user_permission_changes_are_refused_for_everyone`, `test_access_change_is_requested_and_approved_by_two_different_administrators`, `test_requester_target_and_self_cannot_decide`, `test_company_administrator_cannot_grant_administrator_roles`, `test_rights_of_2b_roles_cannot_be_changed_at_runtime` (Custom DocPerm insert, Role Permission Manager `update`/`add`), in-bench `test_administrator_cannot_decide_access_changes` |
| 3 Administrator hardening | `test_administrator_web_sessions_are_logged_and_can_be_disabled` (session logged; with `deny` + restart: login 401, existing session 401, named users unaffected; refusal logged; restored), plus the Administrator approval tests above |
| 4 Direct DB access controls and auditability | `test_audit_trail_hash_chain_verifies`, `test_audit_log_is_immutable_through_the_api`, `test_direct_database_access_is_written_to_the_db_audit_log` (root SELECT/CREATE/DROP appear in `server_audit.log`), in-bench `test_direct_sql_update_is_detected`, `test_direct_sql_delete_is_detected`, `test_log_cannot_be_edited_or_deleted_through_the_application`; [audit evidence](../../evidence/sprint-1.2/audit-and-db-evidence.txt) |
| 5 Browser verification of the approval panel | `test_request_and_approve_in_the_browser`, `test_reject_and_corrected_copy_in_the_browser`; screenshots in [evidence/sprint-1.2/ui/](../../evidence/sprint-1.2/ui/) |
| 6 Complete automated payroll approval tests | `tests/policy/test_payroll.py` (7 tests, above) |

## Findings during testing (fixed)

1. The asset-scrap override passed arguments the new audit-log helper no longer accepts → disposal approval failed with HTTP 500. Fixed in `overrides/assets.py`.
2. HRMS rolls back the whole transaction when salary-slip creation fails, which also removed the approval; the approver then saw a misleading "approval Pending" error. The engine now reports the payroll error recorded on the Payroll Entry. Nothing was posted in either case.
3. The Payroll Entry fingerprint included the computed slips and slip total for every purpose, so creating the slips on submit invalidated the Submit approval. The slips and the amount are now part of the fingerprint only for the Post Payroll approval.
4. Administrator was told "not Pending" instead of "not allowed" when deciding an already-decided access change; the Administrator check now runs first.
5. On a fresh 2B site the C3 fixture could no longer assign standard roles directly; it now uses a dual-authorized access change on 2B sites and direct assignment on the vanilla control (verified with a new probe user).

## Not covered / limits

See [security gaps](../security/security-gaps.md): G4/G5/G24 production hardening (console access, application DB user not DB-audited, consistent chain rewrite), G19 partial payroll posting, G20 end-to-end payroll cancellation, G22 Uzbek payroll components (V3), G17 standard Submit/Cancel buttons still visible.
