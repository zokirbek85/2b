# Sprint 1.1 report — Phase 1 Foundation (2026-12-10, updated 2026-12-11)

Branch: `phase-1/foundation` (local only; no remote, no push). Dev stack: `twob-dev` on 127.0.0.1:8092.

## Delivered and verified

| Item | Result | Evidence |
|---|---|---|
| Repo layout | `apps/` (2B Frappe apps), `deploy/dev/` (image + compose), `tests/` (API tests), `scripts/test.sh`, `evidence/` | this commit |
| 2B dev image | `twob/erpnext-dev:16.62.0` = pinned `frappe/erpnext:v16.62.0` + `twob_core` + `twob_uz` (editable). Builds in ~5 s; site with all apps in 34 s. Framework untouched. | `deploy/dev/` |
| `twob_core`: approval invariant (C3) | Guard on `before_submit` and `on_submit` for every doctype under a workflow: submit only through a permitted transition by an allowed role, no self-approval where the workflow forbids it. **10/10 tests pass on 2B. The same 10 tests on plain ERPNext: 6 fail** (pending invoice posted via `frappe.client.submit` and via REST `docstatus=1`, integration user posts, draft skips approval, manager self-approves by direct submit, a *rejected* invoice can be posted). Root cause in Frappe: `set_workflow_state_on_action` moves a directly submitted document to the first submitted state without a transition check. | `evidence/c3/approval-invariant.txt` |
| `twob_core`: permission matrix harness (C3) | *Superseded on 2026-12-11 by the enforced 2B policy (part 2 below).* The ERPNext default matrix is kept for reference. | `apps/twob_core/twob_core/permission_policy/erpnext_defaults.snapshot.json` |
| `twob_uz`: UZS (V5) | UZS record fixed (symbol "so'm" on the right, "# ###,##", tiyin, 0.01); Uzbek-tenant number format applied at install / setup wizard / patch; Uzbek cardinal numbers; amount in words stored on documents in **uz / ru / en** (`1 234 567,50` → "Bir million ikki yuz o'ttiz to'rt ming besh yuz oltmish yetti so'm 50 tiyin" / "Один миллион … сум 50 тийин"); uz/ru translations for currency names. | `evidence/test-run-sprint-1.1.txt` (4 in-bench + 4 API tests) |
| Licensing hygiene | 2B apps marked **license pending D2** ("not for distribution") instead of the generator's GPL default: choosing a license is your decision. | `apps/*/license.txt` |

Full run: `scripts/test.sh` → 4 in-bench tests OK, 36 API tests passed, 1 skipped (policy awaiting review).

## Part 2 (2026-12-11): Approval & Permission Policy — implemented

The PO answered the open policy questions with "Approval & Permission Policy: Final Decisions" (D12). Implemented in `twob_core`, tested at every entry point:

| Deliverable | Where |
|---|---|
| 1. Final permission matrix (14 roles × 34 document types × C/R/W/S/X/D/E + approval authority) | [security/permission-matrix.md](../security/permission-matrix.md), source `apps/twob_core/twob_core/permission_policy/policy.json` |
| 2. Approval workflow architecture | [architecture/approval-engine.md](../architecture/approval-engine.md) |
| 3. Configurable approval settings interface | Desk: **TwoB Approval Rule**, **TwoB Security Settings**, User Permission, report **TwoB Pending Approvals**, approval panel on each governed form (architecture doc §7) |
| 4. Automated test report | [sprint-1.1-test-report.md](sprint-1.1-test-report.md); raw: `evidence/sprint-1.1/policy-test-run.txt` — **102 passed, 0 failed** |
| 5. Remaining security gaps | [security/security-gaps.md](../security/security-gaps.md) (G1–G16) |
| 6. Updated technical documentation | this file, validation plan, architecture overview, roadmap, dev README |
| 7. Updated decision and risk registers | D12, D13 in the decision register; R16 updated, R22–R26 in the risk register |

Acceptance: the permission matrix is applied on every migrate and compared with the policy file by a test; approval rules are enforced in document hooks, so every entry point is covered (UI, REST, RPC, bulk, background worker, Administrator); the bypass scenarios in the policy are automated and blocked. Exception: **payroll approval cannot be enforced until Frappe HR is installed** (gap G1).

### For your confirmation (D13: implementation choices I made)

1. Final approval **posts automatically** (configurable per rule). The posting runs as the requester, so an approval gives nobody rights they did not already have.
2. When several rules match, the **strictest** applies (priority, then number of levels). Rules are not merged.
3. A **rejected** document stays blocked even if edited below every threshold, which prevents invoice splitting. A new document must be created.
4. `Administrator` can **never approve**, and cannot post governed documents without approval.
5. A user with a 2B role **cannot also hold** a standard ERPNext role.
6. Open question (G9): should **cancellation** of posted documents also need approval? It is currently limited to senior roles and fully logged.

## Known limits (open)

- Server-side formatting prints the currency symbol untranslated ("so'm" in Russian print-outs too) → solved in the 2B print/report engine (C2).
- Desk UI rendering of UZS not yet screenshot-verified.
- Security gaps after part 2: [security/security-gaps.md](../security/security-gaps.md).

## Environment notes

- Odoo PoC stack **stopped** (not removed) to free memory; restart with `docker compose -p twob-odoo start` in `poc/odoo`. All PoC evidence is preserved.
- Dev stack sites: `dev.localhost` (ERPNext + 2B apps), `vanilla.localhost` (ERPNext only, C3 control).
- Your asptex, gold_ai and kip_tarozi containers were not touched.
