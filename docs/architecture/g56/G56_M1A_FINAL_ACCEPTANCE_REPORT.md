# G56 M1-A′: final acceptance validation

Date: 2026-12-23. Branch `phase-1/sprint-1.3`, HEAD `d10a4b4` plus the uncommitted M1-A′ files. Local DEV only.
Order: "G56 M1-A′ — Final Acceptance Validation".
Basis: [G56_M1A_IMPLEMENTATION_REPORT.md](G56_M1A_IMPLEMENTATION_REPORT.md). Evidence: [evidence/g56-m1a/](../../../evidence/g56-m1a/).

**This report does not accept M1-A′. That decision is the PO's.**

## 1. Summary

| Item | Result |
|---|---|
| 101 HTTP/browser failures of the first run | Classified one by one. **0 caused by M1-A′.** 99 come from a payroll test fixture that D18 refuses on this site, 2 from twob_ui not being installed |
| Full regression on the fully configured test site | **Clean.** In-bench 160 + 114 + 2 OK. HTTP/browser **940 passed, 0 failed, 0 errors**, 23 skipped (A6 and payroll measurement, opt-in only) |
| G56 integration tests (inside that run) | 21 of 21 PASS |
| Restore into a separate DB server | **FAILED.** Frappe's standard restore under another DB user stops at the first trigger (error 1227, DEFINER). No site is produced, so this fails closed. Probably affects the G55 triggers on every 2B site too. See §4, finding R-1 |
| Archive integrity | Protection gaps: none. `verify()` reports exactly the 6 known problems of the test 11 incident, and nothing new |
| Rows and seals lost by test 11 | **Content recovered and proven** from the DB audit log against the anchored seal hashes. **Not written back** |
| Other 23 sites | Unchanged since the last report. The earlier changes are confirmed and unchanged. No new change |
| Docker / scheduler | 2B dev scheduler stopped alone, safely. Other containers untouched |
| New finding | D18 refused the same payroll fixture today that it let through on 12-18 and 12-21. Cause not established (§3.3) |

## 2. Docker and scheduler (order §2)

- **Starting point:** the Mac had rebooted at about 14:12, so Docker Desktop and every container were off. I started Docker Desktop at 14:19.
- **Containers that came up by themselves:** those with restart policies came up as before, namely ASPTEX, gold_ai, kip_tarozi, twob-audit-*, the twob-erpnext PoC workers and scheduler, and the twob-dev db, backend, scheduler, websocket and redis-cache. I did not touch the others.
- **Method used to stop the scheduler:** `docker stop twob-dev-scheduler-1`, and only that container, at 14:19:52. It ran first, while redis-queue was still down, so it could not queue any job. Its log shows only asset linking.
- **Queue check before starting workers:** redis-queue showed no waiting queues (`rq:queue:*` empty), only old job and result records. Only then did I start the workers and the frontend.
- **Why this is safe for other sites:** the scheduler only queues jobs; nothing else depends on it. With it stopped, the hourly and daily jobs of every dev site do not run. That includes 2B's own checks (audit chain, policy drift, A5, G54) and the G56 seal, which exists only on the test site.
- **Limit:** a stopped container with policy `on-failure` and a non-zero exit code is started again when Docker restarts, which is what happened after today's reboot. A permanent stop would need `docker update --restart=no twob-dev-scheduler-1` (reversible). It changes the container's settings, so I did not apply it: PO decision D-2.
- **Current state:** the 2B dev stack is running without its scheduler. The containers I did not start (ASPTEX, gold_ai, kip_tarozi, audit, PoC) keep running. Details: [docker-scheduler-state.txt](../../../evidence/g56-m1a/docker-scheduler-state.txt).

## 3. The 101 failures (order §3)

### 3.1 Classification

Per test: [failures-101-classification.tsv](../../../evidence/g56-m1a/failures-101-classification.tsv).

| Category (order §3) | Count | Tests | Cause |
|---|---|---|---|
| D18 restriction, through the test site configuration | 98 (setup errors) | `tests/policy/test_change_history.py` 73, `tests/policy/test_payroll.py` 25 | Module fixture `docs` / payroll calls `twob_core.tests.payroll_setup.ensure_payroll_masters` with `bench execute`, which runs as Administrator. D18 (`admin_policy.block_admin_business_action`) refuses to submit `Holiday List Assignment` (module HR). `bench execute` then hides the real error behind a `NameError` |
| Same | 1 (failure) | `tests/policy/test_vat.py::test_configuration_in_force_is_locked_on_every_path` | The test uses account `TB Income Tax Withheld - TBT`, which only that fixture creates. It got `LinkValidationError` instead of the expected `PermissionError` |
| twob_ui missing | 2 (failures) | `tests/policy/test_ledger_reports_browser.py`: `test_trial_balance_to_card_to_document`, `test_sheet_cell_to_documents` | Expect the twob_ui workspace `TwoB Accounting`, got `TwoB Uzbekistan` |
| M1-A′ implementation | **0** | | |
| Other | 0 | | |

D18 behaved as designed: Administrator may not submit a business document. The fault is in the test fixture (test code), which runs as Administrator.

### 3.2 What was done on the test site only

- **Payroll masters:** created by running the same fixture in the console as the named user `hrm@policy.test` (2B HR Manager), not as Administrator. D18 was not bypassed and no code changed. Only test site data was created: holiday list, assignment, accounts, salary components and structure.
- **twob_ui:** installed with `install-app twob_ui`, then two `migrate` runs, as on ui-run1. Both migrates ran `archive.protect()`, and afterwards there were no protection gaps.
- **M1-A′ code:** not changed. `archive.py` md5 is `a92af300f7f1a105335db6949ca40374`, as in the implementation report.

### 3.3 Open finding: D18 refused the fixture today, not on earlier fresh sites

On n1-run2 (12-18 14:50:57), g55-run9 (12-18) and ui-run1 (12-18 17:09), the same fixture, called the same way, submitted `HR-HLA-2026-00001` as Administrator. It did so without a refusal in the audit trail. Sources: [n1-clean-site-run2.txt](../../../evidence/sprint-1.3/n1-clean-site-run2.txt) and [ui-clean-site-run1.txt](../../../evidence/sprint-1.4-ui/ui-clean-site-run1.txt), plus a read-only SQL query of those DBs.

- **What I checked:**
  - the D18 code and its hooks are the same as then (`git log`: `admin_policy.py` last changed 12-15);
  - the meta of `Holiday List Assignment` (module HR, submittable) and the app versions are equal on both sites;
  - `system_origin` covers only Journal Entry and Salary Slip.
- **Not established:** why D18 did not refuse on those sites. Finding it needs a console on those existing sites, which this order does not allow.
- **Why it matters:** if D18 does not fire in some site state, Administrator could submit business documents there. This should be cleared before M1-B′ builds a D18 exception. PO decision D-5.

