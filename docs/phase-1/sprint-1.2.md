# Sprint 1.2: D13 confirmation, cancellation approval, Frappe HR (local), security gaps 1–6

Authorized by the PO on 2026-12-11 ("D13 confirmation and Sprint 1.2 authorization"). All work is local: no remote push, no production deployment, no production database or container touched. Test evidence: [sprint-1.2-test-report.md](sprint-1.2-test-report.md) (145 tests passing), [evidence/sprint-1.2/](../../evidence/sprint-1.2/).

## Delivered (implemented and tested)

| Item | Implementation | Status |
|---|---|---|
| D13: auto-post as the requester with re-validated rights | `engine._execute`, `assert_requester_can_execute`; `request_approval` refuses requesters without the right | ✅ tested |
| D13: rejected = permanently blocked; corrected copy references it | `on_validate`, `request_approval`, `create_corrected_copy`, field `twob_supersedes` | ✅ tested (API + browser) |
| D13: Administrator never approves (API, in-process, background jobs) | `assert_can_act`, `dual_control.activate`, `access._assert_access_admin` | ✅ tested (incl. RQ worker) |
| D13: role clarification (2B roles + technical roles only) | `policy.json → technical_roles`, `access.guard_user_roles`, request-time check | ✅ tested; documented in the [permission matrix](../security/permission-matrix.md) |
| D14: cancellation approval | Cancel purpose, `check_cancel` on `before_cancel`/`on_cancel`, 23 governed doctypes, reason, closed-period level, immutable ledger, 18 reference Cancel rules | ✅ tested |
| D15: Frappe HR in the dev stack | Dockerfile (hrms v16.60.3), image `twob/erpnext-dev:16.62.0-hr`, `dev.localhost` only | ✅ installed; [licence inventory](../legal/frappe-hr-licence-review.md) (not a legal opinion) |
| D15: payroll approval and payroll-to-ledger | Rules for Payroll Entry (Submit, Post Payroll), Salary Slip, Salary Structure Assignment, Additional Salary; slip/accrual system postings only under an approved Post Payroll request with slip fingerprint; policy matrix rows for 7 payroll doctypes | ✅ tested (7 tests, full GL posting) |
| Gap 1: dual authorization of rule changes | `dual_control.py`; engine and guards read only the active configuration | ✅ tested |
| Gap 2: dual authorization of role/permission changes | `access.py`, doctype TwoB Access Change, guards on User / User Permission / Custom DocPerm / Role | ✅ tested |
| Gap 3: Administrator hardening | Session logging, `twob_admin_web_access = deny` (auth hook), no approve/activate/decide | ✅ tested; console access remains (G4) |
| Gap 4: direct DB access controls and auditability | Hash-chained audit log + daily verification; MariaDB `server_audit` in the dev compose file | ✅ tested; production items open (G5, G24) |
| Gap 5: browser verification of the approval panel | Panel updated (cancellation with reason, payroll posting, corrected copy); Playwright tests | ✅ 2 browser tests, 8 screenshots |
| Gap 6: complete automated payroll approval tests | `tests/policy/test_payroll.py` | ✅ 7 tests; G19/G20 follow-ups |
| Documentation | ADR-0001 amendments, decision register (D13 approved, D14, D15), risk register (R21–R29), security gaps, roadmap, approval-engine, validation plan (C3, V3), dev README | ✅ |

## Not done / open

- Uzbek statutory payroll components and the V3 comparison month (G22, R20).
- Legal clearance of Frappe HR (D2, R27): it stays local-only.
- Production hardening: console access, DB users, off-host audit anchoring (G4, G5, G24); partial payroll posting check (G19); end-to-end payroll cancellation test (G20); hide the standard Submit/Cancel buttons on governed documents (G17).

## Operational notes for the dev stack

- New image tag and compose variable `TWOB_DEV_IMAGE`; DB audit plugin settings; `DB_AUDIT_EXCLUDE_USERS` in `.env` (see [deploy/dev/README.md](../../deploy/dev/README.md)).
- New patches: `audit_chain` (chains the existing log entries), `rule_dual_control` (activates existing rules once, logged as Bootstrap).
- Test users are now created without roles and granted roles through dual-authorized access changes (two console-bootstrapped administrators).
