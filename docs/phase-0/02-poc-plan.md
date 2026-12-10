# 2B — Phase 0 PoC Protocol: ERPNext v16 vs Odoo 20 Community

Status: **Ready to execute after Product Owner decision D1.** Nothing has been run yet.

## 1. Rules for a fair comparison
- Both platforms get the same data set, the same scenarios, and the same success criteria written before execution.
- Configuration and scripts only, with **no core modifications**. Each platform is allowed custom fields and its standard extension mechanism.
- Odoo CE may use **OCA modules only** (pinned list below). No Enterprise modules and no paid third-party apps.
- Every scenario is scripted against the **API** (`poc/<platform>/scenarios/*.py`) and re-run from a clean DB to prove reproducibility. UI screenshots are taken for UX scoring.
- Time spent per scenario is logged. It feeds the TCO estimate.

## 2. Environment
| | ERPNext | Odoo |
|---|---|---|
| Version | Frappe/ERPNext/HRMS v16 latest patch | Odoo 20.0 CE (fallback 19.0 if OCA coverage for 20 is insufficient, recorded as a finding) |
| Source | `frappe/frappe_docker` (pwd/compose) | `odoo:20` official image + `postgres:16` |
| DB | MariaDB 11.x | PostgreSQL 16 |
| Extras | — | OCA: account-financial-reporting, account-financial-tools, account-reconcile, mis-builder, server-tools (auditlog), web, (asset mgmt), payroll (if ported) |
| Location | `poc/erpnext/` | `poc/odoo/` |
| Run | One platform at a time (16 GB RAM) | |

## 3. Common data set ("Demo Tekstil MChJ")
- Company: Demo Tekstil MChJ, STIR 300000000 (fictitious), currency UZS, fiscal year = calendar year, VAT 12% (configurable).
- Business units: GIN (cotton ginning), SPN (spinning), AGR (agriculture), plus ADM (administration).
- Chart: reduced NAS 21 chart of about 60 accounts: 0100 FA, 0200 depreciation, 1000 materials, 2010 main production, 2800 finished goods, 4010 AR, 5010 cash, 5110 settlement account, 5210 FX account, 6010 AP, 6410 budget payments (VAT), 6710 payroll, 8330 charter capital, 8710 retained earnings, 9010 revenue, 9110 COGS, 9410–9430 period expenses, 9540 FX gains/losses, and others.
- Warehouses: Raw cotton yard, Fiber store, Seed store, Yarn store, Materials, Field store.
- Items: Raw cotton (kg, batch by grade), Cotton fiber, Cotton seed, Linter, Waste (ulyuk), Yarn Ne 30/1, Yarn Ne 20/1, Fertilizer, Diesel, Seeds.
- Parties: 3 farmers (suppliers), 1 materials supplier, 2 domestic customers, 1 foreign customer (USD), 1 bank (USD account + UZS account).
- Users and roles: Accountant, Chief accountant (approver), Storekeeper, Production manager, Auditor (read-only), Admin.

## 4. Scenarios and pass criteria

| # | Scenario | Pass criteria (both platforms) |
|---|---|---|
| S1 | Company + NAS chart of accounts via API/import | Chart loads with codes and hierarchy. Account types map to BS/P&L correctly. |
| S2 | Opening balances with analytics: AR by customer and invoice, AP by supplier, stock by item, warehouse, batch, qty and value, 2 fixed assets with cost and accumulated depreciation, cash/bank, capital | Opening TB balances (Dt = Kt). Subledger detail drills down to the party, item or asset level. |
| S3 | Procurement: PO → receipt (raw cotton with conditioning-adjusted qty) → supplier invoice with VAT → payment | GL: Dt 1000/4410(VAT) Kt 6010, then Dt 6010 Kt 5110. Batches carry grade. |
| S4 | Sales: SO → delivery → invoice with VAT (UZS) and an export invoice (USD, 0% VAT) | Revenue, COGS, VAT and AR correct. FX rate stored. |
| S5 | Bank: import a statement (CSV), match payments, revalue the USD account at month end | Matched entries. FX difference posted to 9540/9430. |
| S6 | Inventory: transfer between warehouses, count with variance, batch traceability | Valuation consistent. Variance posted. Batch trace report works. |
| S7 | Production: ginning run, 10,000 kg raw cotton → 3,400 fiber + 5,800 seed + 300 linter + 500 waste, with cost split by value ratio | Single work order/production entry. By-products valued by rule. Yield % reportable. Cost per kg of fiber is computable. |
| S8 | Trial balance (ОСВ format: opening / turnover / closing, Dt and Kt) | Matches a hand-calculated expected TB from the scripted data. |
| S9 | Profit and loss, total and **by business unit** | BU P&L sums to company P&L. |
| S10 | API integration: an external script creates a supplier invoice in Draft, a human approves, it posts. A webhook fires to an external endpoint. | Token auth, idempotent retry (no duplicate), webhook received. |
| S11 | Roles: the Accountant cannot post above a threshold or edit posted entries. The Auditor is read-only. A storekeeper sees only their warehouse. Correction goes through cancel/reverse. | Permission denials logged. Reversal linked to the original. Audit trail shows user and time. |
| S12 | Deployment + backup/restore: fresh install from compose, full backup, destroy, restore, TB identical. Second tenant on the same instance cannot see tenant 1. | Restore checksum of the TB export matches. Cross-tenant access denied at the API. |

**Extra probes** (findings, not pass/fail): parallel IFRS adjustment book (S8-IFRS), shared-cost allocation by electricity meter (H6), toll manufacturing (subcontracting) flow, uz-Latn translation completeness, page-load timing, and DB size after scenarios.

## 5. Scoring rubric (each criterion 0–5, weighted)
| Criterion | Weight |
|---|---|
| Accounting & reporting fit (S1–S5, S8, S9, IFRS probe) | 30% |
| Manufacturing & inventory fit (S6, S7, toll probe) | 15% |
| Licensing & commercial freedom | 15% |
| Extensibility & upgrade safety | 10% |
| Multi-tenancy, security, audit (S11, S12) | 10% |
| Total cost of ownership (effort to close gaps, ops) | 10% |
| UX, mobile, i18n uz/ru/en | 5% |
| Ecosystem & talent availability in UZ | 5% |

## 6. Evidence produced
`poc/<platform>/evidence/`: scenario run logs (JSON), TB/P&L/BS exports (CSV/PDF), screenshots, backup/restore transcript with checksums, gaps list (each gap tagged config / small app / large build / core change), and a time log.

## 7. Schedule (working days)
| Day | Work |
|---|---|
| 1 | Docker setups for both platforms, common data set scripts |
| 2–3 | ERPNext S1–S12 |
| 4–5 | Odoo S1–S12 (+OCA setup) |
| 6 | Extra probes, re-runs from clean DBs |
| 7 | Scoring, PoC report, final ADR-0001 for approval |

## 8. Out of scope for the PoC
Real pilot data (synthetic only), real tax/bank/Didox connections, production hardening, and the final UI theme.
