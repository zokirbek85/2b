# ADR-0001: ERP foundation for 2B

- **Status:** **Accepted** by the Product Owner on 2026-12-10 (decision D10).
- **Date:** proposed 2026-12-09; PoC evidence 2026-12-10; accepted 2026-12-10.
- **Evidence:** [PoC comparison report](../phase-0/05-poc-comparison-report.md). Weighted score ERPNext 3.70 vs Odoo CE 3.10.

## Context
2B needs an ERP foundation that covers:
- NAS/BHMS accounting now, NFRS as each standard takes effect, and IFRS in parallel;
- manufacturing (textile, agriculture), inventory and HR/payroll;
- multi-tenant SaaS and on-premise from one codebase.

The budget for Phases 0–3 is 80–100m UZS. Building from scratch is excluded on budget grounds.

Two candidates were tested on 12 identical scenarios: ERPNext v16 (Frappe, GPLv3) and Odoo Community. Odoo was tested on 19.0, because OCA 20.0 lacks the essential accounting modules.

## Decision
1. **ERPNext v16 + Frappe** is the ERP foundation. Frappe HR is used for People, after validation V3.
2. 2B-specific functionality lives in **separate 2B Frappe apps**: `twob_core`, `twob_uz`, `twob_factory`, `twob_agri`, `twob_mgmt`, `twob_migrate` and `twob_connect`. The ERPNext/Frappe core is not modified. Any unavoidable core change gets its own ADR.
3. **2B AI** is an independent service (FastAPI), reached over an API.
4. **One codebase** serves SaaS and on-premise, subject to licensing compliance (D2).

## Mandatory implementation conditions (PO, 2026-12-10)
| ID | Condition | Acceptance |
|---|---|---|
| C1 | **Ginning cost allocation component.** Splits ginning processing cost (not only raw material) across fiber, cottonseed, linter and other by-products. | Reproduces the PoC oracle (fiber 64,421,052.64; seed 18,315,789.47; linter 1,263,157.89; total 84,000,000) **at least as accurately as the Odoo PoC (±7k UZS)**. Target: ±1 UZS rounding, with the residual posted to the main product. Automated regression test. |
| C2 | **2B financial reporting engine.** Proprietary ОСВ (trial balance), Карточка счета (account card) and Шахматная ведомость (checkerboard). | Applies NAS/BHMS, NFRS or IFRS through the company's accounting framework and book. Turnover excludes reversal-pair noise. Totals reconcile with the GL to the tiyin. Tested against the PoC oracle. |
| C3 | **Automated permission tests** for every role, document type and critical API operation. | Nobody can post an invoice or financial document while its approval is pending, unless the configured workflow explicitly authorizes it. Runs in CI and fails the build on any regression. |

## Validations required before "production-ready"
V1 toll manufacturing · V2 electricity-meter cost allocation · V3 payroll · V4 performance and load · V5 UZS currency formatting · V6 multi-tenant DB isolation · V7 backup and restore · V8 IFRS/NFRS accounting workflows.

Each validation needs a documented test, its evidence, and a pass result. The test plan is in [../architecture/validation-plan.md](../architecture/validation-plan.md).

## Consequences
- \+ Full accounting, assets, manufacturing, subcontracting, payroll (Frappe HR) and workflow come with no licence fees.
- \+ Tenant isolation through a separate database and database user per site (verified in PoC S12).
- \+ Native finance books for parallel IFRS (verified in the PoC probe).
- − GPLv3. SaaS and on-premise obligations are **not** assumed identical. Before any commercial on-prem distribution, the D2 legal review is required. 2B is not represented as closed-source.
- − No Uzbek localization. `twob_uz` must be built. Odoo's LGPL `l10n_uz` chart may serve as reference data, subject to the license review.
- − Joint costing (C1) and the reporting engine (C2) are 2B builds.
- − Role permissions must match every workflow (PoC S11 run-1 finding). C3 enforces this.
- − Smaller local talent pool than Odoo.

## Not decided here
Frontend strategy (D5), hosting (D8), and the IFRS obligation of each pilot (D4, open).

## Amendments
**2026-12-11, Sprint 1.2 (D13, D14, D15).** No change to the platform decision. Recorded here because they shape how the foundation is used:
- **Frappe HR (hrms) is part of the evaluated stack for local development only (D15).** It is pinned in the dev image (`twob/erpnext-dev:16.62.0-hr`, hrms v16.60.3) and installed on the dev site only. It is not part of any production image and is not distributed until the D2 legal review clears it ([licence inventory](../legal/frappe-hr-licence-review.md)). V3 (payroll) can now be validated on the dev stack; the approval and payroll-to-ledger controls are implemented and tested, Uzbek statutory components are not.
- **Approval execution model (D13):** approved actions run as the original requester with re-validated rights; the approver's rights are never used. Administrator cannot approve anywhere. 2B users hold only 2B roles plus listed technical roles.
- **Administrator never performs business actions (D18, 2026-12-12):** technical administration does not grant business authority. Administrator cannot submit, post, cancel or change after submission any business document, on any path, and has no chart-of-accounts authority. Emergency technical work uses a console-only, separately audited emergency window that bypasses no business control.
- **Cancellation is approval-gated (D14)** and uses ERPNext's immutable-ledger mode (reversal rows on the cancellation date), consistent with "posted entries are never edited or deleted".
- **Configuration and access changes are four-eyes** (dual control, access-change requests), and the approval audit trail is hash-chained. All implemented in `twob_core` without changes to Frappe, ERPNext or hrms.

