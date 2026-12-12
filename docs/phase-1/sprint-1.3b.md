# Sprint 1.3B: Payroll & Operational Hardening (progress report)

Authorized by the PO on 2026-12-12: the Sprint 1.3A/1.3B plan, B1 (atomic posting), and then B2/B3.
All work is local, on branch `phase-1/sprint-1.3`: nothing was pushed or deployed, and `main` and
`origin/main` were not touched. Frappe HR remains local-only under D2. Payroll production go-live
stays in Phase 4.

## Status

| Item | Status | Commit | Evidence |
|---|---|---|---|
| B1: atomic payroll posting; Frappe HR bulk submission refused on 2B | Implemented and tested | `a073f11` | `evidence/sprint-1.3/b1-test-run.txt` |
| B2: failure injection for posting (negative net pay; slip failure mid-run; accrual failure after GL rows; failure before the approval is used; manual-posting path) | Implemented and tested (twice in a row) | `54149b9` | `evidence/sprint-1.3/b2-test-run.txt` |
| B3: end-to-end approved payroll cancellation (atomic; slips kept; immutable-ledger reversal; failure injection at 3 points; manual-cancel path) | Implemented and tested (twice in a row) | `482ff96` | `evidence/sprint-1.3/b3-test-run.txt` |
| PO posting rules of 2026-12-12: company and role checked; Administrator never executes an approval; requester, approvers and executor logged separately; a change requires re-approval; duplicate posting blocked | Implemented and tested | `482ff96` | tests listed below |
| Large-payroll measurement | Measured (50 to 1000 slips) | `482ff96` | `evidence/sprint-1.3/payroll-scale.jsonl`, [proposal](../architecture/payroll-background-posting.md) |
| D18: Administrator never performs business actions; emergency access window | Implemented and tested (twice in a row) | see `git log` (D18 commit) | `evidence/sprint-1.3/d18-test-run.txt` |
| Atomic background-job posting | **Deferred** (D19, 2026-12-12): re-evaluate after B4 at 1000 / 2000 / 5000 slips | – | [payroll-background-posting.md](../architecture/payroll-background-posting.md) |
| B4: Uzbek payroll components (verified legislation, effective-dated) | Not implemented | – | Needs accountant-confirmed rates (G22) |
| B5: payroll confidentiality and role restrictions (full review) | Partially implemented (Sprint 1.2 permission tests) | – | `test_payroll_permissions_are_separated` |
| B6: browser tests of the payroll approval workflow | Not implemented | – | – |
| Production use of Frappe HR | **Blocked by legal review** (D2) | – | – |

## PO rules (2026-12-12) and where they are tested

| Rule | Test |
|---|---|
| Any user with the posting rights may post an approved payroll, not only the requester | `test_manual_posting_failure_keeps_the_approval_and_retry_posts_once`, `test_manual_cancellation_uses_the_standard_cancel_under_the_approval` |
| Posting right checked by company and role | `test_posting_and_cancelling_are_limited_to_the_company` (HR Manager of another company is refused everywhere); HR staff, CFO, accountant refused |
| Administrator cannot post without 2B rights | `test_administrator_cannot_post_payroll`; engine-wide refusal (G25), `test_material_change_after_approval_invalidates_and_restarts` |
| Requester, approvers and executor logged separately | `test_atomic_posting_posts_every_slip_and_the_accrual_together`, `test_approved_cancellation_reverses_the_whole_payroll_and_keeps_the_originals` |
| A change to the approved data requires re-approval | `test_recalculation_after_approval_request_invalidates_it`; end-of-posting fingerprint check (B2) |
| Duplicate posting blocked | `test_atomic_posting_posts_every_slip_and_the_accrual_together`, manual-posting test (second call refused) |

## Gaps found and closed in B3

The full table is in [security-gaps.md](../security/security-gaps.md).

- **G25.** Administrator could execute an approved action when the rule does not auto-post. Now refused engine-wide.
- **G26.** A payroll slip, or the payroll accrual entry, could be cancelled on its own, which desynchronised the ledger. Now refused.
- **G27.** Frappe HR deleted cancelled slips and queued cancellations of more than 50 slips as a non-atomic background job. A posted payroll could therefore not be cancelled on 2B at all. Fixed through the `TwoBPayrollEntry` override.

## Open risks

- **G28.** Posting and cancellation run in one web request. At about 13 ms per slip to post and 9 ms to cancel, measured with a 2-component structure, the 120 s timeout would be reached around 8,000 slips. Real structures will be slower. A proposal exists; the PO decides.
- `allow_tests` must stay off in production, because fault injection depends on it. This goes into the A7 hardening check.
- V3 cannot pass until the Uzbek components are built and confirmed by an accountant (G22).
- Frappe HR licensing (D2, R27) is unchanged.
