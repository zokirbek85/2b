# Security baseline audit, G40–G55

Date: 2026-12-18. Order of the Product Owner: "Security Baseline Audit (G40–G55)", **audit only**. Scope: local development only. No code, test, audit entry or register status was changed. No A4 right was opened. Nothing was pushed, merged or deployed.

Evidence: [`evidence/sprint-1.3/security-baseline/`](../../evidence/sprint-1.3/security-baseline/).

> **Follow-up (2026-12-18).** G40–G42, G48, G54 and G55 were accepted as ACCEPTED / CLOSED — DEV ONLY (D39). Finding N1 was implemented ([n1-account-lifecycle.md](n1-account-lifecycle.md), D38) and accepted by the PO as ACCEPTED / CLOSED — DEV ONLY (D40; commits `2214761` (code), `e5aa9f9` (tests), `76d2c4e` (evidence), `ad5908a` (docs)). N2 stays open. The audit text below is unchanged.

## 1. Executive summary

**DEV security baseline: checked.** All the protections of G40–G55 work on a new clean site, together and one after another:

- Right after installation, and after `migrate` run twice, the controls were all in place. Administrator was refused on the web, the audit triggers existed, the audit chain was intact, live messages were protected, and there was no policy drift.
- The full regression passed without a failure: 855 HTTP tests passed, 23 skipped, 0 failed; 154 bench tests passed (1 skipped) plus 95 more.
- 39 attack attempts beyond the regression, in the 12 scenarios of the order, gave nothing (section 3.4).

**Two new findings, no critical one:**

- **N1 (Medium).** One 2B System Administrator can disable and enable any account alone, also the other System Administrator. Enabling brings back the old roles without a second person. Both steps are recorded only in Frappe's change history, not in the hash-chained 2B audit trail.
- **N2 (Low, functional).** Nobody can create an API key for a 2B account, so integrations and the planned 2B AI service have no supported way to sign in by key.

**Readiness:**

| Status | Result |
|---|---|
| 1. DEV security baseline | **Checked.** Green on a clean site; findings N1 and N2 |
| 2. Pilot readiness | **Not ready.** Section 5: A4 rights are closed, decisions D2, D4, D8, D26, D29, D30 are open, the G54 and G55 acceptance is pending, outgoing mail is missing, and gaps marked "before pilot" are open |
| 3. Production readiness | **Not ready.** In addition: separate database accounts, an off-host audit vault with alerts, TLS, a secret store, retention, and `twob_admin_web_access = deny` |

Green tests do not make the platform pilot-ready or production-ready.

## 2. Status matrix G40–G55

"Register" is the status in [security-gaps.md](security-gaps.md) and [decision-register.md](../decision-register.md). "Tests" are the files of the full regression of this audit, all green. "Mutation" is the earlier evidence of removing each rule on its own.