### 3.4 Full regression on the configured site

Log: [acceptance-full-run.log](../../../evidence/g56-m1a/acceptance-full-run.log), script [acceptance-full-run.sh](../../../evidence/g56-m1a/acceptance-full-run.sh) (14:25–14:42).

| Part | Result |
|---|---|
| In-bench twob_core | 160 tests OK |
| In-bench twob_uz | 114 tests OK |
| In-bench twob_ui | 2 tests OK |
| HTTP / browser (pytest, all of `tests/`) | **940 passed, 0 failed, 0 errors, 23 skipped** |
| Of these, G56 integration tests | 21 of 21 PASS ([integration-results.json](../../../evidence/g56-m1a/integration-results.json)) |

- **Skipped:** 22 A6 tests (need `TWOB_A6=1`, they change the dev DB audit) and 1 payroll measurement (`TWOB_PERF_SLIPS`), as in every earlier full run. The 13 twob_ui tests skipped in the first run now ran and passed.
- **Count:** the run has 963 tests against 962 in the first run, one more because of twob_ui.
- **The 101 earlier failures:** none failed again. None of them is among the 23 skips, so all 101 passed.

## 4. Restore test (order §4)

| Step | State |
|---|---|
| Backup | Done: `bench --site g56-core-run1.localhost backup`, 14:43, `20261223_144312-…-database.sql.gz`, 2.6 MiB, sha256 `81fe5bdb…e06194` (test site only) |
| Dump inspection | 16 triggers (14 G56, 2 G55), all `DEFINER=_727c5b910106a5c0@%`. Frappe's restore removes only view definers (`frappe/database/db_manager.py` lines 85–86), not trigger definers |
| Isolated DB server | Done: container `g56-restore-db`, `mariadb:11.8` (local image, nothing downloaded). Only on the 2B dev network, **no port published to the host**, no named volume, random root password kept only in the session's scratch folder, `--restart no`, label `purpose=g56-m1a-restore-test` |
| Restore as site `g56-restore1.localhost`, DB `_g56restore1`, other DB user | **Run, and FAILED.** The first attempt failed on a relative path. The repeat (`bench new-site … --force --source-sql`, run after the PO allowed that exact command) stopped at dump line 4823, the first trigger: `ERROR 1227: Access denied; you need (at least one of) the SET USER privilege(s)`. Frappe imports as the new site user (`_g56restore1@172.23.0.7`, all rights on its own DB only), and that user may not create a trigger owned by `_727c5b910106a5c0@%`. Result: 27 of 964 tables, 0 triggers, no usable site |
| `protection_gaps()`, `verify()`, `protect()` on the restored copy | Not possible: there is no restored copy |

**Finding R-1 (restore):** a 2B site cannot be restored under another DB user with Frappe's standard restore (`bench restore` / `new-site --source-sql`).
- **Fails closed:** the restore stops before any trigger is created. It does not leave a site that looks restored but has no protection.
- **Not only G56:** the G55 triggers `twob_log_no_update` / `twob_log_no_delete` carry the same kind of DEFINER in the dump, and they exist on every 2B site. The failure shown here was on a G56 trigger, because it comes first in the dump. That G55 alone fails the same way is inferred from the same MariaDB rule, not run.
- **Possible fixes (none tried, each needs permission):**
  - (a) remove `/*!50017 DEFINER=…*/` from the dump before import, so the triggers belong to the restoring user, then `migrate` and `protection_gaps()`;
  - (b) import as root, then run `protect()` and G55 `audit.protect()` under the site user;
  - (c) restore under the same DB user name.
- **Tests already show:** after (b), the triggers' owner is wrong (owner check, test 09) or missing (error 1449, test 15) until `protect()` runs.
- The runbook must name one of these as the standard path, and the G55 and G56 restore must be tested with it.

**Left behind (mine, harmless):**
- container `g56-restore-db` with the partial DB `_g56restore1` (27 tables) and user `_g56restore1@172.23.0.7`;
- site folder `sites/g56-restore1.localhost`, whose `site_config.json` points to that container.

The scheduler is off, and nothing routes there except the host name. Both stay until the PO decides (D-3).

## 5. Archive integrity and the test 11 damage (order §5)

**State on the test site after the regression:**
- protection gaps: none;
- 16 triggers, all owned by the site's DB user;
- `verify()`: 235 rows, 215 sealed, 20 unsealed (the hourly seal does not run while the scheduler is stopped), 48 seals;
- **only the 6 known problems**: rows 23 and 35, seals 2 and 6, anchors APL-2026-000008 and APL-2026-000013.

**Recovery check** (details: [recovery/README.md](../../../evidence/g56-m1a/recovery/README.md)):
- **Source:** the binary log is off, as stated before. But the DB audit plugin (A5) logs each trigger's INSERT with its values, up to 65,535 characters, and no line was cut.
- **Parser check:** `rebuild.py` recomputes the row hash for all 232 logged archive INSERTs of the test site. The hashes **match all 197 rows that exist** in the archive.
- **Rows 23 and 35:** each gap has exactly one logged INSERT missing from the archive (GL Entry DELETE copies, synthetic company `G56 Co A`). With them, both seal hashes come out **exactly** as anchored in the hash-chained audit trail (`3c9c8388…` and `6cfa09f1…`). Their content is therefore recovered and proven.
- **Seals 2 and 6:** recovered except the `at` column, which the DB filled in and the log has only to the second (08:05:21 and 08:05:41 UTC). `at` is not covered by a hash.
- **Not restored.** Writing back needs the DB superuser to get past the refusal triggers, and a PO decision (D-4). Until then `verify()` keeps reporting the damage, which is correct.
- **The deletion itself is visible:** the same log shows `root@localhost` dropping the refusal trigger and deleting. This supports the design's DB-owner detection (A5).
- **Time limit:** the DB audit log rotates (9 × 100 MB), so the lines used are copied to [recovery/audit-log-excerpt.txt](../../../evidence/g56-m1a/recovery/audit-log-excerpt.txt).

## 6. Existing sites (order §6)

Fingerprint of all 24 DBs: tables, triggers with definer and body hash, `twob_` tables, GL/PLE/APLE/SLE counts and checksums, audit count, apps. Files: [sites-before.tsv](../../../evidence/g56-m1a/sites-before.tsv) (12:55), [sites-after.tsv](../../../evidence/g56-m1a/sites-after.tsv) (13:4x), [sites-validation.tsv](../../../evidence/g56-m1a/sites-validation.tsv) (14:2x, after the reboot), [sites-final.tsv](../../../evidence/g56-m1a/sites-final.tsv) (after the regression and backup).

