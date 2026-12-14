# 2B — Roadmap (after ADR-0001 acceptance, 2026-12-10)

Budget frame: D6 (80–100m UZS, PoCs + MVP foundation + two pilots, **not** a complete commercial ERP). Durations are indicative. Each phase ends at a Product Owner gate.

| Phase | Window | Scope | Gate |
|---|---|---|---|
| 0 Research & PoC | Dec 2026 | ✅ Done: PoCs, report, ADR-0001 accepted | ✅ D10 approved 2026-12-10 |
| **1 Foundation** | Dec 2026 – Jan 2027 (4–5 weeks) | Dev environment and 2B image, `twob_core` (brand, roles, **C3 permission harness**, approval invariant), `twob_uz` (framework registry with effective-dated rules, NAS chart, VAT 12%, **V5 UZS formatting**), tenant provisioning, CI, i18n uz/ru/en | Demo + C3 passing |
| 2 MVP | Feb – Mar 2027 (8–10 weeks) | **C1 ginning joint costing**, **C2 ОСВ/card/шахматка**, procurement, sales, stock, bank import, fixed assets, basic production, 1C opening-balance migration, dashboards; validations V1, V2, V6, V7, V8 | UAT with the pilots' accountants |
| 3 Pilots | Apr – May 2027 | Hazorasp-Textil and ASPTEX parallel run, one closed month reconciled with 1C; V4 performance | Pilot acceptance; production-deployment approval requested separately |
| 4 Advanced ERP | after pilots (separate funding) | Payroll go-live (V3 pre-validated in Phase 2), textile depth, agriculture, MES, BI, workflow builder | Funding decision |
| 5 AI and global | later | 2B AI service, AI CFO/auditor, international localizations | Funding decision |

## Phase 1 sprint plan

| Sprint | Deliverables | Done when |
|---|---|---|
| 1.1 (started 2026-12-10, **done 2026-12-11** except payroll approval (needs Frappe HR): see [phase-1/sprint-1.1.md](phase-1/sprint-1.1.md)) | Repo layout (`apps/`, `deploy/`, `tests/`); `twob-dev` image (ERPNext v16.62 + 2B apps); `twob_core`: approval-invariant guard, **2B roles and least-privilege matrix, universal approval engine, immutable approval log, account/stock/asset controls (PO policy D12)**; `twob_uz` app with UZS currency fix (V5); local CI script | Apps install on a fresh site; tests green; evidence saved |
| 1.2 (**done 2026-12-11**: see [phase-1/sprint-1.2.md](phase-1/sprint-1.2.md)) | PO D13 clarifications (requester execution, permanent rejection + corrected copy, Administrator never approves, role clarification); **D14 cancellation approval**; **D15 Frappe HR in the dev stack** with payroll approval and payroll-to-ledger tests; security gaps 1–6: dual control of rules/settings, dual-authorized access changes, Administrator hardening, hash-chained audit trail + DB audit, browser test of the approval panel, payroll tests; licence inventory of hrms | 145 tests green (12+4 in-bench, 129 API incl. 2 browser); evidence in `evidence/sprint-1.2/` |
| 1.3A (approved 2026-12-12; **A5, A6 done locally; A1 built and tested, not fully closed: three rule drafts await verification and company assignment awaits D4**; next A3 → A2 → A4) | Security & Accounting Framework. P0: Accounting Framework registry with company selection and effective-dated rule versions (D3: NAS/BHMS, NFRS, IFRS; A1 implemented 2026-12-14, [architecture/accounting-framework-registry.md](architecture/accounting-framework-registry.md)); NAS chart template + VAT 12 % in `twob_uz`; financial role × permission matrix (37 doctypes, PO reviews the table before implementation); application DB-user audit (A5: measured, rolled out to dev and tested 2026-12-12, D22); off-server audit-chain checkpoint (G24; A6 implemented and tested locally 2026-12-12, D23; production vault pending D8). P1: Administrator/console hardening, hide standard Submit/Cancel on governed documents (G17), role-name inventory (G7) | Matrix tests cover all roles × financial doctypes; DB-user and checkpoint tests green |
| 1.3B (approved 2026-12-12; **B1–B3 done**, see [phase-1/sprint-1.3b.md](phase-1/sprint-1.3b.md)) | Payroll & Operational Hardening. P0: atomic posting (B1 ✅), failure injection (B2 ✅), end-to-end approved cancellation (B3 ✅, closes G20). D18 (Administrator never performs business actions; audited emergency window) ✅. D19: background job deferred until after B4. P1: Uzbek payroll components with effective-dated rules (needs accountant), confidentiality review, browser payroll tests; atomic background job only if the PO decides (G28) | G19/G20 tests green (done); B4–B6 tests |
| 1.4 (moved to February 2027, PO 2026-12-12) | Tenant provisioning script (site + DB user + defaults), encrypted backup policy, 2B brand theme and translations (uz/ru/en), CI pipeline file (not pushed until D9), production hardening runbook (Administrator, DB users, audit shipping) | Two tenants provisioned from scratch; V6/V7 smoke tests green |

## Open decisions that affect the roadmap
D2 (legal opinion before on-prem sales and before any non-dev use of Frappe HR, D15) · D4 (IFRS applicability of the pilots) · D5 (frontend) · D7 (read-only 1C exports) · D8 (paid items) · D9 (GitHub remote).