| G-ID | Register | Code | Tests (this audit) | Mutation (earlier evidence) | Integration (this audit) | Remaining risk | Recommendation |
|---|---|---|---|---|---|---|---|
| G40 company scope of the audit history | Closed in dev 2026-12-14, tested. **No explicit PO acceptance in the register** | `company_scope.py` | `test_company_isolation` 32/32, bench `test_company_scope` | 21 of 21 after one test was added | Scenarios 1 and 7: no leak through 22 interfaces | — | Record a formal PO acceptance |
| G41 standard ERPNext roles | as G40 | `access.py` | as G40, `test_security_controls` 18/18 | in the G40 file, all noticed | Scenario 5: standard roles refused; on the clean site no account outside the policy | Accounts made from the console with standard roles are reported, not refused (test data `*@c3.test` on test sites) | Formal PO acceptance |
| G42 company administrator | as G40 | `access.py` | as G40 | in the G40 file, all noticed | Scenario 3: a company administrator may not disable accounts | — | Formal PO acceptance |
| G43 history by document permission | ACCEPTED / CLOSED — DEV ONLY (2026-12-16) | `company_scope.py` | `test_change_history` 75/75 | 4 not noticed at first, tests added, then noticed | Scenario 7: Version refused, approval log empty for another company | Field-level history shows hidden fields of a readable document (no amounts) | Keep in mind for the pilot data |
| G44 global permission bypass | ACCEPTED / CLOSED (2026-12-15) | `policy_guard.py`, `policy_drift.py` | `test_policy_guard` 81/81, bench 18 | 56 of 56 | Scenario 9: Server Script and Query Report refused for the 2B System Administrator | Console and database are outside the application (G33) | — |
| G45 account takeover | Accepted and closed 2026-12-15 (D31) | `credentials.py` | `test_account_takeover` 55/55, bench `test_credentials` 11 | 4 not noticed at first, all noticed in the second file | Scenario 12: no API key can be made for another person, not even from the console. Also the cause of N2 | Mailbox of an administrator; server root (section 6) | Solve N2 by decision, not by loosening G45 |
| G46 people visibility | ACCEPTED / CLOSED — DEV ONLY (2026-12-16) | `company_scope.py`, `hooks.py` | `test_people_visibility` 319/319, bench 19 | 3 not noticed at first, then noticed | Scenario 1: search, mentions and timeline give nothing for another company | System Administrators without a company limit see all accounts; addresses in `owner` / `modified_by` | Decision before a shared pilot site (section 6) |
| G47 install with standard roles | ACCEPTED / CLOSED — DEV ONLY (2026-12-16) | `setup/` | bench `test_new_site` | 29 of 29 (G51/G49/G47 file) | Clean site: the install check passed; `dev.admin@example.com` on dev is disabled | — | — |
| G48 order of the audit chain | Closed in dev 2026-12-15, tested. **No separate PO acceptance found**; part of the mandatory regression since 2026-12-15 | `audit.py` | bench `test_chain_order_does_not_depend_on_the_clock`, `test_parallel_refusals_do_not_damage_the_audit_chain` | in the G45 file ("log order by clock", noticed) | Chain intact after the full run (4,443 entries) and after the probes (4,456) | — | Formal PO acceptance |
| G49 warehouse limits | ACCEPTED / CLOSED — DEV ONLY (2026-12-16) | `access.py`, settings | `test_new_company`, `test_stock_assets_accounts` 14/14 | noticed | Scenario 11: another company's warehouse, an unknown name, other spelling and a self-made limit were all refused | — | — |
| G50 Administrator on the web, setup wizard | ACCEPTED / CLOSED (2026-12-15) | `access.py` | `test_admin_takeover` 31/31, bench 14 | 56 of 56 (G50/G44 file) | Clean site without the setting: Administrator was refused at sign-in in all three checks | On sites with `allow`, Administrator can read all data through System Console (SELECT) | Production: `deny` |
| G51 approval policy fail-closed | ACCEPTED / CLOSED — DEV ONLY (2026-12-16) | `approvals/engine.py` | `test_new_company` 10/10, `test_approvals` 35/35 | noticed | Scenario 10: rule disabled while a 900 million payment was pending → approving and submitting were both refused | A narrow rule opens its document type (documented) | — |
| G52 HTML in an approval comment | Closed, accepted 2026-12-15 | `audit.py` | bench `test_html_in_a_comment_does_not_break_the_audit_chain` | in the G50/G44 file | — | — | — |
| G53 approval requests | ACCEPTED / CLOSED — DEV ONLY (2026-12-16) | `company_scope.py` | `test_change_history` (requests) | noticed (G43 file) | Scenario 4: no request of another company is visible | — | — |
| G54 live messages fail-closed | **IMPLEMENTED / TESTED — AWAITING PO ACCEPTANCE** | `realtime/`, `live.py` | `test_live_messages` 23/23, `test_live_fail_closed` 9/9, bench `test_live` 9 | 49 of 50, no. 30 proven as second layer | Scenarios 2 and 12: role or company taken away, or account disabled, ends the messages (tests) | A stopped service sends nothing (availability); one intermittent failure on an older site, cause not proven | PO acceptance |
| G55 audit trail immutable | **IMPLEMENTED / TESTED — AWAITING PO ACCEPTANCE** | `audit.py`, `twob_approval_log.json` | `test_audit_immutability` 9/9, bench 7 | 18 of 18 after extension; 7 and 8 repeated on the present code | Scenario 8 (tests) and 9: the 2B System Administrator cannot reach SQL; triggers unchanged after all attempts | Database owner, TRUNCATE, restore only from the runbook copy, 18 old damaged entries on dev | PO acceptance; separate DB account (section 6) |

