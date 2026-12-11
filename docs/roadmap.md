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
| 1.2 | Accounting Framework registry and rule versions (D3); NAS chart template + VAT 12% in `twob_uz`; role templates; permission matrix complete for financial doctypes | Matrix tests cover all roles × financial doctypes |
| 1.3 | Tenant provisioning script (site + DB user + defaults), encrypted backup policy, 2B brand theme and translations (uz/ru/en), CI pipeline file (not pushed until D9) | Two tenants provisioned from scratch; V6/V7 smoke tests green |

## Open decisions that affect the roadmap
D2 (legal opinion before on-prem sales) · D4 (IFRS applicability of the pilots) · D5 (frontend) · D7 (read-only 1C exports) · D8 (paid items) · D9 (GitHub remote).
