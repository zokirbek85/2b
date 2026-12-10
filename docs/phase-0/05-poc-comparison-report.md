# 2B — PoC Comparison Report: ERPNext v16 vs Odoo 19 Community

| | |
|---|---|
| Status | **For Product Owner approval (decision D10).** Platform decision stays provisional until you approve. |
| Date | 2026-12-10 |
| Author | Claude Code (acting CTO) |
| Evidence | [`poc/erpnext/evidence/`](../../poc/erpnext/evidence/), [`poc/odoo/evidence/`](../../poc/odoo/evidence/), [`poc/evidence-ui/`](../../poc/evidence-ui/) |
| Protocol | [02-poc-plan.md](02-poc-plan.md): same 12 scenarios, same data set ([`poc/common/dataset.py`](../../poc/common/dataset.py)), same pass criteria, same independent oracle |

## 0. Summary

**Recommendation: ERPNext v16 + Frappe, as proposed in ADR-0001.** The weighted score is **3.7 vs 3.1 out of 5**. The PoC confirmed the provisional recommendation, but on different grounds than expected, and with two new conditions.

- **Both platforms produced the correct books.** On clean re-runs, every closing balance in the trial balance matched the hand-calculated oracle, and total profit was exactly 47,410,000 UZS on both. Neither platform failed scenarios S1 or S8.
- **ERPNext won on control and completeness out of the box.** These passed with configuration only:
  - approval workflow (S10/S11);
  - duplicate-invoice blocking;
  - USD revaluation;
  - profit by business unit to the sum (S9);
  - a parallel IFRS book (Finance Book);
  - encrypted backups;
  - a separate database user per tenant.
- **Odoo Community needed custom code or manual work for several of the same things.** Vendor-bill approval needed a custom add-on (I wrote one, 97 lines). USD revaluation had to be a manual journal entry. Posted entries could be reset to draft until journal locking was enabled. Duplicate vendor references were only warned about. All tenants share one database role.
- **Odoo won in three places.**
  - **Uzbek chart and taxes:** an official `l10n_uz` (Odoo S.A., LGPL) with the NAS chart and 12% VAT. This **corrects my Phase 0 report**, which said no Uzbek localization existed for current versions.
  - **Ginning cost:** Odoo split the 84m UZS joint cost correctly (error ±7k UZS). ERPNext put the processing cost entirely on fiber (error ±932k UZS between products).
  - **Footprint:** a lighter runtime (~0.95 GB vs ~1.4 GB RAM) and a faster restore (4.9 s vs 25 s).
- **New licensing fact:** Odoo Community's accounting stack depends on **AGPL-3** OCA modules: trial balance, reconciliation, assets, MIS reports, audit log, statement import and XLSX export. Unlike the GPL, the AGPL applies to SaaS use. This removes most of the licensing advantage Odoo seemed to have in the Phase 0 report. A legal opinion (D2) is still needed for both.
- **New version fact:** OCA has not yet ported the essential accounting modules to Odoo 20, three months after its release. The Odoo PoC therefore had to use Odoo 19, which means a CE-based 2B would always lag one major version behind.

**Conditions attached to the recommendation:**
1. Build a small `twob_factory` joint-cost step for ginning, which ERPNext lacks (S7).
2. Build our own ОСВ report, because ERPNext's revaluation and FX journals inflate turnover in the GL-derived view (S8).
3. Obtain the GPL legal opinion before any on-premise sale (D2, unchanged).

## 1. What was run

| | ERPNext | Odoo |
|---|---|---|
| Version | Frappe/ERPNext **v16.62.0** (frappe_docker) | **Odoo 19.0-20261203 CE** + OCA 19.0 (pinned commits in `oca-19.0-pins.txt`) |
| Why this version | Latest stable | Odoo 20 was the plan. OCA 20.0 lacks trial balance/GL reports, assets, reconciliation, statement import and payroll ([comparison](../../poc/odoo/evidence/oca-19.0-comparison.txt)), so I used the documented 19 fallback |
| DB | MariaDB 11.8, one DB + one DB user per site | PostgreSQL 16, one DB per tenant, **one role for all** |
| Extras | none | OCA: account_financial_report, account_reconcile_oca, account_asset_management, account_statement_import_sheet_file, mis_builder, auditlog; CE base_automation; **custom add-on `twob_bill_approval`** |
| Isolation | own compose project `twob-erpnext`, loopback port 8090 | own compose project `twob-odoo`, loopback port 8091 |
| Clean re-run (whole suite, API) | **25.5 s** (`poc2.localhost`) | **30.2 s** (`odoo2`) |
| Scripts | 1,019 lines Python | 1,253 lines Python + 97-line add-on |