## 3. Test results

### 3.1 Clean site

A new site, `audit-run1.localhost`, was created with the PO's approval of 2026-12-18. It has its own database and its own database user. Like all earlier test sites it lives in the shared `twob-dev_sites` volume and on the one MariaDB server. No site has a volume of its own. `dev.localhost` was not touched.

Unlike earlier test sites, it got `twob_admin_web_access` only after the three checks below (`clean-site-install-migrate.txt`).

| Check | Right after install | After migrate 1 | After migrate 2 |
|---|---|---|---|
| Administrator sign-in over the web | refused ("Administrator web/API access is disabled on this site") | refused | refused |
| Audit triggers | both in place | both | both |
| Audit chain | 62 entries, 0 problems | 63, 0 | 64, 0 |
| Live messages | in force | in force | in force |
| Policy drift / accounts outside the policy | 0 / none | 0 / none | 0 / none |
| Server Script, Client Script, Webhook | 0 / 0 / 0 | same | same |
| Readiness (expected on an empty site) | Setup Wizard not finished; 0 System Administrators; no outgoing mail | same | same |

Each `migrate` adds one entry to the chain; no old entry changes.

### 3.2 Full regression on the clean site (tests unchanged)

`full-regression.log`, code `b0f4dda`, tests `4eff961`.

| Suite | Passed | Failed | Skipped |
|---|---|---|---|
| bench `twob_core` | 154 | 0 | 1 |
| bench `twob_uz` | 95 | 0 | 0 |
| HTTP (pytest `tests/`) | 855 | 0 | 23 |
| Audit chain after the run | 4,443 entries, 0 problems | | |

**Skipped tests, not counted as passed:**
- 22 A6 tests: they need `TWOB_A6=1`, because they change the dev database audit for a short time.
- 1 payroll scale test: a performance measurement.
- 1 bench test: skipped as in every earlier full run.

Per file: see the end of `full-regression.log`. All security files passed in full: G40–G42 32, G43/G53 75, G44 81, G45 55, G46 319, G50 31, G51 10, G54 23 + 9, G55 9.

### 3.3 Earlier evidence per gap (not repeated in this audit)

| G | Weakness proven on old code | Rule removals | Earlier clean-site runs |
|---|---|---|---|
| G40–G42 | `g40-g42-before-fix-FAILED.log` | `g40-g42-mutation-check.txt` | `g40-g42-full-run1/2.log` |
| G43, G53 | `g43-before-fix-FAILED.log` | `g43-mutation-check.txt` | `g43-full-run1/2.log`, `g43-migrate-check.txt` |
| G44, G50, G52 | `g50-g44-before-fix-FAILED.log` | `g50-g44-mutation-check.txt` | `g50-g44-full-run1/2.log` |
| G45, G48 | `g45-before-fix-FAILED.log`, `g45-chain-order-before-fix-FAILED.log` | `g45-mutation-check-1/2.txt` | `g45-full-run1/2.log`, `g45-acceptance-run1/2.log` |
| G46 | `g46-before-fix-FAILED.log` | `g46-mutation-check.txt` | `g46-full-run1/3.log` (run 2 failed, documented) |
| G47, G49, G51 | `g51-g49-g47-before-fix-FAILED.log` | `g51-g49-g47-mutation-check.txt` | `g51-g49-g47-full-run1/2.log`, `-install-check.txt` |
| G54 | `g54-before-fix-FAILED.log`, `g54b-before-fix-FAILED.log` | `g54-mutation-check.txt`, `g54b-mutation-check.txt` | `g54-full-run4/6.log` (run 5: 1 error, cause proven) |
| G55 | `g55-before-fix-FAILED.log` | `g55-mutation-check.txt` | `g55-full-run8/9.log` (runs 1, 3–7 one failure each, documented) |

