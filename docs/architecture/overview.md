# 2B — Architecture Overview (v1, after ADR-0001)

Status: approved foundation (D10, 2026-12-10). This document describes how 2B is built on ERPNext v16 + Frappe. The original diagram and rationale are in [Phase 0 report §9](../phase-0/01-phase-0-report.md#9-proposed-2b-technical-architecture-assuming-erpnext-is-confirmed).

## 1. Building blocks

| Layer | What | Rule |
|---|---|---|
| Framework | Frappe v16, ERPNext v16, Frappe HR v16 (pinned versions) | **Never modified.** Upgrades through `bench migrate`, tested in CI |
| 2B apps | `twob_core`, `twob_uz`, `twob_factory`, `twob_agri`, `twob_mgmt`, `twob_migrate`, `twob_connect` | Each is a separate Frappe app in [`apps/`](../../apps/). Its own tests, its own translations (uz/ru/en) |
| 2B AI | FastAPI service, separate process and repo folder `services/ai` (Phase 5) | Talks to the ERP only through scoped API keys. Writes **drafts only** |
| Data | MariaDB: one database **and one DB user** per tenant site. Redis for cache and queues | Tenant isolation is enforced at the app and DB layers (verified, PoC S12) |
| Delivery | One Docker image per release: the ERPNext base image plus 2B apps. Same image for SaaS and on-prem | Built from [`deploy/`](../../deploy/). No manual changes on servers |

## 2. App responsibilities

| App | Owns | First conditions it serves |
|---|---|---|
| `twob_core` | 2B brand and theme, role templates, **permission test harness (C3)**, approval invariants, audit settings, feature flags, tenant provisioning helpers | C3, V6, V7 |
| `twob_uz` | Accounting Framework registry (NAS/BHMS, NFRS, IFRS) with **effective-dated rule versions**, NAS chart template, VAT 12%, UZS currency data, **2B reporting engine: ОСВ, account card, шахматка (C2)**, Uzbek print forms | C2, V5, V8 |
| `twob_factory` | **Ginning joint-cost allocation (C1)**, spinning, toll manufacturing, meter-based allocation | C1, V1, V2 |
| `twob_agri` | Fields, seasons, operations, yield and cost per hectare | Phase 4 |
| `twob_mgmt` | Business units, transfer pricing, eliminations, shared-cost allocation rules | V2, Hazorasp BU reporting |
| `twob_migrate` | 1C/Excel/XML import with validation, Dt=Kt checks, reconciliation | Phase 2 |
| `twob_connect` | Integration Hub (Didox, soliq, banks, E-IMZO, OneID): retries, idempotency, encrypted secrets | Phase 2–3 |

## 3. Accounting framework model (D3)

- Each **Company** has an *Accounting Framework Assignment* per period: NAS/BHMS until it is superseded, then NFRS standard by standard, with IFRS as a parallel **Finance Book**.
- Each rule set (chart mapping, posting-rule catalogue, report layout) is a **versioned record with an effective-from and effective-to date**, plus its legal source (lex.uz reference and registration number). Reports for a period use the version in force for that period. Nothing is overwritten.
- NFRS is introduced as a phased transition. Each new standard becomes a new rule version once its registration and effective date are verified on lex.uz. Only NSBU 1 → NSFO 1 is confirmed for 01.01.2027.
- IFRS adjustments post to the "IFRS" finance book. Statutory reports exclude that book; IFRS reports include it (verified in the PoC probe).

## 4. Posting integrity

- The posting engine is ERPNext's standard engine, which is deterministic. 2B code posts only through standard documents (Journal Entry, Stock Entry and similar). It never writes GL rows directly.
- Posted documents are never edited. Corrections use cancel (reversal rows) or adjustment, with links to the original.
- **Approval invariant (C3):** if a workflow covers a document type, no role may submit it outside that workflow. `twob_core` checks this at runtime (a `before_submit` guard) and in CI (the permission test matrix).
- **Approval engine and permission policy (D12):** configurable approval rules (company × document type × amount band × currency × business unit × condition, multi-level, separation of duties) enforced in document hooks for every entry point. 14 2B roles with an explicit least-privilege matrix, an immutable approval log, and chart-of-accounts, stock-scope and asset-disposal controls. See [approval-engine.md](approval-engine.md) and [../security/permission-matrix.md](../security/permission-matrix.md).
- AI and integrations create drafts only.

## 5. Tenancy and deployment

- SaaS SME tenants run as sites on a shared bench, each with its own DB and DB user. Large customers get a dedicated bench or server running the same image.
- On-prem uses the same image and compose files, with configurable integrations and encrypted backups (built-in gpg, verified in PoC S12).
- Environments: `dev` (local, `twob-dev` compose project), `test` (CI), `pilot` and `production` (each needs PO approval before first deployment).

## 6. Quality gates (every change)

Unit and integration tests of the 2B apps, the permission matrix (C3), the oracle regression tests carried over from the PoC dataset (C1, C2), and a framework-upgrade smoke test. A module is "done" only when it meets the 12-point acceptance list in the master brief §21.
