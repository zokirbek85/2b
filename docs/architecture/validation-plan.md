# 2B — Foundation Validation Plan (ADR-0001 conditions and validations)

The foundation may be called **production-ready** only when every row below is ✅, each with dated evidence. Status values: ⏳ planned · 🔧 in progress · ✅ passed · ❌ failed (with finding).

## Mandatory conditions

| ID | Item | Test | Pass criterion | Evidence location | Status |
|---|---|---|---|---|---|
| C1 | Ginning joint-cost allocation | Oracle regression: 10,000 kg raw cotton (80m) + 4m processing → fiber, seed, linter, waste by value ratio; plus multi-run and partial-quantity cases | Each output within ±1 UZS of the oracle; total exactly equals inputs + processing; GL balanced; cancel reverses | `apps/twob_factory/.../tests/`, `evidence/c1/` | ⏳ |
| C2 | ОСВ, account card, шахматка | Same scenario ledger as the PoC; compare with the oracle `expected_tb()`; framework/book switch (NAS vs IFRS book) | Opening/turnover/closing exact to the tiyin; Dt=Kt totals; reversal pairs excluded from turnover; card running balance = ОСВ closing; шахматка totals = turnover | `apps/twob_uz/.../tests/`, `evidence/c2/` | ⏳ |
| C3 | Permission matrix | Every role × every financial doctype × {read, create, write, submit, cancel, delete} × {UI API, REST, RPC}; approval-pending invariant | Matrix matches the approved policy file; **no submit while approval is pending** unless the workflow transition allows it; CI fails on drift | `tests/c3/`, `tests/policy/`, `twob_core/tests/`, `evidence/sprint-1.1/` | ✅ **Implemented to the PO policy (D12), 2026-12-11.** 14 2B roles, explicit least-privilege matrix enforced and compared by test; universal approval engine with configurable rules; 94 API + 8 in-bench tests pass, including all bypass paths (REST, RPC, bulk, Desk submit, background worker, Administrator). Open: payroll (needs Frappe HR, gap G1), rule/role four-eyes (G2/G3). See [security gaps](../security/security-gaps.md). |

## Validations before production

| ID | Item | Test | Pass criterion | Status |
|---|---|---|---|---|
| V1 | Toll manufacturing (давальческое сырьё) | Inward toll: customer cotton received off-balance, processed, returned; service invoiced with VAT. Outward toll: our cotton processed by a third party | Customer-owned stock never valued on our balance; service revenue/VAT correct; material balance per contract | ⏳ |
| V2 | Electricity-meter cost allocation | Meter readings per business unit/workshop → monthly allocation of the electricity bill | Allocation equals readings × tariff; residual handled; BU P&L reflects it; re-run is idempotent | ⏳ |
| V3 | Payroll | Frappe HR salary structure with Uzbek components (PIT, social tax, INPS: rates confirmed by the accountant), one month for a sample of employees | Payslips, GL posting and statutory liabilities match an accountant-prepared calculation. Note: full UZ payroll go-live is a separately funded package (budget §5) | ⏳ |
| V4 | Performance and load | Generated data: 3 years × ~200k GL rows per tenant; 50 concurrent users mix; ОСВ for a year | p95 page < 1.5 s; ОСВ (1 year) < 10 s; no errors at 50 users; resource profile recorded | ⏳ |
| V5 | UZS currency formatting | UZS symbol, format, precision and words in uz/ru/en: UI, print, export | Symbol never "лв"; Uzbek number format; 2 decimals; amount-in-words correct in uz/ru/en | 🔧 **Data, format and words ✅** (`twob_uz`: 4 in-bench + 4 API tests, `evidence/test-run-sprint-1.1.txt`). Open: server-side print shows the symbol untranslated ("so'm" also in ru) → fixed in the C2 print/report engine; desk UI rendering not yet screenshot-verified. |
| V6 | Multi-tenant DB isolation | Repeat PoC S12 on the 2B image + DB-user privilege check per site + cross-site cookie/token tests in CI | Cross-tenant access denied at the app, API and DB layers | ⏳ |
| V7 | Backup and restore | Encrypted backup → restore to a new site → ОСВ checksum identical; restore drill documented | Identical checksum; RTO measured; key management documented | ⏳ |
| V8 | IFRS/NFRS workflows | Framework assignment by period; NFRS rule version effective 2027-01-01; IFRS book adjustments; reports per framework | Period reports use the correct rule version; IFRS book separation holds in all financial reports | ⏳ |

PoC results that pre-validate parts of this plan (S12 isolation, encrypted backup, IFRS finance book) count as **input**, not as passes. Each must be repeated on the 2B image.