In every rule-removal file, the rules that were not noticed at first got a test and were noticed when repeated.

### 3.4 Attack scenarios of the order

Scripts and output: `probes.py`, `probes2.py`, `probes-part1.txt`, `probes-part2.txt`. The probes ran on `audit-run1` after the regression, as real test users over HTTP.

| # | Scenario | Result | Evidence |
|---|---|---|---|
| 1 | User of company 1 tries a payment of company 2 | **Safe.** REST, `client.get`, `get_value`, lists, count, group count, `search_link`, search widget, global search, form load, timeline, comments, files, three print and PDF paths, CSV export and report: all refused or empty | probes part 1; `test_company_isolation`, `test_people_visibility` |
| 2 | Permission taken away while the websocket stays open | **Safe.** Messages end at once | `test_a_company_taken_away_ends_the_messages`, `test_a_role_taken_away_ends_the_messages` |
| 3 | Administrator changes the rights of another | **Safe for roles and passwords**: Administrator is refused on the web in production configuration; direct role changes are refused for everyone; passwords and keys are set by their owner only. **Finding N1** for disabling and enabling | `test_security_controls`, `test_account_takeover`, probes part 2 |
| 4 | Confidential data through approval requests | **Safe** | probes part 1; `test_an_approval_request_does_not_tell_the_amount_of_a_closed_document` |
| 5 | Bypass through a standard ERPNext role | **Safe.** Refused for 2B users; none on the clean site | `test_standard_roles_are_refused_for_a_user_without_2b_roles` |
| 6 | Background job against company isolation | **Safe.** Arbitrary enqueue refused; `run_doc_method` refused by the approval rule; prepared reports (6 financial and stock reports) refused for the 2B Accountant, who has no right to them. Live messages from jobs follow the same rule (test) | probes part 1 and 2; `test_background_jobs_follow_the_same_rule` |
| 7 | Closed document through the audit history | **Safe** | probes part 1; `test_change_history` |
| 8 | Rename to rewrite the audit history | **Safe** | `test_audit_immutability` |
| 9 | Remove the audit triggers as administrator | **Safe in the application.** The 2B System Administrator is refused System Console (SQL and Python), Server Script and Query Report. Administrator, on a site with `allow`, gets read-only SQL that refuses DDL. Triggers present after all attempts. **The database owner and server root can still remove them** (section 6) | probes part 1 |
| 10 | Post when the approval rule is missing | **Safe.** Also when the rule is disabled while a request is pending: approval and submission are both refused; no ledger rows | probes part 2; `test_new_company` |
| 11 | Warehouse limit with an empty or wrong value | **Safe.** Another company's warehouse, an unknown name, other spelling and a self-made limit were all refused; an empty list allows nothing | probes part 1; `test_stock_operations_are_limited_from_the_installation_on` |
| 12 | Disabled user, old session, key or websocket | **Safe.** Old session expired; an existing API key was refused (401); new sign-in refused; websocket gets nothing (test) | probes part 1 and 2; `test_an_ended_account_receives_nothing` |

**Parallel requests** are covered by the regression:
- `test_parallel_requests_do_not_mix_readers`
- `test_parallel_requests_do_not_mix_people`
- `test_parallel_changes_do_not_mix`
- `test_parallel_refusals_do_not_damage_the_audit_chain`
- `test_parallel_and_repeated_decisions`
- `test_parallel_renaming_and_audit_events`

**Deliberate changes on the throw-away site `audit-run1`:**
- 2 draft payments were created;
- the accounts `accountant2` and `sales` were disabled, and `accountant2` was enabled again;
- `sysadmin2` was disabled and enabled again;
- one API key was written for `sales`;
- one rule was enabled and then disabled by two persons.