| Check | Result |
|---|---|
| sites-after → validation → final, the 23 existing sites | **Identical.** No new change |
| 14 audit entries (+1 on 14 DBs, "Administrator Action Refused — submit refused (background job)", Process Subscription, 12:57–12:58) | Confirmed, unchanged |
| ui-run1: 172 GL (12:57:16) and 8 SLE (12:57:16–12:58:43) rows with new `name`/`modified` | Confirmed. Counts and debit/credit sums equal; PLE none |
| ui-run1: RIV `8rnmr49aks` (created 12-21) Completed at 12:58:43 | Confirmed, unchanged |
| ui-run1: proof archive (twob_ledger) | No copy taken today, 0 unsealed. The changed columns (`name`, `modified`) are not copied by design |
| GL/SLE/PLE/APLE totals | Equal everywhere except the checksum of ui-run1 (names), as before |
| Triggers and owners | Equal everywhere |
| App lists | Equal everywhere |

I fixed nothing on the existing sites.

## 7. M1-A′ acceptance criteria

| # | Criterion | Result | Evidence |
|---|---|---|---|
| 1 | Real archive module in `twob_core` | PASS | `ledger/archive.py`, md5 unchanged |
| 2 | Triggers installed and checked (existence, body, owner) | PASS | Gaps none after two more migrates; tests 07–09, 15, 16 |
| 3 | Hash chain, seal, verify | PASS | Tests 10–12; `verify()` reports exactly the known damage; the anchors made the recovery proof possible |
| 4 | Audit integration | PASS | `Ledger Archive Sealed` / `Damaged` |
| 5 | Frappe hooks | PASS | `after_migrate` ran `protect()` twice today; jobs run twice safely (test 13). Not run by the real scheduler today, because it is stopped |
| 6 | Real MariaDB integration tests | PASS | 21 of 21, inside the full run |
| 7 | Evidence on a new test site | PASS | g56-core-run1 |
| 8 | Security, rollback and failure review | PASS | Earlier mutation check 5 of 5; rollback test 06; real repost test 17 |
| 9 | Full regression without new failures | **PASS** | 940 passed, 0 failed, 0 errors on the configured site |
| 10 | Restore into a separate DB server under another user | **FAIL** on 12-23; **PASS** on 12-25 with G57 via root import + `twob_*` settings + `migrate` (§14) | Standard restore stops with error 1227 at the first trigger (§4, R-1). A working restore path is still to be chosen and tested |
| 11 | Archive integrity of the test site | PASS with known damage | 6 known problems, recovered content proven, not written back |
| 12 | Other sites untouched by M1-A′ | PASS | §6 |
| 13 | Performance | Not part of M1-A′ (M4) | Not done |

## 8. Remaining risks

