# Sprint 1.1 — Approval & Permission Policy: Test Report (deliverable 4)

Run: 2026-12-11 on the local dev stack (`twob-dev`, site `dev.localhost`, image `twob/erpnext-dev:16.62.0` on ERPNext v16.62.0). Raw output: [evidence/sprint-1.1/policy-test-run.txt](../../evidence/sprint-1.1/policy-test-run.txt). Reproduce with `scripts/test.sh --control`.

## Result

| Suite | Entry points exercised | Result |
|---|---|---|
| In-bench `twob_core` (`twob_core/tests/test_bypass.py`) | Direct `Document.submit()` in Python as a user with Submit right; `ignore_permissions`; Administrator; **real RQ background jobs in the queue-short worker** (as user and as Administrator, like the scheduler), with a positive control | **4 / 4 passed** |
| In-bench `twob_uz` (V5) | — | 4 / 4 passed |
| API `tests/policy/test_approvals.py` | REST `/api/resource` (POST, PUT docstatus), `frappe.client.submit / save / insert_many / cancel / delete`, `savedocs` (Desk Submit button), bulk submit, engine API, report API; as 14 roles, Administrator and an API user | **33 / 33 passed** |
| API `tests/policy/test_stock_assets_accounts.py` | Same, for stock, assets and chart of accounts | **14 / 14 passed** |
| API `tests/policy/test_matrix.py` | Matrix in force vs. policy file; role separation; per-role create/read/write/submit/delete | **33 / 33 passed** |
| API `tests/c3/test_approval_invariant.py` (C3, Frappe Workflow guard) | Workflow transitions, forged state, REST docstatus | 10 / 10 passed |
| API `tests/v5/test_uzs_api.py` | — | 4 / 4 passed |
| **Total on the 2B dev site** | | **102 passed, 0 failed, 0 skipped** (94 API + 8 in-bench) |
| Control: C3 suite on `vanilla.localhost` (ERPNext without 2B) | Same tests | 6 failed / 4 passed, as expected: the bypasses 2B closes are open in plain ERPNext |

## Policy requirement → evidence

Negative tests also assert that no GL rows were written.

