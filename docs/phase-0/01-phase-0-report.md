# 2B — Phase 0 Report: Research and Validation

| | |
|---|---|
| Status | **Draft v0.1. Desk research only. The PoCs have not run yet.** |
| Date | 2026-12-09 |
| Author | Claude Code (acting CTO) |
| Approver | Product Owner |
| Related | [02-poc-plan.md](02-poc-plan.md), [03-risk-register.md](03-risk-register.md), [ADR-0001](../adr/0001-erp-foundation.md) |

> **Evidence level.** This report draws on vendor documentation, release notes and secondary sources (listed in §13), plus general knowledge of both frameworks. **The PoCs have not been executed.** The recommendation in §11 is therefore provisional, and the PoC is designed to confirm or overturn it. Every claim marked *(verify in PoC)* is a hypothesis, not a finding.

> **Corrections (2026-12-09, after PO review):**
> (1) §0.3 said large taxpayers "must already report under IFRS". That is superseded. Under PP-282, mandatory IFRS is tied to **public-interest-entity (ОЗО) status**, and PP-4611 para 1 lost force on 17.12.2025. NFRS is a **phased** transition: only NSBU 1 is confirmed cancelled on 01.01.2027. See [../regulatory/uz-accounting-framework.md](../regulatory/uz-accounting-framework.md).
> (2) The exchange rate ≈11,800 is superseded by the official CBU rate of **12,101.96 (08.12.2026)**. See [04-budget-and-resources.md](04-budget-and-resources.md).
> (3) Decision status is tracked in [../decision-register.md](../decision-register.md).
> (4) **2026-12-10, after the PoC:** §3 and §5 said Odoo's `l10n_uz` exists only up to v13. That is wrong for current versions. Odoo 19 ships an **official `l10n_uz`** (Odoo S.A., LGPL-3) with a ~276-account NAS chart and 12% VAT taxes. ERPNext still has no Uzbek localization. The PoC also found that Odoo CE's accounting stack depends on AGPL-3 OCA modules (§4). The evidence-based comparison is in [05-poc-comparison-report.md](05-poc-comparison-report.md).

---

## 0. Executive summary

1. **Provisional recommendation: ERPNext v16 / Frappe Framework.** Use Frappe HR for People, and build 2B as a set of separate Frappe apps plus one independent FastAPI service for 2B AI. ERPNext ships complete accounting, manufacturing, subcontracting (toll processing) and HR/payroll under one open-source license. Odoo Community does not: full accounting, payroll and quality are Enterprise-only, so they would have to be rebuilt or assembled from OCA modules. With 80–100m UZS this difference is decisive.
2. **The main cost of that choice is licensing.** ERPNext is GPLv3. Odoo Community is LGPLv3. If 2B is *distributed* on-premise, the Frappe-based apps will most likely have to ship with source code under the GPL. SaaS delivery does not trigger this, because the GPL is not the AGPL. This is a business decision for you (Decision D2).
3. **Statutory accounting is changing now.** Per the sources in §13, **NFRS 1 and NFRS 2 replace NAS 1 from 1 January 2027** (MoEF Order No. 3923, 13 Aug 2026), and about 30 NFRS are planned for 2026–2027. JSCs, banks, insurers and **large taxpayers** must already report under IFRS. "BHMS-first" must therefore mean a configurable national statutory framework (NAS → NFRS) with IFRS as a parallel book from day one, not a hard-coded NAS 21 implementation. *The primary source (lex.uz) has not been checked yet.*
4. **The budget covers validation and a narrow pilot MVP, not a full ERP.** 80–100m UZS is about **US$6.8k–8.5k** (≈11,800 UZS/USD, Aug 2026 CBU rate; check the current rate on cbu.uz). That buys Phase 0, Phase 1, and a focused Phase 2 MVP for the two pilots, and only if we **reuse** an ERP foundation and use Claude Code for most of the engineering. A custom-built ERP is not feasible at this budget.
5. **Next step, once you approve:** run the 12-scenario PoC on both platforms locally (about 6–8 working days, no paid services), then return with evidence and a final recommendation.