## 4. New findings

### N1: one System Administrator disables and enables accounts alone (Medium)

- **Cause.** `enabled` on the User document is not part of the dual control of access changes. G45 protects sign-in data; G41/G42 protect roles and user permissions. Disabling and enabling are a third way that neither covers.
- **Reproduction** (probes part 2):
  1. `sysadmin` sets `enabled` of `accountant2` back to 1. The account works again with its old role `2B Accountant`.
  2. `sysadmin` disables `sysadmin2` and enables it again.
  3. Company administrators and business roles are refused.
  4. The changes appear only in Frappe's change history (`Version`), with no entry in the hash-chained 2B audit trail.
- **Business impact:**
  - A dismissed person's account can be brought back by one person, with all its rights. This is against the maker-checker rule for access (D12, D13).
  - Disabling the other administrators stops all access changes and the normal recovery (an availability risk). It gives no extra rights.
- **Recommendation:**
  - Enabling an account goes through the access change process (request by one administrator, approval by another).
  - Disabling stays immediate, because it reduces risk, but is written to the 2B audit trail.
  - Disabling the last other System Administrator is refused.
  - **This needs a PO decision.** It was not implemented.

### N2: no API key can be created for a 2B account (Low, functional)

- **Cause.**
  - Frappe's `generate_keys` is limited to System Manager, which no 2B account has.
  - G45 allows only the owner to set a key, and refuses every other person, Administrator in the console too (probes part 2).
- **Reproduction:**
  - `accountant2` asks for its own keys → PermissionError.
  - `generate_keys` for `sales` from the console → "Only sales@policy.test can change the sign-in data".
- **Business impact:**
  - Integrations (bank, e-invoice operators, 1C exchange) and the planned 2B AI service ([overview.md](../architecture/overview.md): "scoped API keys") have no supported way to sign in by key.
  - The only way left is a password session of an integration user.
  - This is not a security weakness. It is fail-closed.
- **Recommendation:** a controlled key procedure, before the first integration of a pilot. The owner requests the key and a second administrator approves it. The key is shown once and recorded in the trail. **PO decision.**

### Observations (no new gap)

- `twob-erpnext-queue-*`, the old PoC containers, keep restarting. They were not touched (order: PoC stays).
- The test sites carry the C3 test accounts (`*@c3.test`) with standard ERPNext roles; readiness reports them. These are test data and not on a clean site before the tests.

## 5. Pilot and production blockers

| Blocker | Pilot | Production | Source |
|---|---|---|---|
| G54 and G55 not yet accepted by the PO | yes | yes | D36, D37 |
| A4 rights for the 37 financial document types are not active | yes | yes | D28 |
| D2 GPL legal opinion (distribution) | yes | yes | decision register |
| D4 large-taxpayer status, IFRS | yes | yes | decision register |
| D8 off-host audit vault, its cost | yes (G24, G35, G38 "before pilot") | yes | A6 |
| D26 accounting choices of the chart, D29 period closing, D30 bank accounts | yes | yes | decision register |
| VAT rounding provisional (D25) | yes, for real e-invoices | yes | D25 |
| Outgoing mail; without it there is no account recovery | yes | yes | G45, readiness |
| Each pilot account new or recovered, at least 3 System Administrators | yes | yes | G45 |
| N1 enabling an account by one person | yes (recommended) | yes | this audit |
| `twob_admin_web_access = deny` | yes | yes | G50 |
| Database account of the application without TRIGGER / DROP rights; database owner separate | recommended | yes | G55 |
| Restore only from the runbook copy; restore drill | yes | yes | G55, runbook |
| `log_bin_trust_function_creators=1` where binary logging is on | — | yes | G55 |
| G21 console bootstrap, G39 amount limit | yes | yes | security-gaps |
| G22 statutory payroll, if payroll is in the pilot | if in scope | yes | security-gaps |
| TLS (web and DB), secret store, retention, alert delivery | — | yes | A6, G37, G38 |
| Load of the live message check on pilot hardware | measure | yes | G54 |

