# 2B — Risk Register

Updated 2026-12-11 after the approval & permission policy (D12). Earlier update: 2026-12-10, ADR-0001 acceptance (D10).

L = likelihood, I = impact (H/M/L). Owner: PO = Product Owner, CTO = Claude Code.

| ID | Risk | L | I | Mitigation | Owner | Status |
|---|---|---|---|---|---|---|
| R1 | 80–100m UZS (~US$7–8.5k) is far below the cost of the full brief | H | H | Phase gates. Reuse ERPNext. Fund only pilot-critical scope. A "not funded" list is agreed (report §8). | PO | Open |
| R2 | Statutory change: NFRS 1/2 replace NAS 1 from 2027-01-01, with ~30 NFRS through 2027. Requirements move during the build. | H | H | Per-company accounting-framework abstraction. Accountant on the team. Monthly regulatory watch (lex.uz, gov.uz/imv). | CTO | Open |
| R3 | GPLv3 obligations limit closed-source on-premise sales | M | H | Qualified legal opinion before any on-prem distribution; license inventory of every dependency and 2B app; documented source-compliance strategy; never market 2B as closed-source until cleared (D2). Odoo is no longer a fallback for this (its CE stack needs AGPL-3 modules). | PO | Open |
| R4 | 1C data quality and subconto depth make migration slow or inaccurate | H | M | Trial migrations, validation reports, cut-off at a closed month, parallel run, ОСВ reconciliation as the acceptance test | CTO | Open |
| R5 | No accessible official APIs for soliq.uz / Didox / E-IMZO / OneID for a new vendor | M | H | Apply as a registered software provider. File-based JSON/XML fallback. No scraping. | CTO | Open |
| R6 | Pilot users resist leaving 1C (familiar UI and reports) | H | M | Russian-language ОСВ/карточка/шахматка identical in layout to 1C. Training. Parallel run. Key-user champions. | PO | Open |
| R7 | Scarce Frappe developers in Uzbekistan (bus factor) | M | M | Documentation and tests by Claude Code. One contract developer, possibly remote. Clean app boundaries. | PO | Open |
| R8 | Joint-product costing for ginning (fiber/seed/linter) not supported natively | **H** | M | **Confirmed in PoC S7:** ERPNext shares only raw-material cost by co-product %, and processing cost goes to the main product (±932k UZS on 84m). Build the twob_factory joint-cost step; oracle test from the PoC becomes a regression test. | CTO | Open |
| R9 | Uzbek (Latin) translations of the base platform are incomplete | H | L | Translation workstream in Phase 1. Contribute upstream. Glossary agreed with the accountant. | CTO | Open |
| R10 | Brand: "2B" trademark or domain conflicts | M | M | Trademark search (UZ IP agency, WIPO) before public launch. No claims of registration until verified. | PO | Open |
| R11 | Data protection: Uzbek personal-data localization law (data on UZ citizens stored in UZ) affects SaaS hosting and external AI | M | H | Host pilot and SaaS data in Uzbekistan. AI external calls are off by default and masked when enabled. Legal check. | PO/CTO | Open |
| R12 | Upstream framework changes (yearly majors) break 2B apps | M | M | Hooks and custom fields only. CI runs an upgrade test. Pin versions per release. | CTO | Open |
| R13 | Low disk space on the dev machine (34 GB free) | M | L | Run the PoCs one at a time and prune images. Move to a dev VPS later (needs approval). | CTO | Open |
| R14 | Scope creep from the broad vision (MES, AI CFO, global) before the pilots prove value | H | M | Only approved phase scope is built. The vision lives in architecture docs, not code. | PO | Open |
| R15 | Pilot production data mishandled during migration trials | L | H | Read-only exports only. Anonymize in development. Written authorization (decision D7). | CTO | Open |
| R16 | Workflow approval bypassed when role permissions still allow submit (PoC S11 run 1, ERPNext) | L | H | **Mitigated 2026-12-11:** workflow guard (C3) + 2B approval engine enforced in document hooks; 7 submit paths, background worker and Administrator tested blocked (`evidence/sprint-1.1/policy-test-run.txt`). Residual: DB-level access (R23). | CTO | Mitigated |
| R17 | Costing master data errors pass silently (PoC run 1, Odoo: BOM unit "Units" vs kg absorbed 4m as 4,000) | M | M | Validation rules on BOM units and costing inputs; migration checklist; oracle-style reconciliation tests. | CTO | Open |
| R18 | UZS currency symbol and Uzbek terminology wrong in base data (both platforms show "лв"; literal translations) | H | L | twob_uz fixes currency data; glossary agreed with the pilots' accountants. | CTO | Open |
| R19 | Mandatory conditions C1–C3 and validations V1–V8 slip, delaying pilots | M | H | Scheduled in roadmap Phase 1–2; tracked in architecture/validation-plan.md; no "production-ready" claim until all pass | CTO | Open |
| R20 | Payroll validation (V3) needs Uzbek payroll rules that are outside the funded scope (budget §5 package) | M | M | Validate a sample month with Frappe HR in Phase 2; full payroll go-live needs separate funding | PO | Open |
| R21 | Dependency licenses not inventoried before distribution | M | H | Generate a license inventory (pip/npm/apps) in CI from Phase 1; reviewed in the D2 legal opinion | CTO | Open |
| R22 | ERPNext upgrade renames internals that the engine depends on (system-posting origin list, `scrap_asset` endpoint, amount field names such as `net_purchase_amount`) | M | M | Pinned ERPNext version; fail-closed design (postings are blocked, not bypassed); upgrade smoke test must run `tests/policy` and the in-bench suite | CTO | Open |
| R23 | Controls bypassed by privileged technical access (Administrator, `bench`, direct SQL), including the approval log | M | H | Production: vaulted break-glass account, separate DB users, DB audit/binlog, hash chain over approval log; no app admin has DB access (gaps G4, G5) | CTO | Open |
| R24 | Approval rules or role assignments weakened by an administrator without a second person | M | H | Admin roles have no posting/approval rights; all changes versioned; four-eyes on rule and role changes planned (gaps G2, G3) | CTO | Open |
| R25 | ERPNext code paths that check standard role names deny legitimate work to 2B-only users (fail closed) | M | M | Inventory role-name checks in ERPNext v16 and map them to 2B roles (gap G7); pilot walk-through per role | CTO | Open |
| R26 | Payroll approval not enforceable until Frappe HR is installed; licence review needed for hrms under D2 | H | M | Engine is generic; add hrms, matrix rows and tests in Sprint 1.2 (gap G1, links R20) | CTO | Open |
