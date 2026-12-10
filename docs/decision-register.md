# 2B — Decision Register

| ID | Decision | Status | Date | Notes |
|---|---|---|---|---|
| D1 | Run the PoC on ERPNext/Frappe **and** Odoo Community with the same 12 scenarios, data and acceptance criteria. Docker Desktop allowed for local work. No production deployment. | **APPROVED** | 2026-12-09 | Final platform selection only after both PoCs produce evidence. |
| D2 | Licensing model (GPLv3 obligations for on-premise distribution) | Open | — | PO 2026-12-10: SaaS and on-prem obligations are **not** assumed identical. Before any commercial on-prem distribution: qualified legal opinion, GPLv3 review of core and every distributed component, license review of every dependency and 2B app, documented distribution/source-compliance strategy. 2B must not be represented as fully closed-source until then. |
| D3 | Statutory framework: configurable per company (NAS/BHMS → NFRS phased → IFRS parallel), with versioned rules and effective dates | **Direction given by PO** | 2026-12-09 | PO instruction: not BHMS-only; phased NFRS transition; verify each standard on lex.uz. See [regulatory/uz-accounting-framework.md](regulatory/uz-accounting-framework.md). |
| D4 | Pilot profiles and IFRS applicability | **PARTIALLY OPEN** (re-confirmed 2026-12-10) |  2026-12-09 | Profiles received (both MChJ, not JSC; ASPTEX on 1C:БП Uzbekistan 3.0 via Venkon cloud). **Large-taxpayer status and public-interest-entity status NOT verified.** Do not treat IFRS as mandatory or non-mandatory until confirmed. IFRS applicability is decided on public-interest-entity status and current legislation, not on large-taxpayer status alone. See the regulatory note for what is needed. |
| D5 | Frontend stack (Desk + Vue/frappe-ui vs React) | Open | — | Depends on the platform decision. |
| D6 | Initial budget 80–100m UZS | **APPROVED WITH LIMITATIONS** | 2026-12-09 | Covers the PoCs, MVP foundation, core business functions, both pilots, and initial migration and testing. **Not** approval for a complete commercial ERP. See [phase-0/04-budget-and-resources.md](phase-0/04-budget-and-resources.md). |
| D7 | Read-only 1C exports from the pilots for migration trials | Open | — | — |
| D8 | Paid items (VPS, legal, contractors) | Open | — | Each requested separately before activation. |
| D9 | GitHub remote and publication | **Not authorized** | 2026-12-09 | No remote may be created and nothing published without PO approval. |
| D10 | ERP platform selection | **APPROVED** | 2026-12-10 | ERPNext v16 + Frappe; separate 2B apps; independent 2B AI service; one codebase for SaaS and on-prem subject to licensing compliance. Mandatory conditions C1–C3 and validations V1–V8 in [ADR-0001](adr/0001-erp-foundation.md). Evidence: [phase-0/05-poc-comparison-report.md](phase-0/05-poc-comparison-report.md). |
| D11 | Development authorization for the next phase on ERPNext v16 | **APPROVED (limited)** | 2026-12-10 | No production deployment, no changes to ASPTEX/gold_ai/kip_tarozi environments, no GitHub remote or push without approval. Preserve all PoC evidence. Keep all changes version-controlled locally. |

Standing instructions (2026-12-09): do not change production systems or production accounting data. Report actual evidence, not assumptions.
