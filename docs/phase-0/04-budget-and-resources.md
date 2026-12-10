# 2B — Budget, Resource Plan, Exclusions (D6: approved with limitations)

**Exchange rate:** official Central Bank of Uzbekistan rate **12,101.96 UZS/USD, dated 08.12.2026**, retrieved 2026-12-09 from `https://cbu.uz/uz/arkhiv-kursov-valyut/json/USD/`. It will be refreshed at each budget revision. The earlier report's ≈11,800 (Aug 2026) is superseded.

| Budget | UZS | USD at 12,101.96 |
|---|---|---|
| Lower bound | 80,000,000 | 6,610.50 |
| Plan | 90,000,000 | 7,436.81 |
| Upper bound | 100,000,000 | 8,263.12 |

## 1. Approved scope (and only this)
ERPNext and Odoo PoCs → MVP foundation → core business functions (accounting, finance, procurement, sales, inventory, bank/cash, basic production) → Hazorasp-Textil pilot → ASPTEX pilot → initial migration and testing.

## 2. Breakdown (plan: 90m UZS)

| # | Line | Basis (assumption, to be confirmed by quotes) | m UZS | USD |
|---|---|---|---|---|
| 1 | Accounting/tax expert (NAS/NFRS, VAT, payroll rules) | 0.5 FTE × 5 months | 14 | 1,157 |
| 2 | Senior ERP developer (platform chosen after the PoC), contract | 3 months | 40 | 3,305 |
| 3 | Implementation / QA specialist (data exports, migration trials, UAT, training) | 2.5 months | 12 | 992 |
| 4 | Pilot travel (Hazorasp, Khorezm region ×2; Tashkent) | — | 4 | 331 |
| 5 | Infrastructure: 2 pilot servers + encrypted off-site backups, 6 months | Hosted in Uzbekistan (personal-data localization) | 4 | 331 |
| 6 | Legal: GPL/LGPL opinion + "2B" trademark search (UZ IP agency, WIPO) | — | 5 | 413 |
| 7 | Brand: designer refinement of the SVG logo | — | 2 | 165 |
| 8 | Contingency | 10% | 9 | 744 |
| | **Total** | | **90** | **7,437** |

**Claude Code** does most of the coding, testing, documentation and scripting at no labour cost in this budget. Its subscription cost is outside this budget unless you decide otherwise.

**At 80m:** line 2 drops to 2.5 months (−7m) and contingency to 6m (−3m). Lines 1, 3 and 5 are protected, because pilot acceptance depends on them.
**At 100m:** +10m goes to line 2 (3.75 months total), which buys an earlier start on payroll localization for Hazorasp-Textil.

## 3. Resource plan (indicative, after the platform decision)

| Period | Phase | Claude Code | Accountant | Developer | Impl./QA |
|---|---|---|---|---|---|
| Dec 2026 | 0: PoCs | PoCs, evidence, report | Reviews scenarios and ОСВ layout (2 days) | — | — |
| Jan 2027 | 1: Foundation | Repo, CI, Docker, tenancy, roles, i18n, audit, framework/rule versioning | Chart of accounts, posting-rule catalogue | Code review, setup | — |
| Feb–Mar 2027 | 2: MVP | Localization app, reports (ОСВ, карточка, шахматка), procurement/sales/stock/bank, ginning costing, migration tooling | Rule validation, test cases | Full-time | Collects 1C exports (read-only), trial migrations |
| Apr–May 2027 | 3: Pilots | Fixes, reconciliation tooling, docs | Parallel-run sign-off | Full-time (to end of contract) | On-site, training, UAT |

**Pilot acceptance:** one closed month run in parallel with 1C, with ОСВ, VAT ledger and inventory reconciled. Any live switch-over needs separate PO approval.

## 4. Exclusions (not funded by this budget)
HR & payroll localization · advanced manufacturing, MES, IoT · textile spinning planning beyond basic production · agriculture module beyond cost tracking · 2B AI services (OCR, assistants, AI CFO/auditor) and any AI API usage · native iOS/Android apps · official certified integrations (soliq.uz, Didox, banks, E-IMZO, OneID) beyond file-based import/export · full 1C coverage matrix beyond the functions the pilots use · SaaS billing, metering and self-service onboarding · penetration test and security certification · international localizations · BI/report builder beyond standard and configured reports · marketing and sales.

## 5. Additional funding requirements (rough order of magnitude, ±50%, to justify with pilot results)

| Package | Indicative m UZS | Trigger |
|---|---|---|
| HR & payroll (UZ taxes, INPS, reports) | 60–90 | Hazorasp-Textil payroll go-live |
| Official integrations (Didox/e-invoice, soliq reporting, 2 banks, E-IMZO) | 50–80 | Pilots require it for go-live |
| Textile & agriculture depth (spinning counts, field seasons, yield analytics) | 80–120 | Pilot 1 accepted |
| 2B AI v1 (document extraction, assistant, policy/masking gateway) + usage | 70–100 + usage | After core is stable |
| SaaS productization (provisioning, billing, monitoring, pentest) | 60–90 | First paying customers beyond the pilots |
| Native mobile apps | 80–120 | Phase 4–5 |
| NFRS rule-set updates (each new standard registered) | 3–8 per standard | Regulatory calendar |

These figures are planning estimates, not quotes. Each package will be proposed with scope, acceptance criteria and a quote before any spend.