Both platforms were driven only through their APIs: Frappe REST for ERPNext, and JSON-RPC plus the new JSON-2 API for Odoo. Each was first developed on a run-1 database, then re-run from scratch on a clean one (run 2). The tables below show **run-2 results**. Run 1 is kept as evidence, including the mistakes I made and corrected there. Neither framework's core was modified.

## 2. Scenario results (run 2)

✅ pass, ◐ partial, ❌ fail. "OOTB" means out of the box, before any 2B customisation.

| # | Scenario | ERPNext | Odoo |
|---|---|---|---|
| S1 | Company + NAS chart | ✅ CSV chart import works. **Workaround:** the setup wizard installs VAT 20% templates/accounts that block the import; deleted by script. No Uzbek localization. | ✅ **Official `l10n_uz`**: 276-account NAS chart, VAT 12% taxes (sale→6411, purchase→4411). 5 missing PoC accounts added. |
| S2 | Opening balances with detail (AR/AP by document, stock by item/warehouse/batch, 2 assets with accumulated depreciation, capital) | ✅ Opening temporary account closes at 0 | ✅ Same (assets via OCA asset management) |
| S3 | Procurement with conditioning fields, VAT 12%, payment | ✅ | ✅ Custom fields created via API, no Studio needed |
| S4 | Sales UZS with VAT + export USD 0% | ✅ | ✅ |
| S5 | Bank CSV import, matching, realized FX, USD revaluation | ✅ All native, including the **Exchange Rate Revaluation** tool. Import needs a hidden `template_options` value via the API (UI sets it). | ◐ Import (OCA), matching and realized FX ✅. **No revaluation tool in CE**, and the OCA module is not ported to 19 → **manual journal entry**. |
| S6 | Transfer, count with variance, batch trace | ✅ Stock documents carry their business date/time | ◐ Values ✅, but **stock moves are stamped with the server time of validation**: only the accounting entry can be back-dated. Stock-at-date reports therefore show the entry date, which matters for late entry and migration. |
| S7 | Ginning: 10,000 kg → fiber/seed/linter/waste, joint cost 84m split by value | ◐ Total correct. Co-product % applies only to the raw material (80m); the 4m processing cost goes **100% to fiber**. Error vs oracle: fiber **+932,331**, seed −872,180, linter −60,150 UZS. | ◐ Total correct and the method is correct: processing cost is shared. Error **±7k** UZS (cost share stored with 2 decimals). Requires `force_period_date` (API-only) to date the entry. **Run-1 finding:** the BOM unit silently defaulted to "Units" vs kg and the 4m processing cost was absorbed as 4,000. No validation stopped it. |
| S8 | ОСВ vs oracle (opening / turnover / closing) | ◐ **All closing balances match**; the standard Trial Balance report matches. GL-derived turnover is inflated on 4011 (+275k each side, realized-FX journal) and 5210 (+186.8m each side, revaluation reverse/rebook). | ◐ **All closing balances match**; OCA trial balance exported to XLSX. Turnover inflated on 4011 (+275k, same cause) and 2010 (+80m, raw cotton routed through WIP; legitimate). VAT sub-accounts 4411/6411 rolled up to 4410/6410. |
| S9 | P&L total and by business unit | ✅ Total and all four business units exact | ◐ Total exact. **175k misallocated**: auto-generated FX-difference and stock-count entries carry no business unit (analytic). |
| S10 | API create draft → approval → post, idempotent retry, webhook | ✅ Token auth, duplicate supplier invoice **blocked**, approval by chief, webhook received | ◐ API key + JSON-2 ✅, webhook (base_automation) ✅, approval ✅ **only with the custom add-on**. Duplicate vendor reference **accepted as a second draft** (warning only). |
| S11 | Roles, denials, reversal, immutability | ✅ All denials hold **after** aligning role permissions with the workflow. **Run-1 finding:** a workflow alone did not stop an accountant from submitting through the API. Fixed by configuration and re-tested. | ◐ OOTB: any accountant posts bills directly; a manager can **reset a posted entry to draft**; the vendor reference on a posted bill is editable (tracked in chatter). After the add-on and **journal inalterability (hash)**: all denials hold, and the reversal is linked. Warehouse restriction needs custom record rules. |
| S12 | Backup → restore → identical ОСВ; tenant isolation | ✅ **Encrypted** backup (built-in gpg), restore 25 s, ОСВ SHA-256 identical. Cookie 403, token 401, **DB user of A cannot read B**. | ◐ Backup with filestore, restore 4.9 s, ОСВ SHA-256 identical. Cookie and API key rejected ✅. **No built-in backup encryption** (encrypted with gpg by the operator). **One PostgreSQL role reads every tenant DB** ❌: hard isolation needs one Odoo instance per tenant. |