## 6. High-risk limits

| Limit | Risk | Attack possibility | Existing protection | Remaining risk | Pilot impact | Next decision |
|---|---|---|---|---|---|---|
| Database owner can drop the triggers | High | Whoever has the application's DB password (site config) or root | Daily check writes "Audit Trail Damaged"; readiness "not ready"; A5 records DDL | Entries can be changed between drop and next check; the chain shows it, the trail does not stop it | High: the app user is the owner on dev | Separate DB accounts (owner vs. application), before pilot |
| TRUNCATE / DROP of the log | High | Same rights as above | Chain heads in the A6 vault (local only) | Removing the newest entries is not visible in the chain itself | High without the off-host vault | D8 |
| Server console and DB root | High | Operator with shell or root | A5 database audit, D18 emergency window with entries | Root can switch off audit (G35, detected only by the A6 heartbeat) | High | Access policy for operators, D8 |
| Backup / restore | Medium | Mistake of an operator | Runbook: restore only from the copy without DEFINER | Backup as it is leaves a broken site; restore resets EVENT rights (G36) | Medium | Restore drill on pilot hardware |
| Websocket service stops | Low (confidentiality) / Medium (availability) | Crash or misconfiguration | Fail-closed; health check; not ready; Error Log every 10 min | Users see no live updates until restart | Low | Alert delivery |
| External log shipping and signing key | High | Host root steals the shipper certificate or the signer key | Unknown nonces, conflicts and gaps raise alerts (A6) | Everything on one machine; alerts reach nobody (G38) | High | D8: separate host, key outside the host |
| G46: System Administrators see all accounts | Low–Medium | System Administrator of a shared site | Decision 6 of D32 | Names and addresses of all companies' staff | Only if unrelated companies share a site | PO: one site per pilot, or limit administrators |
| Field-level history | Low | Reader of a document | Passwords and secrets stored as `*****` | Fields hidden by level in the form are visible in the history (User, one checkbox) | Low | Review with pilot data |
| 18 damaged entries in the dev chain | Low (dev only) | — | Never repaired by order; reported every day | The dev chain is never "ok" again | None: a pilot starts on a new site | None; keep as evidence |
| Vault, TLS, retention, alerting | High for production | — | Local A6 prototype | No production setup | — | D8 and production plan |

## 7. Next work

| Priority | Work |
|---|---|
| **P0** critical | None found. No open way to read another company's data, post without approval or change an audit entry from the application was found |
| **P1** before pilot | PO acceptance of G54 and G55; formal acceptance of G40–G42 and G48; N1; outgoing mail; separate DB accounts; off-host vault and alert delivery (D8, G24, G35, G38); A4 rights (separate approval); D2, D4, D26, D29, D30; restore drill; new pilot site with new accounts and 3 System Administrators; `deny` |
| **P2** before production | TLS, secret store, retention, monitoring; G37; binlog setting; load test of live messages; regular rule-removal runs in CI; N2 key procedure if an integration needs it earlier |
| **P3** later | One site per company or limited System Administrators (G46); field-level history; the old PoC containers |

## 8. Decisions for the Product Owner

1. Accept or reject G54 and G55 (D36, D37).
2. Record the acceptance of G40–G42 and G48. The register calls them closed and tested, but has no explicit acceptance.
3. N1: approve the recommendation (enabling under maker-checker, disabling logged, last administrator protected), or decide otherwise.
4. N2: whether and when a key procedure is built, before the first integration.
5. Separate database owner and application account before the pilot (operations).
6. D8: off-host audit vault and alert delivery.
7. Whether unrelated companies may share one site (G46, G54 load).
8. Removing the throw-away test sites: g46-run1..3, g50-test, g54-run4..6, g55-run1..9, and audit-run1 from this audit. Each needs a separate word of the PO.
