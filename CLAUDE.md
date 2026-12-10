# 2B — working rules for Claude Code

2B is a modular ERP and AI business platform (2B Core, Finance, ERP, AI, Factory, People, Insight, Cloud).
The user is the **Product Owner**. Claude Code acts as CTO and engineering team.

## Current phase
Phase 1, Foundation, on **ERPNext v16 + Frappe** (ADR-0001 accepted 2026-12-10, D10). Roadmap: [docs/roadmap.md](docs/roadmap.md).
Mandatory conditions C1–C3 and validations V1–V8 ([docs/architecture/validation-plan.md](docs/architecture/validation-plan.md)) must pass before anything is called production-ready.
2B code lives in separate Frappe apps under `apps/`. Preserve all PoC evidence under `poc/`.

## Approval gates (always ask first)
- Push or merge to `main` on GitHub, or any production deployment
- Irreversible deletion or modification of important data
- Paid services, paid APIs, or anything that creates a financial obligation
- Fundamental architecture or platform changes, or licensing decisions that affect distribution
- Anything that touches a live system, such as the pilots' 1C or production data

## Non-negotiables
- The posting engine is deterministic. AI may suggest entries but never posts them without the configured approval.
- Posted entries are never edited or deleted. Corrections are made by reversal or adjustment, with full audit links.
- Tenant isolation is enforced at the app and DB layers, never only in the frontend.
- Statutory accounting is BHMS/NAS, moving to NFRS from 2027 (see the Phase 0 report). The design must allow parallel IFRS.
- UI languages are uz-Latn, ru and en from the first release. Use the 2B brand tokens (#0B1220, #2563EB, #38BDF8, #64748B, #FFFFFF).
- Don't modify the ERP framework core. Put custom logic in separate apps and document any core change.
- Never commit secrets. Never use production data in development without authorization and anonymization.
- Never claim something is done unless it was executed and verified.