Detailed logs: `run-log.jsonl` in each `evidence/run2-*` folder. Every line is one check with its raw data.

## 3. Extra probes

| Probe | ERPNext | Odoo |
|---|---|---|
| Parallel IFRS book (S8-IFRS) | ✅ **Finance Book "IFRS"**: the statutory TB excludes the IFRS entry and the IFRS TB includes it. Reports, assets and AR take a finance-book filter. | ◐ No ledger concept in CE. A dedicated "IFRS" journal works for the OCA trial balance with a journal filter, but by **convention only**: the standard P&L, balance sheet and aged AR include it unless every report is filtered. |
| uz-Latn / ru translations (core modules) | ~80–87% of strings translated, Latin script | ~79–86%, Latin script |
| Terminology | "Trial Balance" → "Sinov balansi" (literal; local practice is *aylanma-saldo qaydnomasi*) | Similar literal translations |
| Currency symbol | **UZS shows "лв"** (Bulgarian lev) | **UZS shows "лв"** as well. Configuration fix on both. |
| Page loads (headless, after login) | 87–615 ms | 55–120 ms; Odoo's bank reconciliation screen did not render in 30 s headless (not investigated) |
| Toll manufacturing, cost allocation by meter | Not executed (time-boxed); native Subcontracting exists | Not executed; `mrp_subcontracting` is in CE |

Screenshots of both UIs (login, ledger/trial balance, approved bill, production, sales invoice USD): [`poc/evidence-ui/`](../../poc/evidence-ui/).

## 4. Resources (measured)

| | ERPNext | Odoo |
|---|---|---|
| RAM, idle after the suite | ~1.37 GB (9 containers: web, workers, scheduler, socket, 2× Redis, DB) | ~0.95 GB (Odoo + PostgreSQL) |
| Image size | 7.36 GB | 3.34 GB (+185 MB OCA sources) |
| DB size per tenant after the suite | ~50 MB | ~68 MB |
| New tenant creation | 24–37 s (`bench new-site`) | 23 s (`odoo -i …`) |
| Restore | 25 s | 4.9 s |

## 5. Gaps and the effort to close them

Each gap is tagged as **config**, **small app** (≤ 1 week), **medium** (1–3 weeks) or **ops**.

| Gap | ERPNext | Odoo |
|---|---|---|
| Uzbek localization: chart/taxes | small app (chart template + 12% VAT + fixture cleanup) | ✅ exists (`l10n_uz`) |
| Uzbek reports and print forms (ОСВ, account card, шахматка, счёт-фактура, ТТН) | medium | medium (same work) |
| Joint-cost allocation for ginning | small app | ✅ (precision fix: config/small) |
| Vendor-bill approval workflow | ✅ config | small app (PoC add-on exists; production-grade multi-level ~1 week) |
| Duplicate supplier invoice block | ✅ config | small app |
| FX revaluation | ✅ native | small app (or wait for the OCA port) |
| Business unit on automatic entries | ✅ native (cost center) | small app |
| Back-dated stock documents | ✅ native | **medium, with risk**: touches core stock dating; no OCA module for 19 |
| Posted-entry immutability | ✅ native (cancel = reversal rows) | config (journal hash) |
| Hard tenant isolation | ✅ native | ops: one instance per tenant (more RAM per tenant) |
| Encrypted backups | ✅ native | ops script |
| Parallel IFRS ledger | ✅ native | medium (report-level filter everywhere) |
| Upgrade path | `bench migrate`, free | OpenUpgrade (community) and waiting for OCA ports; the official upgrade service is Enterprise-only |

**Net:** ERPNext needs **2 small apps + 1 medium** (localization, joint cost, reports). Odoo CE needs **4 small apps + 3 medium** (approval, duplicates, revaluation, BU on automatic entries; reports, back-dating, IFRS), plus per-tenant operations. Odoo's extra work is therefore about 2 small + 2 medium, or **roughly 4–8 developer-weeks**. At the budget's senior-developer rate (40m UZS for about 13 weeks, ≈3.1m per week), that is about **12–25m UZS, or 13–28% of a 90m budget**, spent before any pilot work.

## 6. Licensing (re-checked against the PoC stack)

