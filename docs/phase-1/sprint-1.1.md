# Sprint 1.1 report — Phase 1 Foundation (2026-12-10)

Branch: `phase-1/foundation` (local only; no remote, no push). Dev stack: `twob-dev` on 127.0.0.1:8092.

## Delivered and verified

| Item | Result | Evidence |
|---|---|---|
| Repo layout | `apps/` (2B Frappe apps), `deploy/dev/` (image + compose), `tests/` (API tests), `scripts/test.sh`, `evidence/` | this commit |
| 2B dev image | `twob/erpnext-dev:16.62.0` = pinned `frappe/erpnext:v16.62.0` + `twob_core` + `twob_uz` (editable). Builds in ~5 s; site with all apps in 34 s. Framework untouched. | `deploy/dev/` |
| `twob_core`: approval invariant (C3) | Guard on `before_submit` and `on_submit` for every doctype under a workflow: submit only through a permitted transition by an allowed role, no self-approval where the workflow forbids it. **10/10 tests pass on 2B. The same 10 tests on plain ERPNext: 6 fail** (pending invoice posted via `frappe.client.submit` and via REST `docstatus=1`, integration user posts, draft skips approval, manager self-approves by direct submit, a *rejected* invoice can be posted). Root cause in Frappe: `set_workflow_state_on_action` moves a directly submitted document to the first submitted state without a transition check. | `evidence/c3/approval-invariant.txt` |
| `twob_core`: permission matrix harness (C3) | 15 financial doctypes × 9 roles × 7 permission types compared with a reviewed policy file; hard invariants (auditor read-only, non-finance roles cannot post ledger documents, nobody edits GL rows) pass on ERPNext defaults. | `tests/c3/test_permission_matrix.py`; snapshot `apps/twob_core/twob_core/permission_policy/financial_matrix.snapshot.json` |
| `twob_uz`: UZS (V5) | UZS record fixed (symbol "so'm" on the right, "# ###,##", tiyin, 0.01); Uzbek-tenant number format applied at install / setup wizard / patch; Uzbek cardinal numbers; amount in words stored on documents in **uz / ru / en** (`1 234 567,50` → "Bir million ikki yuz o'ttiz to'rt ming besh yuz oltmish yetti so'm 50 tiyin" / "Один миллион … сум 50 тийин"); uz/ru translations for currency names. | `evidence/test-run-sprint-1.1.txt` (4 in-bench + 4 API tests) |
| Licensing hygiene | 2B apps marked **license pending D2** ("not for distribution") instead of the generator's GPL default: choosing a license is your decision. | `apps/*/license.txt` |

Full run: `scripts/test.sh` → 4 in-bench tests OK, 36 API tests passed, 1 skipped (policy awaiting review).

## Needs your decision / review

1. **Permission policy (C3).** The matrix snapshot is ERPNext's default. Before I make it the enforced policy, the PO and the chief accountant should confirm or change these defaults:
   - Accounts User may **create, edit and delete accounts** in the chart.
   - Accounts User may submit/cancel Journal Entries, Payment Entries and Purchase/Sales Invoices (approval workflows will restrict invoices; JEs and payments currently have none).
   - Stock User may submit/cancel Delivery Notes, Purchase Receipts and Stock Entries (these post to the ledger under perpetual inventory).
   - Only Accounts User (not Manager) has rights on Asset.
2. **Which documents get an approval workflow** (invoices above a threshold, payments, journal entries?). The guard enforces whatever workflows you approve.

## Known limits (open)

- Server-side formatting prints the currency symbol untranslated ("so'm" in Russian print-outs too) → solved in the 2B print/report engine (C2).
- Desk UI rendering of UZS not yet screenshot-verified.
- `twob_core` in-bench unit tests not yet written (API tests cover the guard).

## Environment notes

- Odoo PoC stack **stopped** (not removed) to free memory; restart with `docker compose -p twob-odoo start` in `poc/odoo`. All PoC evidence is preserved.
- Dev stack sites: `dev.localhost` (ERPNext + 2B apps), `vanilla.localhost` (ERPNext only, C3 control).
- Your asptex, gold_ai and kip_tarozi containers were not touched.