1. **No working restore path under another DB user (R-1).** Frappe's standard restore fails at the first trigger. This probably holds for every 2B site with G55 triggers, which is before G56 and outside it. A restore procedure, (a), (b) or (c) in §4, must be chosen, written into the runbook and tested before pilot. Until then a restore has to keep the same DB user name.
2. **D18 anomaly (§3.3).** Cause unknown, possibly a gap in D18 in some site state.
3. **Scheduler off.** The hourly seal and the daily checks of all dev sites do not run, and the test site already has 20 unsealed rows. After 2 hours `verify()` will also report them as late, which is correct. Any Docker restart starts the scheduler again (§2).
4. **Payroll fixture runs as Administrator.** Any fresh site where D18 fires (today's behaviour) fails 99 tests until the fixture runs as a named user. It is test code outside G56, and changing it needs permission (D-6).
5. **Known damage on the test site.** Documented and recovered on paper; the archive itself stays damaged until D-4.
6. **DB audit log rotation.** The recovery source for any future archive damage lives only as long as the rotation keeps it (here about 2 days under test load).
7. **Unchanged from the implementation report:** console and DB owner can still remove protection (detected, not prevented); no performance numbers yet; the proof archive on ui-run1 has other names (M3).

## 9. Decisions needed from the PO

**For M1-A′ itself:**
- **D-1:** accept M1-A′ or not, given criterion 10 (restore) failed. The cause, R-1, also concerns G55 and is not a defect of the archive code.
- **D-2:** keep the 2B dev scheduler stopped (and make it permanent with `docker update --restart=no`), or start it again.
- **D-3:** which restore path to test on the isolated container: (a) dump with DEFINER clauses removed, (b) import as root then `protect()`, or (c) same DB user name. Each one is run with `migrate`, `protection_gaps()`, `verify()` and `protect()`. Then: remove or keep the container `g56-restore-db` and the site folder `g56-restore1.localhost`.
- **D-4:** write the recovered rows 23 and 35 and seals 2 and 6 back into the test site's archive (superuser, past the refusal triggers, `at` approximate), or leave the damage recorded as it is.
- **D-5:** permission to investigate the D18 anomaly (§3.3), which needs a read-only console on n1-run2 or ui-run1, or a new clean site.
- **D-6:** permission to change the payroll fixture (test code) so it runs as a named HR user.

**For M1-B′** (unchanged from the decision register, none approved yet):
- **PO approvals:** L1, L9, R1, R2 and R3, plus provisional answers on L4 and L5.
- **Confirmation:** L7, M1 and R5, which your M1-A′ order implied.
- **M3:** the decision on the proof archive on ui-run1.
- **Chief Accountant:** A8, A9 and A10, in writing.
- **Permissions:** writing M1-B′ code, including the D18 change, and extending the G55 owner check.

## 10. Files of this validation

- **New:**
  - this report;
  - in `evidence/g56-m1a/`: `acceptance-full-run.sh`, `acceptance-full-run.log`, `failures-101-classification.tsv`, `sites-validation.tsv`, `sites-final.tsv`, `docker-scheduler-state.txt`;
  - in `evidence/g56-m1a/recovery/`: `README.md`, `rebuild.py`, `recovered_rows.json`, `audit-log-excerpt.txt`.
- **Rewritten by the test run:** `integration-results.json`.
- **Code:** none changed. No commit, push, merge or deploy.

## 11. D-3 Variant B — Root Restore and Trigger Rebinding

Date: 2026-12-23, 15:10–15:13. PO order "G56 D-3 — VARIANT B". Evidence: [evidence/g56-m1a/restore-b/](../../../evidence/g56-m1a/restore-b/). Sections 1–10, R-1 and the earlier attempt above are unchanged.

**Note on naming:** the PO's order calls the earlier attempt "Variant A". What failed there was Frappe's standard restore. Option (a) of §4, removing DEFINER from the dump, has not been tried.

### 11.1 Initial checks ([01-initial-checks.txt](../../../evidence/g56-m1a/restore-b/01-initial-checks.txt))

- **Container `g56-restore-db`:** label `purpose=g56-m1a-restore-test`, restart `no`, no published ports, anonymous volume only.
- **Network:** only `twob-dev_frappe_network`. The other members of that network are the 2B dev containers and `twob-audit-checker-1`. No ASPTEX, gold_ai, kip_tarozi or PoC container is on it. Isolation confirmed.
- **Dump (unchanged):** `20261223_144312-g56-core-run1_localhost-database.sql.gz`, sha256 `81fe5bdb…e06194` (content `486b21e9…1eb95`), 964 `CREATE TABLE`.
- **Test DB user:** `_g56restore1@172.23.0.7`, all rights on `_g56restore1` only.
- **Trigger inventory of the dump:** 14 G56 + 2 G55, all `DEFINER=_727c5b910106a5c0@%`, a user that does not exist on the restore server. Names, events and body hashes are in the file.

### 11.2 Root restore ([02-root-restore.log](../../../evidence/g56-m1a/restore-b/02-root-restore.log), [03-restored-vs-source.txt](../../../evidence/g56-m1a/restore-b/03-restored-vs-source.txt))

- **Where root was used:** only here, as `root@localhost` of `g56-restore-db`.
  - Dropped and recreated the partial test DB `_g56restore1`, which was mine.
  - Imported the dump, streamed unchanged (`zcat | mariadb -uroot _g56restore1`).
  - Root was used on no other DB or server.
- **Result:** exit 0, no error, no warning, in 5 seconds.
- **Compared with the source** (read-only on the dev DB), everything is identical:
  - 971 tables;
  - GL (460 rows, checksum) and SLE (38);
  - audit trail (7,385 entries, same last chain hash);
  - archive (235 rows, max id 268, hash list equal), seals (48) and seal rows (217);
  - all 16 triggers, with identical bodies.
- **The triggers kept the old owner** `_727c5b910106a5c0@%`.
- **Note:** site_config is not in the DB dump. The G56 switch `twob_g56_archive` had to be set again on the restored site (`bench set-config`, temporary site only). Without it, G56 reports "not enabled". A restore must also bring back site_config from the backup's config file.

### 11.3 Rebinding ([04-before-rebind.txt](../../../evidence/g56-m1a/restore-b/04-before-rebind.txt), [05-rebind.txt](../../../evidence/g56-m1a/restore-b/05-rebind.txt))

The Frappe site connected as `_g56restore1@172.23.0.7`.

| | G56 | G55 |
|---|---|---|
| Owner before | 14 × `_727c5b910106a5c0@%` | 2 × `_727c5b910106a5c0@%` |
| Gap check before | `protection_gaps()` names all 14 triggers ("belongs to …, not to _g56restore1@172.23.0.7"); `verify()` reports them plus the 6 known problems | `audit.protection_gaps()` = **empty**: it checks event, timing and body, not the owner (`audit.py` lines 146–149) |
| Mechanism | `archive.protect()` recreates every trigger whose body or owner differs | `audit.protect()` (lines 152–157) recreates only a missing or different trigger. An owner is not a difference to it |
| Run | `protect()` ok | `audit.protect()` ran and **changed nothing** |
| Owner after | 14 × `_g56restore1@172.23.0.7` | **still 2 × `_727c5b910106a5c0@%`** |
| Gap check after | empty | empty, a **false "protected"** |

**Stopped here.** G55 has no confirmed mechanism to rebind its triggers. Following the order, I did not recreate them by hand and did not run the remaining tests.

**Not tested:** how the G55 triggers behave with a missing owner. By MariaDB rules an UPDATE or DELETE of the audit trail would then fail with error 1449 instead of the 2B refusal. That would still be refused, but with a wrong message and with no check noticing.

### 11.4 Required tests

| Test (order §4) | Result | Evidence |
|---|---|---|
| All tables restored | PASS | 971 = 971, data checksums equal |
| G55 triggers exist and work | **FAIL** | Exist, but bound to a missing user; existing mechanism does not rebind them; G55 check does not see it |
| G56 triggers exist and work | Partial: exist and rebound (PASS); working not tested (stopped) | 05-rebind.txt |
| Trigger owners match the new DB user | **FAIL** | G56 14/14 yes, G55 0/2 |
| `protect()` | PASS for G56; G55 `protect()` without effect | 05-rebind.txt |
| `protection_gaps` empty | G56 PASS (true); G55 empty but **false** | 04, 05 |
| `seal()` and `verify()` | Not run after the rebind (stopped). `verify()` before it worked and found the wrong owners and the 6 known problems | 04-before-rebind.txt |
| DELETE/UPDATE protection on test data | Not run (stopped) | — |
| Audit and archive evidence kept | PASS | Audit chain, archive and seals identical to the source |
| Main site functions | Not run (stopped); the site connected and ran console checks | 04 |

### 11.5 Conclusion

**D-3 Variant B: FAIL.** The root restore itself works and is complete, and G56 rebinds itself correctly. The restored site is still not correctly protected:
- the G55 audit-trail triggers stay bound to the old, missing DB user;
- G55 offers no way to rebind them;
- G55's own check reports the site as protected.

This is a gap in G55 (outside M1-A′). It affects every 2B site that is restored under another DB user. The PO has raised it as a separate security defect, independent of the restore path: **G57** in [security-gaps.md](../../security/security-gaps.md). Variant C does not close it.

### 11.6 Technical view on Variant C (same DB user name), not tested

- **What it does:** creates the same user `_727c5b910106a5c0@'%'` on the target server, then restores (as that user or as root). The triggers' owner then exists and matches the site's `db_user`, so G55, G56 and Frappe work without a rebind.
- **Fits:** a copy of the same site on a new server, which is the usual disaster recovery case.
- **Does not fit:** a copy next to the original on the same server, such as a test copy (name taken), or a policy of a new DB account after a security incident.
- **Weakness:** after a restore, G55 still cannot tell whether the owner is right; it relies on the operator.

**Recommendation:**
- For pilot and production restores, treat Variant C (same DB user) as the standard path in the runbook.
- In addition, give G55 the same owner check and rebind that G56 has, so that Variant B also works and a wrong owner is reported. This is a G55 code change and needs separate permission.
- Test both on a throw-away copy before pilot.

### 11.7 Cleanup

- **Evidence saved first:** files 01–05, the site logs (`site-logs/`, the temporary DB password replaced by `***`), and `sites-after-variant-b.tsv`.
- **Deleted, only these two:** container `g56-restore-db`, confirmed as this test's by its label, image and creation time (09:28Z), and site folder `sites/g56-restore1.localhost`, created by the restore run and pointing only to that container.
- **Left:** the container's anonymous Docker volume `9631eb80877c…`, because the order forbids touching volumes; it has no other user (PO decision). Also the scratch copies of the temporary passwords were removed. The backup on the test site stays.
- **After cleanup:** fingerprint of all 24 dev DBs unchanged against `sites-final.tsv`.

## 12. G57 — owner check for the G55 triggers (fix on the test site)

Date: 2026-12-23, 16:07–16:35. On the PO's go-ahead of the same day ("tavsiyang bo'yicha davom et", following the recommendation in §11.6). Evidence: [evidence/g56-m1a/g57/](../../../evidence/g56-m1a/g57/README.md). Register: G57 in [security-gaps.md](../../security/security-gaps.md).

- **Change:** `twob_core/audit.py` only.
  - `protection_gaps()` now also reports a G55 trigger whose owner is not the site's account (`current_user()`).
  - `protect()` (after install and every migrate) then recreates it under that account.
  - The old messages and behaviour for a missing or different trigger are unchanged.
- **Tests:** `tests/g56_core/test_g57_audit_owner.py`, 6 of 6 PASS on `g56-core-run1`: in order, foreign owner, missing owner (DELETE fails with 1449; gap, readiness and damage entry report it), changed body, no rewrite when in order, rebind by `bench migrate`.
  - **Not run:** the same tests against the old code. The temporary switch back was refused by the session's permission check.
- **Full regression:** in-bench 160 + 114 + 2 OK; HTTP 944 passed, **2 failed**, 23 skipped.
  - The 2 failures are the A5 tests that `grep` the MariaDB audit log. The current log has 2,166 NUL bytes from the unclean reboot at about 16:01. The A5 log for 15:33–16:04 is lost, and `grep` now sees a binary file. Not caused by G57, and nothing was repaired.
- **Existing sites:**
  - none migrated. The code directory is shared, so they load the new code, but their triggers already belong to their own accounts and the new check reports nothing there;
  - all 23 fingerprints are unchanged.
- **Environment:** a second Mac reboot (about 16:01) started the 2B dev scheduler again. In those minutes it only linked assets; I stopped it again at 16:07:21 (D-2 still open).

**Status:** G57 is OPEN, with the fix implemented and tested on the test site only, uncommitted. Accepting it, committing it, and migrating it to other sites need the PO's decision.

## 13. G57 — Old Code Negative-Control Validation

Date: 2026-12-25, 09:05–09:25 (+05). On the PO's order "G57 — ESKI G55 KODI BILAN NEGATIVE-CONTROL SINOVI". Evidence: [evidence/g56-m1a/g57-nc/](../../../evidence/g56-m1a/g57-nc/README.md). The purpose is to show that the G57 tests fail on the old G55 code for the right reason and pass on the new code. This closes the gap left open in §12 ("Not run: the same tests against the old code").

### 13.1 Code under test

| | Identifier | md5 of `audit.py` |
|---|---|---|
| Old G55 code | `d10a4b4` (branch HEAD; `audit.py` last changed in `261d193`), git blob `f8cee9a64786eb967f73687329d388cd11c02ef7` | `961366cc12ddc9a19f544d18c12a3bb8` |
| New G57 code | working tree, uncommitted, git blob `b2bce162297ec8735e84d9f50390546b7e047862` | `40bfa858c50c96ebdab62f5b988adfbf` |

The shared `apps/twob_core/twob_core/audit.py` was never switched back: its md5 was `40bfa858…` before, during and after the test.

### 13.2 Test environment (isolated)

- **Old code:** taken from a separate git worktree at `d10a4b4` (scratch folder, detached HEAD) and copied into the backend container as `/tmp/g57_old/old_audit.py`. For the old-code run, each console process loads that file as `twob_core.audit` in memory before anything imports it, so `readiness` and `record_damage` use the old functions too ([00-module-check.txt](../../../evidence/g56-m1a/g57-nc/00-module-check.txt): file, md5, `readiness.audit is audit`, all checked for both runs).
- **Database:** a separate MariaDB 11.8 container `g57-nc-db` (label `purpose=g57-negative-control`, no published port, removed with its anonymous volume at the end). Nothing ran on `twob-dev-db-1` except read-only fingerprints.
- **Site:** temporary `g57-nc1.localhost`, a root restore of the 12-23 backup of `g56-core-run1` (sha256 `81fe5bdb…e06194`). `bench new-site --source-sql` first failed at the first trigger with 1227, as in R-1; the same dump, unchanged, was then imported as root ([01-setup.txt](../../../evidence/g56-m1a/g57-nc/01-setup.txt)). Site account: `_g57nc1@172.23.0.7`.
- **Tests:** a scratch copy of `tests/g56_core/test_g57_audit_owner.py` with the same assertions. The only differences are listed in [harness-vs-repo.diff](../../../evidence/g56-m1a/g57-nc/harness/harness-vs-repo.diff):
  1. site, DB container and root password point to the isolated server; results go to the evidence folder, not to `integration-results.json`;
  2. the site account in test 04 is `_g57nc1@172.23.0.7` (on `g56-core-run1` it is `<db>@%`);
  3. a `baseline` fixture: before every test, the DB superuser binds both triggers, with the 2B body, to the site account. It uses neither the old nor the new code, so a test the old code leaves broken cannot spoil the next one. It runs the same way for both versions;
  4. test 06 with the **old** code calls `audit.protect()` (what `setup/policy.py` `after_migrate` calls) instead of `bench migrate`, because `bench migrate` would load the shared new file. With the **new** code, test 06 runs a real `bench --site g57-nc1.localhost migrate` (bench.log 04:15:17 UTC).
- **Per-case observations** without assertions ([harness/observe.py](../../../evidence/g56-m1a/g57-nc/harness/observe.py) → `observe-old.json`, `observe-new.json`). For cases A–D they record the gap check, readiness, damage entries written, the change attempt, `protect()` and the owners afterwards.

### 13.3 Results of the six tests

Logs: [run-old.log](../../../evidence/g56-m1a/g57-nc/run-old.log) (3 failed, 3 passed), [run-new.log](../../../evidence/g56-m1a/g57-nc/run-new.log) (6 passed).

| Test | Case | Expected, old code | Old code | Expected, new code | New code |
|---|---|---|---|---|---|
| 01 in order | A correct owner | PASS | **PASS** | PASS | **PASS** |
| 02 foreign owner | B `root@localhost` | FAIL: not detected | **FAIL**: gaps `[]` instead of "belongs to root@localhost" | PASS | **PASS** |
| 03 missing owner | C `g57_ghost@%` | FAIL: not detected | **FAIL**: `record_damage()` wrote no damage entry, so the test's query found none (IndexError) | PASS | **PASS** |
| 04 body changed | D site owner, empty body | PASS (G55 behaviour) | **PASS** | PASS (unchanged) | **PASS** |
| 05 no rewrite when in order | A | PASS | **PASS** | PASS | **PASS** |
| 06 rebind by migrate | B + C | FAIL: no rebind | **FAIL**: owners stay `root@localhost`, `g57_ghost@%` | PASS | **PASS** (real migrate) |

No test was made to fail on purpose. In 03, the old code fails at an earlier step than the owner assertion. The per-case observations below show every step.

### 13.4 Per-case observations

| Case | Code | Gap check | Readiness | Damage entries | Change attempt | After `protect()` |
|---|---|---|---|---|---|---|
| A | old | none | none | 0 | refused by 2B (1644) | owners: site account |
| A | new | none | none | 0 | refused by 2B (1644) | owners: site account |
| B | old | **none** | **none** | **0** | refused by 2B (1644) | **owner stays root@localhost** |
| B | new | "belongs to root@localhost, not to _g57nc1@172.23.0.7" | same | 1 | refused by 2B (1644) | rebound to the site account |
| C | old | **none** | **none** | **0** | DELETE fails with **1449**, row kept | **owner stays g57_ghost@%; DELETE still 1449** |
| C | new | "belongs to g57_ghost@%, not to _g57nc1@172.23.0.7" | same | 1 | DELETE fails with 1449, row kept | rebound; DELETE refused by 2B (1644) |
| D | old | "does not refuse UPDATE" | same | 1 | UPDATE goes through (rolled back) | repaired; refused by 2B |
| D | new | "does not refuse UPDATE" (same text) | same | 1 | UPDATE goes through (rolled back) | repaired; refused by 2B |

These confirm the G57 register entry. With the old code, a foreign or missing owner is invisible to the gap check, readiness and the daily damage record, and migrate never repairs it. A foreign owner that exists still refuses. A missing owner blocks the change only with a database error (1449), not the 2B refusal. The new code reports both and rebinds. For a changed body, behaviour and message are identical in both versions.

### 13.5 Other sites, A5 log, scheduler

- **Other sites:** fingerprints of all 24 DBs on `twob-dev-db-1` (23 sites plus `g56-core-run1`) before and after are identical ([sites-before.tsv](../../../evidence/g56-m1a/g57-nc/sites-before.tsv), [sites-after.tsv](../../../evidence/g56-m1a/g57-nc/sites-after.tsv)). `sites-before.tsv` is also identical to the 12-23 state (`g57/sites-after-g57.tsv`). No migrate on any site other than the temporary `g57-nc1`.
- **A5 log:** only read, never written to, truncated or rotated by me ([a5-log-before.txt](../../../evidence/g56-m1a/g57-nc/a5-log-before.txt), [a5-log-after.txt](../../../evidence/g56-m1a/g57-nc/a5-log-after.txt)). The server appended about 28 KB. Since 04:10 UTC there are only `CONNECT`/`DISCONNECT` of root (my read-only fingerprints, two per DB), the healthcheck, and the audit checker's own entries. There is no DML or DDL on `twob-dev-db-1`. The NUL block from 12-23 is still in the log, and the A5 tests stay red until it rotates (§12).
- **Scheduler:** `twob-dev-scheduler-1` has stayed stopped since 09:08:34 (stopped at the start of the session, after Docker came up following the Mac reboot; D-2 still open). Its state was not changed during the test.
- **Other containers:** ASPTEX, gold_ai, kip_tarozi, the audit containers and the PoC containers were not touched.

### 13.6 Errors and limits

- In old mode, test 06 cannot run a real migrate, so it calls the function `after_migrate` calls. That the call path is `setup/policy.py` → `from twob_core.audit import protect` comes from reading the code and from the new-code run, where real migrate did rebind.
- The old code was loaded per console process in memory, not installed. The module check proves which file each run used.
- The harness uses a root-restored copy on another server. The site account there is host-bound (`@172.23.0.7`), not `@%` as on `g56-core-run1`; both versions see the same account.
- Only the G57 tests and observations were run on the isolated site, not the full regression. The full regression of the new code is in §12: 944 passed, 2 A5 failures, not caused by G57.
- The shared `logs/bench.log` of the bench contains the `bench new-site` command line with the root and Administrator passwords of the throw-away server `g57-nc-db`. That server no longer exists; the line was not copied into the evidence.
- **Cleanup**, all checked as this test's own before removal: container `g57-nc-db` (removed with its anonymous volume `4a65e0ad…` via `--rm`), site folder `sites/g57-nc1.localhost`, `/tmp/g57_old` in the backend container, the scratch worktree (`git worktree remove`), and the scratch password files. Git status is unchanged.

### 13.7 Conclusion

The negative control holds:
- the G57 tests that concern the owner (02, 03, 06) fail on the old G55 code because the defect exists;
- the tests that concern behaviour G55 already had (01, 04, 05) pass on both versions;
- all six pass on the new code.

Together with §12, this is enough technical evidence that the fix closes the defect described in G57, without changing G55's existing behaviour. Not covered: a real restore under Variant C, and rollout to the other dev sites (separate permission).

**Status:** G57 stays **OPEN** (fix implemented, tested on the test site and in an isolated negative control, uncommitted). Acceptance, commit and rollout are the PO's decision.

**PO decision, 2026-12-25:** G57 accepted, **DEV ONLY** (D43); commit and push permitted. For the commit, the tests moved from `tests/g56_core/test_g57_audit_owner.py` to `tests/g57/test_g57_audit_owner.py`, with their own helpers, so that they do not need the uncommitted M1-A′ helpers. The assertions are the same; test 04 now takes the site account from `current_user()`. Rerun on `g56-core-run1`: 6 of 6 PASS ([run-tests-g57.log](../../../evidence/g56-m1a/g57/run-tests-g57.log)). M1-A′ itself is not part of this decision.

## 14. D-3 Variant B rerun with G57 — root restore, then migrate

Date: 2026-12-25, 09:22–09:32 (+05). Next step after the PO accepted G57 (D43). Same dump, same procedure and the same kind of isolated container as §11. The only differences: the G55 code now carries the G57 owner check, and the rebind is done by `bench migrate` (the normal step after a restore), not by calling `protect()` by hand. Evidence: [evidence/g56-m1a/restore-b2/](../../../evidence/g56-m1a/restore-b2/). Sections 1–13 are unchanged.

### 14.1 Procedure

1. **Isolated server:** container `g56-restore2-db` (mariadb:11.8, label `purpose=g56-m1a-restore-b2`, restart `no`, no published port, anonymous volume removed with it via `--rm`), on `twob-dev_frappe_network`, as in §11.1.
2. **`bench new-site --source-sql`:** stopped at the first trigger with 1227, as R-1. This left the site folder `g56-restore2.localhost` and the DB user `_g56restore2@172.23.0.7`.
3. **Root import** of the unchanged dump (sha256 `81fe5bdb…e06194`) into `_g56restore2`, on this server only: exit 0, 6 s, 971 tables. The data matches the §11.2 restore: GL 460 (same checksum), SLE 38, audit 7,385 (same last chain hash), archive 235 / max id 268, seals 48 ([01-setup.txt](../../../evidence/g56-m1a/restore-b2/01-setup.txt), [02-restored-data.txt](../../../evidence/g56-m1a/restore-b2/02-restored-data.txt)). All 16 triggers kept the missing owner `_727c5b910106a5c0@%`.
4. **Site settings from the backup's config file:** the `twob_*` keys, `twob_g56_archive=1` and `twob_admin_web_access=allow`, set with `bench set-config` ([03-site-config.txt](../../../evidence/g56-m1a/restore-b2/03-site-config.txt)).
5. **`bench --site g56-restore2.localhost migrate`:** exit 0, 6 s ([05-migrate.log](../../../evidence/g56-m1a/restore-b2/05-migrate.log)).

### 14.2 Results

| Check | §11 (before G57) | Now | Evidence |
|---|---|---|---|
| All tables restored | PASS | **PASS** (971, data equal) | 01, 02 |
| G55 gap check before migrate | empty (**false** "protected") | names both triggers: "belongs to _727c5b910106a5c0@%, not to _g56restore2@172.23.0.7: run migrate" | [04-before-migrate.json](../../../evidence/g56-m1a/restore-b2/04-before-migrate.json) |
| G56 gap check before migrate | 14 triggers named | 14 triggers named | 04 |
| Owners after rebind | G56 14/14, **G55 0/2** | **16/16** `_g56restore2@172.23.0.7` | [06-after-migrate.json](../../../evidence/g56-m1a/restore-b2/06-after-migrate.json) |
| `protection_gaps` after | G56 empty, G55 empty but false | **G55 empty, G56 empty**; readiness reports nothing | 06 |
| `seal()` | not run (stopped) | **PASS**: seal 51 (rows 244–268, 20 rows) anchored in audit entry `APL-2026-007914`; second run seals 0 | [07-protection-tests.json](../../../evidence/g56-m1a/restore-b2/07-protection-tests.json) |
| `verify()` | not run | **PASS with known damage**: exactly the 6 known problems of the test site (§5). Before the seal, it also reported "20 archive rows wait for a seal", because the scheduler is not running | 06, 07 |
| G55 UPDATE / DELETE of an audit entry | not run | **PASS**: both refused by 2B (1644) | 07 |
| G56 DELETE of a posted GL row | not run | **PASS**: archive row `DELETE` (id 270) written in the same transaction; after rollback, the GL row is back and the archive count is unchanged | 07 |
| G56 UPDATE of a posted GL row | not run | **PASS**: archive row `UPDATE` (id 271) with old and new debit; after rollback, the debit is unchanged | 07 |
| Archive itself refuses change | not run | **PASS**: UPDATE and DELETE of the archive refused (1644) | 07 |
| Site works | not run | **PASS**: console (ORM counts, 3 companies, 6 apps); HTTP `ping`, Administrator login, REST read of `Company`, Desk responds | 07, [08-site-http.txt](../../../evidence/g56-m1a/restore-b2/08-site-http.txt) |
| Other sites unchanged | PASS | **PASS**: 24 DB fingerprints identical before and after | [sites-before.tsv](../../../evidence/g56-m1a/restore-b2/sites-before.tsv), [sites-after.tsv](../../../evidence/g56-m1a/restore-b2/sites-after.tsv) |

### 14.3 Errors and limits

- **Script errors along the way:**
  - The first test script used wrong archive column names (`source_doctype`) and stopped after its `seal()` had committed. That seal (51) is reported from the seal table and the audit trail; the second run sealed nothing.
  - The first `set-config` of `twob_admin_web_access` used `-p` and failed (`invalid syntax`); it was set again without `-p`.
- **Administrator password:** the root import replaces the partial DB, so the password is the source site's from the dump, not the one given to `new-site`. The first login with the `new-site` password therefore failed, as expected.
- **What this restore path needs:** a DB superuser on the target server for the import, which keeps the old trigger owners, followed by `migrate`, which rebinds them. A restore by the site user alone still fails with 1227 (R-1). Removing DEFINER from the dump, option (a) of §4, is still untested.
- **site_config:** the restore must bring back the `twob_*` keys from the backup's config file; Frappe does not do it.
- **Repost:** a real ERPNext repost on the restored site was not run (as in §11). The trigger behaviour was shown by direct SQL DELETE/UPDATE inside a transaction.
- **Stack state:** the scheduler stayed stopped (D-2). `logs/bench.log` of the bench again holds the `new-site` command line with the throw-away server's passwords; that server is gone.
- **Cleanup**, all checked as this test's own: container `g56-restore2-db` with its anonymous volume (`--rm`), site folder `sites/g56-restore2.localhost`, the two test scripts in the backend's `/tmp`, and the scratch password files. The evidence was saved first and contains no passwords. The 5-character dev Administrator password matched only inside the setting name `twob_admin_web_access`.

### 14.4 Conclusion

With G57, Variant B works end to end: root import, the `twob_*` settings from the backup, then `migrate`. All 16 triggers end up owned by the new DB user, both gap checks are truthful, and `seal()`, `verify()`, the DELETE/UPDATE protection and the site all work.

**Criterion 10** of §7 (restore into a separate DB server under another user): **PASS on this procedure**. Last time it was FAIL; the standard Frappe restore alone still fails (R-1).

Recommendation for the runbook: this procedure, or Variant C (same DB user name), for pilot and production restores, both to be tested again on the target infrastructure. Accepting M1-A′ (D-1) remains the PO's decision. This rerun is not committed.

### 14.5 Runbook note from M4 (2026-12-29, M4-5)

Found while measuring on the M4 copy site ([G56_M4_PERFORMANCE_REPORT.md](G56_M4_PERFORMANCE_REPORT.md) §7, evidence [04-restart-recovery.txt](../../../evidence/g56-m4/04-restart-recovery.txt), [08-rebuild.txt](../../../evidence/g56-m4/08-rebuild.txt)):

- `bench new-site --db-host <server>` creates the site's DB user for the **IP address of the container that ran the command** (here `'_g56perf1'@'172.23.0.5'`, in §14.1 `_g56restore2@172.23.0.7`). Docker gives containers new addresses when it restarts. After a Docker restart the backend had `172.23.0.9`, and the site could no longer connect (1045, access denied).
- The G55 and G56 triggers are owned by that same user. Renaming the user also changes who the triggers should belong to, so the rename must be followed by `migrate`, which rebinds them through `protect()` (G57). On the copy site, `rename user … to '_g56perf1'@'%'` and a migrate gave 20/20 triggers under the new owner and both gap checks empty.

**Add to the procedure, between step 3 (root import) and step 5 (migrate):** check the host part of the site's DB user (`select user, host from mysql.user`). If it names a single container address that can change, rename it to the host pattern the infrastructure allows, then run `migrate`. Do not edit triggers by hand.

`'%'` is what the dev DB server uses. Pilot and production need their own host rule, which belongs to the DB account separation work (D8, not started); this note does not decide it.

## 15. PO decision on M1-A′ and the open points D-2, D-4, D-5, D-6

Date: 2026-12-25, 09:35–09:55 (+05). PO: "qabul qilaman, tavsiyang bo'yicha davom et". Recorded as **D44** in the decision register.

- **D-1:** M1-A′ is **ACCEPTED — DEV ONLY** by the PO. The archive is enabled only on `g56-core-run1`; the code is uncommitted. Committing it, and enabling it on any other site (M3), each need the PO's permission.
- **D-2, D-4, D-5, D-6:** settled as recommended below.

### 15.1 D-2 — dev stack back to normal

Evidence: [d2/scheduler-restart.txt](../../../evidence/g56-m1a/d2/scheduler-restart.txt).

- **Recommendation:** start the scheduler again, together with the workers and the frontend that stopped at the reboot. The validation that needed it stopped is over, and without it the hourly seal and the daily 2B checks of every dev site do not run.
- **Done:** at 04:43 UTC, `docker start` of `queue-short`, `queue-long`, `frontend` and `scheduler`. Restart policies are unchanged, and `docker update` was not used.
  - The queue held 3 search-index jobs from today's migrates; there were no other waiting jobs.
  - The backlog of two idle days (1,246 jobs across 24 sites) was processed in about 10 minutes.
- **First scheduled G56 seal on the test site:** seal 56 (rows 289–313, 20 rows) at 04:46:16 UTC, anchored in `APL-2026-011185` (`Ledger Archive Sealed`). This is criterion 5 now run by the real scheduler.
- **Seen in the worker log, none caused by M1-A′:**
  - **g55-run3** (an incomplete install from earlier work, 868 tables, no `tabWorkflow`): its scheduled jobs fail on every run. Not touched; removing test sites is the PO's decision.
  - **Search-index jobs** of today's deleted temporary sites: "site does not exist".
  - **The D-6 temporary site** while it existed: its DB user was bound to the backend's address, so the workers were refused.
  - **`Process Subscription` submit refused as Administrator** on 17 sites, daily since 12-18: known gap **G32**. No site has a subscription.

### 15.2 D-4 — not written back

- **Recommendation:** leave the archive of the test site as it is. Rows 23 and 35 and seals 2 and 6 are recovered on paper (§5, [recovery/](../../../evidence/g56-m1a/recovery/README.md)).
- **Why:** writing them back would need the DB superuser past the refusal triggers, the very kind of rewrite the archive exists to prevent. `verify()` keeps reporting the 6 known problems, which is correct.
- **Done:** nothing changed.

### 15.3 D-5 — D18 anomaly explained, no D18 gap

Evidence: [d5/seed-used-on-earlier-sites.py](../../../evidence/g56-m1a/d5/seed-used-on-earlier-sites.py).

- **What the earlier sites ran:** n1-run2, g55-run9 and ui-run1 (12-18) were seeded by a console script, `$G/seed.py` of `evidence/sprint-1.3/security-baseline/new.sh`, written as `scratchpad/g55/seed.py` on 12-18 04:11 UTC. It was recovered verbatim from the session transcript; the scratch original was cleared by a reboot.
- **What it did:** it set `frappe.flags.in_patch=True` ("master data of the throw-away site, as an installation would load it") and then called `ensure_payroll_masters()`.
- **Why D18 stayed silent:** D18 deliberately does not act during install, patch and migrate (`admin_policy._skip()`, `admin_policy.py` lines 44–46). So the HLA was submitted without a refusal, and the pytest fixture later found it and did not submit again. Their logs show the masters printed by that seed step, before any payroll test (`n1-clean-site-run2.txt` lines 117–118).
- **Why D18 refused now:** on `g56-core-run1` no such seed ran, so D18 refused, as designed.
- **Conclusion:** D18 behaves as written.
- **Observation for M1-B′ (no change made):** whoever runs Python in the console as Administrator can set those flags and switch D18 off, without an audit entry. This is the known console residual (R1: console and DB owner can remove protection). It confirms that a Python flag is no security guarantee; the D18 exception of M1-B′ must not rely on one.

### 15.4 D-6 — payroll fixture acts as a named HR Manager

Evidence: [d6/](../../../evidence/g56-m1a/d6/): `d6-fresh-site-run.log`, `build.sh`, `seed-company-only.py`.

- **Change (test code only, uncommitted):** `twob_core/tests/payroll_setup.py`. Called as Administrator (as `bench execute` does), `ensure_payroll_masters` now does the work as an enabled 2B HR Manager of the company (preferably `hrm@policy.test`, whom the policy tests create first), then switches back. With no such user, it stops with a clear message. It never sets the install / patch / migrate flags. D18 is unchanged.
- **Proof on a fresh site, isolated:**
  - **Setup:** temporary MariaDB 11.8 container `d6-db`, with site `d6-run1.localhost` holding erpnext, hrms, twob_core and twob_uz, then migrate, C3 (10/10) and the reference rules. No payroll data before the tests (HLA 0, Salary Structure 0).
  - **First attempt:** 85 setup errors. The policy setup cannot create `2B Second Co` as Administrator over REST ("Chief Accountant (chart authority) authorization is required"). The earlier sites had it from the same seed script.
  - **Second attempt:** only the company part of that seed was run (`seed-company-only.py`: setup-wizard flag for the company, no `in_patch`, no fixture call).
  - **Result:** `test_payroll.py` and `test_change_history.py` **85 of 85 passed**; `test_vat.py::test_configuration_in_force_is_locked_on_every_path` passed too. These are the 86 tests of the 101 (§3.1) that depended on the fixture; the other 2 needed twob_ui. `HR-HLA-2026-00001` and `TB Standard Monthly TBT` were submitted by `hrm@policy.test`. The 3 Administrator refusals on that site come from the tests that check D18 on purpose (Payroll Entry submit, Salary Slip submit and cancel, over the web).
  - **Cleanup:** container (with its volume, `--rm`), site folder and scratch password removed. No password in the evidence. The 24 dev DBs were not involved.
- **Still open:** creating the second company on a fresh site still needs the setup-wizard flag in the console. This is test setup outside G56 and D18, but a fresh-site recipe without any console flag would be cleaner. Proposed as a separate small task.

### 15.5 State after this step

| Item | State |
|---|---|
| M1-A′ | ACCEPTED — DEV ONLY (D44); enabled on `g56-core-run1` only; uncommitted |
| G57 | ACCEPTED — DEV ONLY (D43); committed `6833f42`, pushed to `phase-1/sprint-1.3` |
| G56 gap | OPEN (M1-B′ not started) |
| Dev stack | running normally, scheduler on |
| Uncommitted | M1-A′ code and tests, G56 docs and evidence, `payroll_setup.py` (D-6) |