| | ERPNext stack | Odoo CE + OCA stack (as used) |
|---|---|---|
| Core | Frappe **MIT**, ERPNext **GPLv3** | Odoo CE **LGPLv3** |
| Required add-ons | none | **AGPL-3**: account_financial_report, account_reconcile_oca, account_asset_management, mis_builder, auditlog, account_statement_import_sheet_file, report_xlsx. LGPL-3: account_statement_import_file, account_statement_base. |
| SaaS | No source obligation (GPL ≠ AGPL) | **AGPL network clause:** SaaS users of the AGPL modules (and of modifications to them) are entitled to the source |
| On-prem sale | 2B apps that import ERPNext are most likely GPL, with source to the customer | Proprietary 2B modules are arguably possible under the LGPL core, but they run alongside AGPL modules → the boundary is legally untested |
| Brand | "ERPNext" trademark: don't use it in the product name; 2B branding is OK | "Odoo" trademark: same |

Legal review (D2) is still required. My reading: **neither stack allows a fully closed product.** The practical difference is now small, and it is not a reason to choose Odoo.

## 7. Scoring (rubric from the PoC plan)

| Criterion | Weight | ERPNext | Odoo | Basis |
|---|---|---|---|---|
| Accounting & reporting (S1–S5, S8, S9, IFRS) | 30% | **4** | 3 | ERPNext: revaluation, BU P&L, IFRS book native; no UZ chart. Odoo: UZ chart ✅; revaluation manual, BU leakage, IFRS by convention |
| Manufacturing & inventory (S6, S7) | 15% | 3.5 | 3 | ERPNext: joint cost wrong (fixable); stock dating ✅. Odoo: joint cost ✅; stock dating ❌; silent unit mismatch |
| Licensing & commercial freedom | 15% | 3 | 3 | GPLv3 vs LGPL + mandatory AGPL modules |
| Extensibility & upgrade safety | 10% | **4** | 3 | Both extend cleanly without core changes. Odoo CE upgrades depend on OCA porting (20.0 not ready) and OpenUpgrade |
| Multi-tenancy, security, audit (S11, S12) | 10% | **4** | 3 | ERPNext: DB user per tenant, encrypted backups, config-only controls. Odoo: shared DB role, custom approval, reset-to-draft by default |
| TCO (gap effort + ops) | 10% | **4** | 3 | §5; Odoo is lighter to run but needs ~4–8 extra developer-weeks |
| UX, mobile, i18n | 5% | 3.5 | **4** | Both modern; Odoo snappier in the PoC; translations similar |
| Ecosystem & talent in UZ | 5% | 3 | **4** | Desk assessment only; Odoo has more partners and developers. Not verified locally |
| **Weighted total** | | **3.70** | **3.10** | |

Sensitivity: Odoo would only come out ahead if licensing were scored 5 vs 2 **and** the gap work were ignored. Neither is supported by the evidence.

## 8. Recommendation

**Approve ERPNext v16 + Frappe as the 2B foundation (ADR-0001), with these additions:**
1. Phase 2 must include `twob_uz` (chart template from the NAS chart, which can be modelled on Odoo's LGPL `l10n_uz` data, taxes 12%, UZS symbol, glossary), `twob_factory` joint-cost allocation, and a 2B ОСВ/account card/шахматка report set.
2. Lock down permissions **before** any pilot: role rights must match every workflow (S11 run-1 finding). An automated permission test suite runs in CI.
3. Validate every BOM unit of measure and costing input in the migration checklist.
4. Get the legal opinion on the GPL (D2) before any on-premise sale. SaaS for the pilots is unaffected.

**What would change this:** the legal opinion making the GPL unworkable for the business model; or the pilots needing many Odoo-only features (none found). An OCA port of tier validation, revaluation and back-dating for Odoo 20 would narrow the gap but would not close the database-role and IFRS gaps.

## 9. Limitations of this PoC (honest list)

- Synthetic data only (by design). No real 1C exports were used.
- One person-agent wrote both PoCs. Run-1 mistakes were found and fixed on both platforms: the ERPNext approval bypass and BU attribution, and the Odoo unit of measure and probe reversal. All are logged.
- Not executed: toll manufacturing, electricity-meter cost allocation, payroll, load testing, mobile apps.
- The UX score is based on screenshots and API work, not on user testing with the pilots' accountants.
- Talent and ecosystem in Uzbekistan were not verified locally.

## 10. Housekeeping

- PoC stacks still running locally: `twob-erpnext` (8090) and `twob-odoo` (8091). Your existing project containers were not touched.
- Odoo databases: `odoo1` (run 1), `odoo2` (run 2), `odoo2r` (restored copy + IFRS probe). ERPNext sites: `t1`, `poc2`, `poc2r` (+ IFRS probe).
- New Docker image pulled for screenshots: `mcr.microsoft.com/playwright/python:v1.55.0-noble`. It can be removed when no longer needed (needs your OK, per the no-deletion rule).