| Policy | Requirement | Tests (all passing) |
|---|---|---|
| §1 | Accountants create and edit accounts in their company | `test_accountant_creates_and_edits_leaf_accounts` |
| §1 | Used accounts cannot be deleted; deactivate only after dependency checks | `test_used_account_cannot_be_deleted_or_deactivated_with_balance` (Chief and Administrator refused; balance check), `test_company_default_account_cannot_be_deactivated` |
| §1 | Critical accounts and structure need Chief Accountant or Administrator | `test_structure_changes_need_chief_accountant` (group, parent, type, critical flag; critical account then locked for the accountant) |
| §1 | Every change audit-logged | Version rows asserted in `test_accountant_creates_and_edits_leaf_accounts` and `test_rule_configuration_is_admin_only` |
| §2 | Outgoing payments always approved | `test_outgoing_payment_cannot_be_posted_without_approval_by_anyone`, `…_approved_by_chief_is_posted`, `test_incoming_payment_needs_no_approval` (scope), `test_large_payment_needs_two_levels_chief_then_cfo` |
| §2 | Manual JEs: Chief Accountant or higher | `test_manual_journal_entry_requires_chief_accountant`, `test_journal_entry_disguised_as_depreciation_is_still_manual` |
| §2 | Purchase invoices by configurable threshold, per currency, multi-level | `test_purchase_invoice_below_threshold_posts_directly`, `…_threshold_and_multilevel_separation_of_duties`, `test_currency_specific_rule` (incl. USD invoice above the UZS threshold), `test_rules_without_a_currency_are_not_silently_restricted` |
| §2 | Sales invoices: threshold and exceptional conditions | `test_sales_invoice_exceptional_discount` |
| §2 | Fixed asset acquisition and disposal | `test_asset_acquisition_requires_director_approval`, `test_asset_disposal_requires_approval_at_every_entry_point` |
| §2 | Stock write-offs and inventory adjustments | `test_stock_write_off_requires_another_managers_approval`, `test_inventory_difference_requires_warehouse_manager_then_chief` |
| §2 | Payroll before final posting | **Not testable: Frappe HR not installed.** Gap G1 |
| §2 | Per company, document type, currency, business unit; multi-level | `test_policies_differ_per_legal_entity_and_approvers_are_company_scoped`, `test_business_unit_rule`, `test_currency_specific_rule`, two-level tests above |
| §3 | Stock staff post normal DN/PR/SE; restricted by warehouse, company, operation | `test_warehouse_staff_posts_normal_receipt_and_perpetual_gl_is_created`, `…_transfer_within_assigned_warehouses`, `…_blocked_outside_assigned_warehouses` (incl. user with no warehouse), `…_blocked_from_write_off_operation` |
| §3 | No manual GL rights; cannot modify posted entries; perpetual inventory controlled | `test_warehouse_staff_has_no_gl_rights_and_cannot_cancel`, GL created by the system in the receipt test, staff cannot read GL |
| §4 | Accountants maintain assets; managers initiate and approve but cannot touch ledger | `test_manager_can_initiate_but_not_touch_ledger`, asset tests above |
| §5.1 | No self-approval | `test_no_self_approval`, `test_owner_cannot_approve_even_if_someone_else_requested`, `test_stock_write_off_requires_another_managers_approval`, SoD across levels in `…_multilevel_separation_of_duties` |
| §5.2 | Rejected cannot be posted | `test_rejected_document_cannot_be_posted_or_rerequested_unchanged`, `test_rejected_then_reduced_below_threshold_stays_blocked` |
| §5.3 | Pending cannot be posted | `test_pending_document_cannot_be_posted`, the two-level tests |
| §5.4 | Direct submission cannot bypass | `test_direct_submission_paths_cannot_bypass` × 7 paths (with positive control for bulk), in-bench direct Python submit and `ignore_permissions` |
| §5.5 | API, integration and background jobs follow the same rules | `test_integration_user_follows_the_same_rules`, in-bench RQ worker tests (job fails with `ApprovalRequiredError`; positive control posts) |
| §5.6 | Material change invalidates and restarts | `test_material_change_after_approval_invalidates_and_restarts` (non-material change keeps approval), `test_change_while_pending_restarts_approval_chain` |
| §5.7 | Posted records not edited or deleted | `test_posted_financial_records_cannot_be_deleted_or_edited` (Administrator, Chief, CFO; GL rows) |
| §5.8 | Immutable audit trail | Log sequences asserted in flow tests; `test_engine_records_cannot_be_forged_or_altered` (insert, update and delete of requests and logs refused, Administrator included); `test_forged_approval_state_is_ignored` |
| §5.9–10 | Least privilege; nothing from ERPNext defaults | `test_matrix_in_force_equals_policy`, `test_users_with_2b_roles_cannot_hold_standard_roles`, `test_every_test_user_holds_only_2b_roles`, `test_create_rights_match_matrix` × 22, `test_non_finance_roles_cannot_read_ledger` × 5, `test_auditor_is_read_only` |
| §6 | Matrix Roles × Document Types × Actions | [permission-matrix.md](../security/permission-matrix.md), enforced and compared by `test_matrix_in_force_equals_policy` |
| §7 | Limits configurable without code; per legal entity; business units; status and history; dashboard | Rule tests above use only configuration; `test_rule_configuration_is_admin_only`; `get_status` assertions; `test_pending_dashboard_shows_only_decidable_requests` |

## Defects found and fixed during testing

1. **Rule currency silently restricted.** Frappe pre-fills empty Link fields with the global default currency, so "any currency" rules were stored as UZS-only and a USD 10,000 invoice (127m UZS) would have escaped the two-level "PI large" rule. Fixed with an explicit *Currency Scope* field, a migration patch, the strictest-rule-wins ordering, and two regression tests.
2. **Rule conditions could see document methods.** Conditions now get an attribute-only snapshot; names are visible inside generator expressions.
3. **Approver lacked rights for side-effect documents** (asset submit creates an Asset Movement). Posting on final approval now runs as the requester (section 3 of the architecture document), so approvals grant no extra powers.
4. **Matrix too tight for stock staff** (Supplier and Customer read needed to post receipts and deliveries). Policy updated; matrix test re-run.
5. ERPNext v16 renamed the asset amount field (`net_purchase_amount`); the default amount mapping was corrected.

## Not covered

See [security gaps](../security/security-gaps.md): payroll (G1), rule and role administration four-eyes (G2, G3), break-glass and DB-level access (G4, G5), cancellation approval (G9, PO decision), and the UI panel not yet verified in a browser (G11).