---

## 1. Repository and environment assessment

| Item | Finding | Action |
|---|---|---|
| Project folder | Empty. No existing code, docs or data. | Initialized a local git repo on `main` with `.gitignore`, `CLAUDE.md` and `docs/`. No remote yet. |
| GitHub CLI (`gh`) | Not installed | Needed before first push. Pushing requires your approval. |
| Hardware | Apple Silicon (arm64), 10 CPU, 16 GB RAM | Enough to run both PoCs, one at a time. |
| Disk | **34 GB free (84% used)** | Enough for the PoCs (~10–12 GB). Tight for long-term work. |
| Docker | v29.4.3 + Compose v5.1.3, but **the daemon is not running** | Start Docker Desktop before the PoC. |
| Python | System 3.9.6, Homebrew 3.11 | Both Frappe v16 and Odoo 20 need a newer Python than the system 3.9. Use their Docker images, not the host Python. |
| Node | v25.9 | Fine for tooling. Frappe pins its own Node in Docker. |
| PostgreSQL 16, Redis 8.8 | Installed via Homebrew | Useful for Odoo / FastAPI. Containers will be used for isolation. |
| MariaDB | Not installed | ERPNext needs it. It will run in Docker. |

**Conclusion:** the environment is suitable for a container-based PoC. No paid services are needed for Phase 0.

---

## 2. ERPNext / Frappe architecture assessment

**Version:** ERPNext, Frappe Framework and Frappe HR **v16**. Stable since 12 Jan 2026, with point releases through v16.60 (Nov 2026). No v17 has been announced.

| Area | Assessment |
|---|---|
| Architecture | Metadata-driven framework. "DocTypes" define the schema, forms, permissions and REST API automatically. Python server, MariaDB, Redis (cache + queue), RQ background workers, Socket.IO realtime. Desk UI and the new v16 Desktop UI are built on Vue (frappe-ui). |
| Extensibility | **Strong.** Separate "apps" extend ERPNext through hooks (`doc_events`, `override_doctype_class`), custom fields, patches and fixtures, without touching core. This fits the "don't modify core" rule. |
| Accounting | Full double-entry GL, multi-company, multi-currency with exchange revaluation, accounting dimensions (custom analytics, can be mandatory per account), cost centers with distribution, budgets, period closing, deferred revenue/expense, fixed assets with depreciation, **Finance Books**, bank reconciliation, payment requests, dunning, inter-company invoices. Cancelling a document creates reversing GL entries (immutable-ledger style). |
| Parallel IFRS | No native "parallel ledger with a different chart of accounts". The practical pattern: statutory GL as the base, plus IFRS adjustment entries tagged with an `IFRS` **Finance Book**, plus an account-mapping layer for IFRS presentation *(verify in PoC: GL filters by finance book for TB/P&L/BS)*. |
| BHMS/NFRS localization | **No existing Uzbek localization found.** Must build: NAS 21 chart (and the MoEF IFRS-based recommended chart), VAT templates, ОСВ/Account card/Шахматка reports, print forms (счёт-фактура, ТТН, доверенность), and the 1C-style subconto model mapped to Party + accounting dimensions. |
| Manufacturing | BOM (multi-level, **scrap and by-product/secondary items**), routings, workstations, work orders, job cards, production plan, MRP, **process loss**, **subcontracting (toll processing)**, quality inspection, downtime. Strong base for ginning and spinning *(verify multi-output costing for fiber/seed/lint in PoC)*. |
| Inventory | Multi-warehouse, batches, serials, expiry, FIFO / moving average, stock reconciliation, reservation, putaway, quality inspection. |
| HR / Payroll | Frappe HR (separate GPLv3 app): employees, attendance, shifts, leave, payroll with salary structures and formulas, appraisals, recruitment. Uzbek payroll taxes (НДФЛ 12%, social tax, INPS) must be configured *(verify current rates with the accountant)*. |
| Multi-tenancy | **Site-per-tenant with a database per tenant** (bench multi-site). This gives hard DB-level isolation by design, which meets §14 of the brief. Large customers can get a dedicated bench or server. Limit: running many small sites on one bench needs operations tooling (Frappe's open-source "Press" is a reference). |
| API | Automatic REST for every DocType, whitelisted RPC methods, webhooks, OAuth2, API keys/tokens. |
| Mobile | Responsive Desk. v16 Desktop UI improves it. PWA-style custom frontends via frappe-ui. No polished native app (community apps exist). |
| Security | Role + DocType + field-level permissions, user permissions (row-level, close to ABAC), 2FA (TOTP/SMS/email), version log for every document, permission and activity logs. |
| Performance | Proven at a few thousand users per site with tuning. MariaDB GL tables need indexing and archiving at high volume. |
| Ecosystem | Smaller than Odoo's, but one vendor ships everything in open source. Active forum, Frappe Cloud marketplace. Local Frappe developers in Uzbekistan are **scarce** (risk R7). |
| Upgrades | Yearly major versions with migration patches. Custom apps built on hooks and custom fields usually upgrade cleanly. |

## 3. Odoo Community architecture assessment

**Version:** Odoo **20** (released Sept 2026). Odoo 19 is the previous release. Community is LGPLv3 and Enterprise is proprietary.

| Area | Assessment |
|---|---|
| Architecture | Python ORM with strong model inheritance (`_inherit`), PostgreSQL, XML views, OWL (JS) frontend, workers with longpolling/websocket. Very clean module system. |
| Extensibility | **Excellent.** Inheritance of models, views and controllers is first-class. This is Odoo's strongest technical asset. |
| Accounting (CE) | Community ships the **"Invoicing" app**: invoices, bills, payments, journals, taxes, analytic accounting, multi-currency. **Enterprise-only:** full Accounting app (financial reports, bank reconciliation widget, assets, deferrals, budgets, consolidation, follow-ups). Community deployments fill these gaps with **OCA modules** (account-financial-reporting, account-financial-tools, mis-builder, account-reconcile, asset management) or third-party kits *(verify OCA readiness for v19/v20 in PoC)*. |
| Parallel IFRS | No native parallel ledgers in CE. Possible through separate journals + analytic plans + MIS Builder reports. More custom work than in ERPNext. |
| Localization | Community `l10n_uz` (CodUP) exists **only up to v13** and is about 41 lines (chart only). Effectively a rebuild. |
| Analytics | **Strong:** analytic plans and multi-dimensional analytic distribution (v16+). Arguably better than ERPNext dimensions for management accounting. |
| Manufacturing (CE) | MRP: BOMs, work orders, work centers, by-products, unbuild, subcontracting. **Enterprise-only:** PLM, Quality, MPS, shop-floor/tablet MES *(verify per version)*. |
| HR / Payroll | Employees, time off, attendance, recruitment in CE. **Payroll is Enterprise-only.** OCA `payroll` is community-maintained and lags versions. |
| Multi-tenancy | Database per tenant via `dbfilter` on one Odoo instance, or instance per tenant. Hard DB isolation is possible. |
| API | XML-RPC/JSON-RPC over the ORM. REST needs OCA/third-party modules (Odoo 19+ adds a JSON-2 API *(verify)*). |
| Mobile | Responsive web is good. The official mobile apps are tied to Odoo SA services *(verify for CE)*. |
| Security | Groups, access rights, record rules (row-level), multi-company rules, 2FA in CE. Audit trail: CE has mail-thread tracking. Full audit trail is mostly OCA `auditlog`. |
| Ecosystem | **Largest open-source ERP ecosystem.** Many integrators in CIS/Central Asia, larger talent pool. |
| Upgrades | **Major weakness.** A new major version every year with breaking ORM/view changes. Odoo SA's upgrade service covers Enterprise only. CE plus OCA upgrades are self-managed, and OCA ports lag by 6–12 months. |

## 4. Licensing comparison

| Topic | ERPNext / Frappe (GPLv3) | Odoo Community (LGPLv3) | Odoo Enterprise |
|---|---|---|---|
| Use as SaaS without publishing source | ✅ Allowed (GPLv3 ≠ AGPL) | ✅ Allowed | Requires a paid subscription and partner terms |
| Sell on-premise copies | ✅ Allowed, but **distributed derivative code (2B apps importing Frappe) must be offered under GPL with source** *(legal opinion needed)* | ✅ Allowed. Odoo SA's position is that separate modules can carry their own license (OPL/proprietary) | ❌ Cannot redistribute or rebrand |
| Proprietary 2B code | Possible only in **separate services** talking over the network/API (e.g. 2B AI, Integration Hub gateway), or SaaS-only features | Possible in modules | n/a |
| Rebrand as "2B" | ✅ White-labelling is not prohibited. Cannot use "ERPNext"/"Frappe" in the product, company or domain name without written permission. Attribution expected. | ✅ Same principle. "Odoo" is a trademark. | ❌ |
| Fees to vendor | None | None | Per user per month |

**Implication:** with ERPNext, 2B's commercial value lies in SaaS operations, localization quality, implementation, support, and proprietary separate services (AI, integration gateway, analytics). That is a viable model and is how most Frappe partners operate. If you need closed-source on-premise modules, Odoo CE is legally easier, but you rebuild the accounting, payroll and quality features that ERPNext already ships. **A lawyer must review this before commercial launch (Decision D2).**

## 5. Feature coverage comparison (out of the box, no 2B development)

Scale: ●●● ready · ●●○ partial or needs config · ●○○ needs significant build · ○○○ absent

| Requirement (brief §) | ERPNext v16 | Odoo 20 CE | Odoo CE + OCA |
|---|---|---|---|
| General ledger, AR/AP, bank & cash (§9.2) | ●●● | ●●○ | ●●● |
| Financial statements, TB, GL reports (§10) | ●●● | ●○○ | ●●○ |
| ОСВ / Account card / Шахматка / Subconto (§10) | ●●○ | ●○○ | ●●○ |
| Parallel IFRS (§7) | ●●○ | ●○○ | ●○○ |
| Analytical dimensions / BU reporting (§8) | ●●○ | ●●● | ●●● |
| Fixed assets & depreciation | ●●● | ○○○ | ●●○ |
| Budgeting | ●●○ | ○○○ | ●●○ |
| Multi-company & inter-company | ●●● | ●●● | ●●● |
| Procurement / sales / CRM (§9.3) | ●●● | ●●● | ●●● |
| Inventory, batches, valuation (§9.4) | ●●● | ●●● | ●●● |
| Manufacturing: BOM, WO, MRP, by-products (§9.5) | ●●● | ●●○ | ●●○ |
| Toll manufacturing / subcontracting | ●●● | ●●○ | ●●○ |
| Quality control | ●●○ | ○○○ | ●○○ |
| HR & payroll (§9.6) | ●●● | ●○○ | ●○○ |
| Maintenance, projects | ●●○ | ●●○ | ●●○ |
| Workflow engine (no-code approvals) (§17) | ●●● | ●○○ | ●●○ |
| REST API (§12) | ●●● | ●●○ | ●●○ |
| Audit trail (§7, §15) | ●●● | ●○○ | ●●○ |
| Tenant isolation at DB level (§14) | ●●● | ●●● | ●●● |
| Uzbek localization | ○○○ | ○○○ | ○○○ |
| Translations uz/ru/en (§16) | ●●○ (ru good, uz partial) | ●●○ (ru good, uz partial) | ●●○ |
| Upgrade burden | ●●○ | ●○○ | ●○○ |

**Reading:** ERPNext covers more of the brief without development, especially accounting, payroll, workflow and audit. Odoo CE is stronger in analytics and has a larger ecosystem, but needs OCA plus custom work for finance and HR. *These ratings will be scored again with evidence in the PoC.*

## 6. PoC implementation plan

The full protocol, data set, scoring rubric and evidence format are in [02-poc-plan.md](02-poc-plan.md). Summary:

- **Setup:** Docker Compose, one platform at a time (RAM). ERPNext v16 via `frappe_docker`. Odoo 20 CE plus a pinned OCA set via the official image. Local only. No paid services.
- **Same data set:** demo company "Demo Tekstil MChJ" (UZS, VAT 12%), three business units (Ginning, Spinning, Agriculture), a reduced NAS 21 chart, and the same counterparties, items and quantities.
- **12 scenarios** exactly as in brief §4, each **scripted through the API** (Python) so results are reproducible, plus manual UI screenshots.
- **Evidence:** API logs, TB/P&L exports, backup and restore checksums, screenshots, a time log, and a gaps list for each platform.
- **Scoring:** weighted rubric (Accounting 30%, Manufacturing 15%, Licensing/commercial 15%, Extensibility 10%, Multi-tenancy & security 10%, TCO 10%, UX/i18n 5%, Ecosystem 5%).
- **Duration:** ~6–8 working days. **Output:** PoC report, evidence folder, final recommendation, ADR-0001 for approval.

## 7. Pilot scenarios

### 7.1 Hazorasp-Textil: one legal entity, three business units

| # | Scenario | What it proves |
|---|---|---|
| H1 | **Raw cotton intake from farmers:** weighbridge receipt, moisture/trash conditioning (физический → зачётный вес), grade/class, purchase price per grade, payable to the farmer | Purchase receipt with quality-based quantity and price adjustment, party subledger |
| H2 | **Ginning run:** raw cotton → fiber (lint), cotton seed, linter, ulyuk/waste. Multi-output production with cost allocated by a configurable key (weight or market value) and yield % | By-product BOM, process loss, joint-cost allocation |
| H3 | **Internal transfer** of fiber from Ginning to Spinning at a **transfer price** | BU-level management P&L, and internal turnover eliminated in the company-level statements |
| H4 | **Spinning:** fiber → yarn (Ne 20/1, 30/1), waste, machine hours | Routing, workstations, cost per kg by count |
| H5 | **Agriculture season:** field/plot, sowing, seeds, fertilizer, fuel, labor, harvest → raw cotton delivered to Ginning | Project/field costing, cost per ha and per tonne, internal supply to Ginning |
| H6 | **Shared overhead allocation** (electricity by meter readings, admin by headcount) across the 3 BUs | Configurable allocation rules |
| H7 | **Yarn export sale** in USD, customs/export documents, FX revaluation | Multi-currency, exchange differences |
| H8 | **Month-end close:** depreciation, payroll accrual, VAT ledger, ОСВ, BU P&L, consolidated company P&L and BS | End-to-end close |
| H9 | **Opening balances from 1C**, with analytical detail (by counterparty and contract, inventory by item, warehouse and batch, fixed assets by card) | Migration Center design |

### 7.2 ASPTEX

**Information is needed from you** before these scenarios are final: legal form, activity (spinning, weaving, garments, trading?), headcount, current 1C configuration (БП 3.0 / УТ / ERP?), integrations in use (Didox, bank client), and whether it is a large taxpayer (IFRS mandatory). Provisional scenarios: A1 purchase–production–sale cycle; A2 toll manufacturing (давальческое сырьё) in both directions; A3 e-invoice via Didox (export/import in fallback mode); A4 bank statement import; A5 payroll for one month; A6 opening balances from 1C; A7 ОСВ and financial statements reconciled with 1C for the same period (the **acceptance test**: 2B ОСВ = 1C ОСВ).

**The pilot acceptance rule for both pilots:** a parallel run for at least one closed month. The ОСВ, VAT ledger and inventory balances must match 1C, and differences must be explained. No live accounting is replaced without your explicit approval.

## 8. Initial budget allocation (80–100m UZS)

**Assumptions** (each needs confirmation): ≈11,800 UZS/USD; Claude Code does most coding, testing and documentation; humans provide domain validation, review, operations and on-site pilot work; local market rates are estimates, not quotes.

| # | Item | Scope | Estimate (m UZS) | % |
|---|---|---|---|---|
| 1 | **Accounting/tax expert** (part-time, ~4 months) | NAS/NFRS chart, posting rules, report formats, VAT/payroll rules, pilot acceptance sign-off | 14 | 15% |
| 2 | **Senior Frappe/Python developer** (contract, ~3 months) | Code review, localization app, reports, production costing, integrations, pilot fixes | 40 | 44% |
| 3 | **Implementation/QA specialist** (~2.5 months, on-site at pilots) | 1C data exports, migration trials, user training, parallel-run reconciliation | 12 | 13% |
| 4 | Infrastructure (pilot VPS ×2, backups, domain, ~6 months) | Requires approval as a paid service | 4 | 4% |
| 5 | Legal | GPL/LGPL opinion, trademark search for "2B" in UZ (and WIPO check) | 5 | 6% |
| 6 | Brand assets | Final vector logo refinement by a designer (Claude Code drafts the SVGs) | 3 | 3% |
| 7 | Contingency (~13%) | | 12 | 13% |
| | **Total** | | **90** (range 80–100) | 100% |

**At 80m:** reduce item 2 to ~2.5 months and item 7 to 8m. **What is *not* funded:** native mobile apps, MES/IoT, advanced AI (CFO/auditor), the full 1C coverage matrix beyond what pilots use, international localizations, SaaS billing automation, penetration testing, and official tax/bank API certification (if fees apply).

**Phase timeline at this budget (estimate):**

| Phase | Duration | Key deliverables | Gate |
|---|---|---|---|
| 0 Research & PoC | 2 weeks | PoC report, ADR-0001 | Your approval |
| 1 Foundation | 4–5 weeks | Repo, CI, Docker, 2B theme and brand, i18n uz/ru/en, roles, tenant provisioning, audit config | Demo |
| 2 MVP | 8–10 weeks | UZ localization app, ОСВ/card/шахматка, procurement, sales, stock, bank import, fixed assets, basic production + ginning by-products, 1C opening-balance migration, dashboards | UAT |
| 3 Pilots | 6–8 weeks (parallel run) | Two pilots, one closed month reconciled with 1C | Pilot acceptance |

## 9. Proposed 2B technical architecture (assuming ERPNext is confirmed)

```
                 ┌─────────────── Clients ────────────────┐
                 │ 2B Web (Desk + 2B theme) · 2B PWA (Vue/ │
                 │ frappe-ui) · API consumers · later iOS/ │
                 │ Android                                 │
                 └───────────────┬─────────────────────────┘
                                 │ HTTPS (Nginx/Traefik, TLS, rate limit)
        ┌────────────────────────┴───────────────────────────────┐
        │            2B Platform — Frappe bench (modular monolith) │
        │  Frappe Framework (unmodified) · ERPNext · Frappe HR    │
        │  ── 2B apps (separate repos/packages) ──────────────────│
        │  twob_core      brand, tenant admin, i18n uz, audit ext,│
        │                 role templates, feature flags/modules   │
        │  twob_uz        NAS/NFRS charts, VAT, posting rules,    │
        │                 ОСВ/шахматка/карточка/subconto reports, │
        │                 print forms (счёт-фактура, ТТН…)        │
        │  twob_factory   ginning by-products & joint costing,    │
        │                 spinning, toll mfg, (later) MES         │
        │  twob_agri      fields, seasons, operations, yield/ha   │
        │  twob_mgmt      BUs, transfer pricing, eliminations,    │
        │                 allocation rules, IFRS book mapping     │
        │  twob_migrate   1C/Excel/XML import, validation, recon  │
        │  twob_connect   Integration Hub: Didox, soliq, banks,   │
        │                 E-IMZO, OneID — retries, idempotency    │
        │  MariaDB (DB per tenant) · Redis · RQ workers · cron    │
        └────────────────────────┬───────────────────────────────┘
                                 │ REST + signed webhooks (scoped API keys)
        ┌────────────────────────┴───────────────────────────────┐
        │ 2B AI service (FastAPI, separate process & repo)        │
        │ provider adapters (Claude, GPT, Gemini, local LLM),     │
        │ per-tenant policy: allowed providers, field masking,    │
        │ anonymization, retention, usage audit; OCR/extraction;  │
        │ suggestions only → drafts that need human approval      │
        │ PostgreSQL (+pgvector) for AI audit and embeddings      │
        └─────────────────────────────────────────────────────────┘
```

Key decisions in this design:

- **Modular monolith** on Frappe. The only separate service is **2B AI**. It is isolated because of data-privacy policy, different scaling and, as a side effect, licensing freedom.
- **Tenancy:** a shared bench with a **database per tenant** for SME SaaS, a dedicated bench or server for large customers, and the same Docker images for on-premise. Tenant isolation is enforced by the separate DB plus site config, never by the frontend.
- **Posting integrity:** ERPNext's native cancel-reverse behaviour is kept. Configuration forbids amending posted documents without reversal. AI writes only **Draft** documents. Submission requires a workflow approval by a role that has permission to post.
- **Statutory framework abstraction:** `Accounting Framework` settings per company (NAS-2026 / NFRS-2027 / IFRS) drive the chart template, report formats and the posting-rule set. IFRS is a Finance Book with mapped adjustments.
- **BU model (Hazorasp-Textil):** one Company, with "Business Unit" as a mandatory accounting dimension (alongside cost centers). Internal transfers are stock transfers with a transfer-price valuation entry in a management book, eliminated in company-level statutory reports.
- **Frontend:** a 2B theme over the Frappe Desk for back-office work first. Mobile/PWA workspaces are built with **Vue/frappe-ui** (the framework's native stack) rather than React, to avoid maintaining two UI systems. Decision D5.
- **CI/CD:** GitHub Actions running lint, unit tests (`bench run-tests`), API tests, a migration test from the previous release, and a backup/restore test. Images are built per release.

## 10. Risk register (summary)

The full register is in [03-risk-register.md](03-risk-register.md). The top five:

| ID | Risk | L | I | Mitigation |
|---|---|---|---|---|
| R1 | Budget insufficient for the brief's scope | H | H | Strict phase gates. Reuse ERPNext. Fund later phases from pilot results. |
| R2 | NAS → NFRS change from 2027-01-01 (moving requirements) | H | H | Framework abstraction. Engage the accountant early. Track MoEF releases. |
| R3 | GPL obligations conflict with the on-premise business model | M | H | Legal opinion. Keep proprietary value in separate services. |
| R4 | 1C pilot data quality and analytics depth (subconto) | H | M | Trial migrations, reconciliation reports, cut-off in a closed month. |
| R5 | No official or open APIs for soliq/Didox/E-IMZO for third-party ERPs | M | H | Official registration as a software provider. File-based fallback (JSON/XML). |

## 11. Recommendation with evidence

**Provisional recommendation: ERPNext v16 + Frappe HR as the foundation of 2B, extended through separate 2B apps and a separate 2B AI service.** Final after the PoC.

Reasons, in order of weight:

1. **Functional coverage per UZS.** Accounting, fixed assets, budgeting, manufacturing with by-products and subcontracting, quality, payroll and a workflow engine are all open source and maintained by one vendor (§5). On Odoo CE, the finance and HR gaps alone would consume most of the budget.
2. **Fits the accounting-integrity requirements.** The cancel → reverse GL model, document version history and submit/approve workflow are native (§2).
3. **Tenant isolation** with a database per site is the framework default (§14 of the brief).
4. **Upgrade cost:** custom apps on hooks and custom fields migrate more cheaply than Odoo CE + OCA stacks, which lag Odoo's yearly breaking releases.

**When Odoo CE would be the better choice:** if you decide that **closed-source on-premise distribution** is central to the business model (D2), or if the PoC shows ERPNext cannot handle by-product costing or BU eliminations without core changes.

**What would make me change the recommendation:** failure of PoC scenarios 1, 7 or 8 on ERPNext (CoA/opening balances, production, TB), API or tenant isolation weaknesses, or legal advice that the GPL makes the intended model unviable.

## 12. Decisions required from the Product Owner

| ID | Decision | My recommendation | Needed by |
|---|---|---|---|
| **D1** | Approve running the PoC on **both** ERPNext v16 and Odoo 20 CE (local, no cost) | Approve | Now |
| **D2** | Licensing model: accept GPLv3 obligations for on-premise distribution (open-source 2B Frappe apps for on-prem customers; proprietary value in SaaS, services and separate AI/integration services)? | Accept, subject to a legal opinion | Before the final platform decision |
| **D3** | Statutory standard: build for **NFRS from 2027** (with NAS support for 2026 opening balances and comparatives) instead of NAS-only, with IFRS as a parallel book | Approve | Before Phase 2 |
| **D4** | Confirm whether Hazorasp-Textil and ASPTEX are large taxpayers or JSCs (IFRS mandatory), and provide the ASPTEX profile (§7.2) | Information | Before the PoC data set is finalized |
| **D5** | Frontend: Frappe Desk + Vue/frappe-ui instead of React | Approve | Phase 1 |
| **D6** | Budget scope: accept that 80–100m UZS funds Phases 0–3 for the two pilots only (§8, "not funded" list) | Approve | Now |
| **D7** | Authorize obtaining **read-only 1C exports** (not live access) from both pilots for migration trials, and say who signs off data use and anonymization | Approve | Phase 2 |
| **D8** | Paid items when needed: pilot VPS (~4m UZS), legal review (~5m), contract developer and accountant. Each will be requested separately before activation. | — | Phase 1 |
| **D9** | GitHub: which account or organization hosts the repo, and should it be private? (`gh` is not installed yet) | Private repo under a 2B org | Phase 1 |

---

## 13. Sources

- Frappe — Version 16 release: https://frappe.io/erpnext/version-16 · https://discuss.frappe.io/t/frappe-erpnext-and-frappe-hr-version-16-release/159053 · v16.60: https://frappe.io/blog/product-updates/announcing-framework-erpnext-and-frappe-hr-v1660 · Jan 2026 newsletter: https://frappe.io/times/january-2026
- Frappe license & trademark: https://docs.frappe.io/legal/others/license-and-trademark · https://frappe.io/blog/general/why-you-should-not-rebrand-erpnext · ERPNext regional charts: https://docs.frappe.io/erpnext/regional/regional-chart-of-accounts.md
- Odoo licenses: https://www.odoo.com/licenses · https://www.odoo.com/documentation/master/legal/licenses.html · release notes: https://www.odoo.com/page/release-notes · Odoo 20 notes: https://www.odoo.com/ko_KR/odoo-20-release-notes · Wikipedia: https://en.wikipedia.org/wiki/Odoo
- Odoo CE vs EE (third-party, verify): https://www.cybrosys.com/blog/odoo-20-community-vs-enterprise-invoicing-and-accounting-features · https://www.cybrosys.com/blog/odoo-20-community-vs-enterprise-features-by-department · https://ventor.tech/odoo/odoo-17-community-vs-enterprise/
- Odoo `l10n_uz`: https://apps.odoo.com/apps/modules/13.0/l10n_uz
- Uzbekistan NFRS / NAS: https://tax-legal.uz/en/nsbu/ · https://tax-legal.uz/en/legal-news/2026/ · https://gov.uz/en/imv/news/view/123216 · https://gov.uz/en/imv/news/view/152944 · https://gov.uz/en/imv/news/view/244064 · Rödl accounting guide: https://www.roedl.com/wp-content/uploads/2026/01/Roedl-Brochure-Accounting-Guide-Uzbekistan-eng.pdf
- E-invoicing / Didox: https://edicomgroup.com/electronic-invoicing/uzbekistan · https://buxgalter.uz/uz/publish/doc/text156636_otpravka_elektronnyh_schetov-faktur_v_didoks_stala_besplatnoy · unofficial SDK: https://github.com/mirzaevoff/didox
- Exchange rate: https://kun.uz/en/news/2026/08/19/us-dollar-falls-below-uzs-11800-mark · https://cbu.uz/en/
