# A5: database audit of all DB users (MariaDB 11.8): inventory, coverage, benchmark

Status: **measurement and analysis only** (PO decisions D20 and D21, 2026-12-12).

> **Update 2026-12-12 (D22):** the recommended A5 configuration and REVOKE EVENT were rolled out to the
> **dev** stack and tested: see [a5-dev-rollout.md](a5-dev-rollout.md). The temporary bench was removed afterwards.
- The permanent A5 configuration is **not** applied. It needs a separate PO decision.
- The dev stack, the PoC stacks, production and other projects were not changed.
- All measurements ran in the temporary environment `twob-a5-bench`, which used a copy of the dev
  site database (`deploy/a5-bench/`).

## Summary

1. **Coverage.** All INSERT/UPDATE/DELETE/DDL statements in the measured workloads were logged: the API suite, payroll, migrate and the micro-benchmark, from all DB users including the application user. Their counts equal the server's counters exactly. SELECT is not logged.
2. **Gap:** CREATE/ALTER/DROP EVENT is not logged.
3. **Performance:** no measurable throughput or latency impact. DB CPU is about +0.5 points. The extra disk writes equal the audit volume.
4. **Volume:** about 520 B per write statement. That forecasts ≈ 25 MB/day for a small pilot site and ≈ 110 MB/day for a medium one (§4).
5. **Security:** the application user cannot disable, redirect or read the audit. Root can, even with `FORCE_PLUS_PERMANENT`, which only blocks uninstalling the plugin. Changing `server_audit_events` is a silent bypass. Making that detectable needs A6 (off-server copies) and variable monitoring.


## 1. DB user inventory (dev stack, read-only, 2026-12-12)

Server: MariaDB 11.8.10. Binary log off, `event_scheduler` off, `secure_file_priv` empty.

| Account | Host | Class | Privileges | Used by |
|---|---|---|---|---|
| `_d7a347acb5210d48` | `%` | **Application** (site `dev.localhost`) | `ALL PRIVILEGES` on its own schema only (includes DDL, TRIGGER, EVENT, CREATE ROUTINE, LOCK TABLES); no global privilege | Web workers, queue workers, scheduler, **`bench migrate`** (schema changes), **`bench backup`** (mysqldump) |
| `_65adf7b311889508` | `%` | Application (site `vanilla.localhost`, the ERPNext control site) | Same, on its own schema | Control-site tests |
| `root` | `localhost`, `%` | **Superuser** | `ALL PRIVILEGES ON *.* WITH GRANT OPTION`, `PROXY` | `bench new-site` / `restore` / `drop-site`; my read-only dumps and inventory; DB audit tests |
| `healthcheck` | `127.0.0.1`, `::1`, `localhost` | Monitoring | `USAGE` only (can connect) | Container health check every 5 s |
| `mariadb.sys` | `localhost` | System | `SELECT, DELETE ON mysql.global_priv`; account locked | MariaDB internals (definer of `mysql.user` view) |

Findings:
- **There is no separate migration or maintenance account.** Frappe runs migrations and backups as
  the application user, so schema changes come from the same identity as the application. In the
  audit log a migration is therefore indistinguishable from the application except by its content
  and timing.
- **`root@'%'` accepts superuser logins from any host on the Docker network.** For production this
  should be limited to `localhost` or a bastion host (proposed for A7).
- **The application user can create triggers, events and stored procedures in its own schema**
  (`ALL PRIVILEGES` on the schema). Section 6 covers what that means for the audit.

## 2. Audit coverage matrix (D21 configuration: `CONNECT, QUERY_DDL, QUERY_DML_NO_SELECT, QUERY_DCL`, no excluded users)

| Action | Application user | Migration (= application user) | Superuser (root) | Health check |
|---|---|---|---|---|
| Connect / disconnect, including failed logins | ✅ | ✅ | ✅ | ✅ (every 5 s) |
| INSERT / UPDATE / DELETE / REPLACE | ✅ statement text | ✅ | ✅ | n/a |
| TRUNCATE | ✅ (logged as DDL) | ✅ | ✅ | n/a |
| CREATE / ALTER / DROP of tables, views, triggers, procedures, functions | ✅ (tested) | ✅ | ✅ | n/a |
| CREATE / ALTER / DROP **EVENT** | ❌ **not logged** (tested twice; `QUERY_DDL` does not cover event DDL) | ❌ | ❌ | n/a |
| GRANT / REVOKE / CREATE USER / SET PASSWORD | ✅ (refused for this user, but logged with its error code: GRANT 1045, CREATE USER 1227; tested) | ✅ | ✅ | n/a |
| SELECT | ❌ not logged (D21) | ❌ | ❌ | ❌ |
| DML **inside** a stored procedure | ✅ logged as its own line (before the `CALL` line); tested | ✅ | ✅ | n/a |
| DML inside a trigger or an event body | ⚠️ not tested (the trigger probe had no DML; the scheduler is off, so events never run) | ⚠️ | ⚠️ | n/a |
| `SET GLOBAL server_audit_*`, `sql_log_off`, `UNINSTALL PLUGIN`, `event_scheduler=ON` | refused (1227 / 1142); the refused attempt is **not** logged | refused | ⚠️ **possible**: see section 6 | n/a |
| Changes made outside SQL (file system, container shell) | n/a | n/a | ❌ not visible to the plugin | n/a |
| Statement longer than `server_audit_query_log_limit` (1024 bytes) | ⚠️ truncated | ⚠️ | ⚠️ | n/a |

A5 ends at "every DB change by every DB user is written to a local audit file". A6 (the off-server
checkpoint) is what makes the evidence survive a superuser who can switch off, redirect or edit
that file. Section 7 draws the boundary.

## 3. Benchmark (temporary `twob-a5-bench`, D21 configuration)

Raw data:
- `evidence/sprint-1.3/a5-benchmark.jsonl`: main run, harness v1.
- `evidence/sprint-1.3/a5-benchmark-v2.jsonl`: follow-up runs, harness v2, which counts rotation by inode and has a CSV-aware parser.

"Audit off" means `SET GLOBAL server_audit_logging=OFF` on the same server. Everything else is identical.

| Phase | Audit | Time | Exit code | Audit bytes | DB CPU avg | DB block writes | Logged writes = server counters |
|---|---|---|---|---|---|---|---|
| Idle, 600 s | on | 600 s | n/a | 44,049 (≈ 6.3 MB/day) | 0.5 % | 0.2 MB | 30 UPDATE = `Com_update` 30 |
| Idle, 300 s | off | 300 s | n/a | 0 | 0.5 % | 0.05 MB | n/a |
| API suite, run 1 | off | 66.3 s | **1** ¹ | 0 | 15.3 % | 5.7 MB | n/a |
| API suite, run 1 | on | 64.8 s | 0 | 4,950,498 | 15.9 % | 10.2 MB | INSERT 2652 / UPDATE 4442 / DELETE 1494 / DDL 2: all equal |
| API suite, run 2 | off | 64.8 s | **1** ¹ | 0 | 15.7 % | 5.7 MB | n/a |
| API suite, run 2 | on | 65.2 s | 0 | 4,950,500 | 16.2 % | 10.2 MB | equal (as run 1) |
| Payroll, 200 slips (hire, run, post, cancel) | off | 78.8 s | 0 | 0 | 19.4 % | 7.8 MB | n/a |
| Payroll, 200 slips | on | 87.1 s ² | 0 | 8,997,556 | 20.1 % | 16.9 MB | INSERT 4067 / UPDATE 9299 / DELETE 3614: all equal |
| `bench migrate` | on | 4.8 s (v2: 3.2 s) | 0 | 576,763 | 7.0 % | 0.7 MB | INSERT 812 / UPDATE 24 / DELETE 116: all equal ³ |
| Micro-benchmark v1 (`mariadb-slap`) | both | – | **1** ⁴ | – | – | – | **invalid run** |
| Micro-benchmark v2, 72,003 writes, 8 clients | off | 0.585 s / 0.591 s per pass | 0 | 0 | – | 20 / 57 MB ⁵ | n/a |
| Micro-benchmark v2 | on | 0.603 s / 0.580 s per pass | 0 | 11,813,868 (164 B per statement) | – | 23 / 29 MB ⁵ | 24,000 each of INSERT/UPDATE/DELETE: equal |
| API suite, query log limit 1024 (v2) | on | 68.5 s | 0 | 4,971,543 | 16.1 % | – | equal; **231 of 8,590 statements (2.7 %) truncated** |
| API suite, query log limit 65,535 (v2) | on | 69.5 s | 0 | 5,873,038 (**+18 %**) | 17.8 % | 11 MB | equal; 3 statements still truncated |

Notes:
1. **The audit-off suite failed exactly one test, both times:** `test_direct_database_access_is_written_to_the_db_audit_log`. This is the expected result, since that test checks that the audit is on. All other tests passed.
2. **The payroll on/off gap (+8.3 s) is not conclusive.** The runs were sequential, and the database grew by 200 employees between them. Repeated alternating runs are needed before attributing this to the audit. DB CPU differed by only 0.7 points.
3. **Migrate completeness.** Every statement migrate executed appears in the log, and the counts match `Com_*` exactly. One `FAILED_CONNECT` (code 1158) came from an unauthenticated probe connection during start-up, and it was logged as well.
4. **The v1 micro-benchmark failed with "No database selected".** The pre-query ran before the schema was chosen. It is kept in the raw data as a failed run and was replaced by v2, which uses a schema-qualified table.
5. **Block-write numbers in the micro-benchmark are dominated by InnoDB flush timing,** and are noise at this size.

**Completeness verdict.** In every measured phase, the number of INSERT, UPDATE, DELETE and DDL statements in the audit log equals the server's own counters. No data change was missed, apart from the EVENT DDL gap in §2, which is not exercised by the workload.

## 4. Volume and disk forecast

Measured unit sizes, at query log limit 1024:
- **Per write statement: ≈ 520 B** (payroll 511 B, suite 540 B), or ≈ 640 B with limit 65,535.
- **Per DB connection: ≈ 160 B** for its CONNECT and DISCONNECT lines. Frappe opens a connection for every web request: 1,933 in one suite run.
- **Baseline: ≈ 6.3 MB/day** from the health check, the scheduler and idle connections.
- **Per business document: about 20–40 KB.** Assumption: 40–80 write statements per submitted document with child rows, GL, stock ledger, versions and logs. The measured payroll cycle is 85 write statements, about 45 KB, per employee. These per-document figures must be re-measured on pilot data.

| Scenario (one site) | Documents/day | Web requests/day | Per day | Per month | Per year | Kept locally with 100 MB × 9 rotation |
|---|---|---|---|---|---|---|
| Small pilot | 500 | 20,000 | ≈ 25 MB | ≈ 0.75 GB | ≈ 9 GB | ≈ 40 days |
| Medium | 3,000 | 100,000 | ≈ 110 MB | ≈ 3.4 GB | ≈ 41 GB | ≈ 9 days |
| Large | 15,000 | 400,000 | ≈ 520 MB | ≈ 16 GB | ≈ 190 GB | ≈ 2 days |

- **Query log limit 65,535** adds about 18 % to the statement part, and removes the truncation of long statements.
- **Compression:** gzip compressed the bench log 17×. That mix is repetitive, so assume at least 8× for archived logs. A medium site would then need about 5 GB per year archived.
- **Rotation deletes the oldest file silently.** Whatever has not been shipped off the server (A6) when the 10th file opens is lost. Shipping must be continuous, or the local window has to be sized to cover the longest possible shipping outage.

## 5. Performance impact

- **Throughput and latency: no measurable impact.**
  - API suite with 8.6k writes and 116k SELECTs per run: 65.55 s average with audit off, 65.0 s with it on.
  - Micro-benchmark with 72k writes from 8 clients: no difference beyond run-to-run noise (≤ 3 %).
- **DB CPU:** about +0.5 points (15.5 % → 16.0 %) in the API suite.
- **Disk writes: +4.5 MB per suite run, equal to the audit file growth.** This is the real cost. It scales linearly with the volume in §4.
- **Not settled:** the payroll difference (see §3, note 2). It should be confirmed with alternating repeated runs during the implementation.
- **SELECT is not logged.** It is 87 % of all statements (116k of 133k in the suite), so excluding it is what keeps the volume and the overhead small.

## 6. Security analysis (only in `twob-a5-bench`)

Evidence:
- `evidence/sprint-1.3/a5-security-checks.txt` (verified addendum at the end);
- `evidence/sprint-1.3/a5-force-plus-permanent.txt`;
- `evidence/sprint-1.3/a5-security-checks-v1-DISCARDED.txt`.

**Invalid first run, kept for transparency.** The first version of the check script used `a && b || c`. When the application user was correctly refused, that construct re-ran the same statement as root. This contaminated the bench:
- the application user received SUPER;
- a probe user was created;
- the event scheduler was switched on;
- the plugin was uninstalled and reinstalled;
- a probe file was written.

Its results are invalid. Everything was reverted, the clean state was verified (grants, users, variables, plugin, files), and the script was fixed and re-run. The automatic "in audit log" counter was also unreliable, because the log stores quotes as `\'`. Every result below was confirmed by reading the actual audit lines.

**Application user (the identity used by the web server, workers, scheduler, migrate and backup)**

| Attempt | Result | In the audit log |
|---|---|---|
| Turn auditing off, exclude itself, `sql_log_off`, uninstall the plugin, enable the event scheduler | **refused** (1227 / 1142) | no: refused SETs are not logged |
| Read the audit file (`LOAD_FILE`), write files (`INTO OUTFILE`) | **refused** (no FILE privilege) | no (SELECT is not logged by design) |
| GRANT itself rights, CREATE USER | **refused** | **yes**, with the error code |
| TRUNCATE, CREATE PROCEDURE + CALL, CREATE TRIGGER, INSERT | allowed (own schema) | **yes**; the INSERT inside the procedure is logged separately |
| **CREATE / ALTER / DROP EVENT** | allowed (it has EVENT on its schema) | **no: coverage gap** |
| SELECT | allowed | no (as required) |

**Verdict:** the application user cannot switch off, redirect, read or tamper with the audit. Its only unlogged change path is EVENT DDL. Events cannot run while `event_scheduler` is OFF, and this user cannot turn the scheduler on.

**Superuser (root), default plugin load**

| Attempt | Result | In the audit log |
|---|---|---|
| Exclude itself (`excl_users='root'`) | allowed | the SET is logged; **its DML afterwards is not** |
| Turn auditing off / on | allowed | both SETs logged; **DML while off is not** |
| Redirect the file to `/tmp` | allowed | the SET is logged; **DML goes only to the new file** |
| `UNINSTALL PLUGIN` / `INSTALL SONAME` | allowed | **neither is logged** |
| Read the audit file | possible (FILE privilege, empty `secure_file_priv`); NULL in the test only because the 60 MB file exceeds `max_allowed_packet` | n/a |
| Truncate or edit the file from an OS / container shell | possible | invisible to the plugin |

**Superuser with `--server-audit=FORCE_PLUS_PERMANENT`** (separate test)

| Attempt | Result | In the audit log |
|---|---|---|
| `UNINSTALL PLUGIN` / `UNINSTALL SONAME` | **refused**: ERROR 1702 "force_plus_permanent and can not be unloaded" | the refused attempt is not logged |
| Turn auditing off | **still allowed** | the SET is logged; DML while off is not |
| Redirect the file | **still allowed** | the SET is logged; DML only in the new file |
| Exclude root | **still allowed** | the SET is logged; DML not |
| `server_audit_events='CONNECT'` | **still allowed** | **the change is not logged at all**, nor is the DML after it, nor the change back: a **silent** bypass |
| Restart with other options | possible for anyone controlling the container or host | the restart shows as a gap |

**Conclusions**
1. `FORCE_PLUS_PERMANENT` closes only plugin removal. Root can still blind the audit, and changing `server_audit_events` does so **without leaving a trace**.
2. **No configuration inside MariaDB protects the audit from root or from the host administrator.** Only shipping the log off the server, plus independent monitoring of the plugin variables, makes tampering detectable. That is A6 and the monitoring in §9.
3. **The end state was verified after every test:** plugin ACTIVE, D21 variables, empty `mysql.plugin`, application grants limited to its own schema, no probe users or files.

## 7. A5 / A6 boundary

| | A5 (this task) | A6 (next task) |
|---|---|---|
| Goal | Every data change and every schema or privilege change by every DB user is recorded, with the user, host, time, statement text and result code. | The record cannot be silently rewritten or removed, even by a DB superuser or the host administrator. |
| Mechanism | MariaDB `server_audit` on the DB server, written to a local file with size-based rotation. | Copies leave the server continuously, to syslog or a log shipper going to a separate host or write-once storage. Signed or hashed checkpoints of the audit file and of the application audit chain (G24) are stored off-server and compared daily. |
| Protects against | Undetected changes by the application identity, by migrations and by maintenance accounts. Ordinary misuse. | A superuser who disables, redirects, truncates or edits the local file. Loss of the DB host. |
| Does not protect against | A superuser or the OS root (section 6). | Changes the attacker makes before the first shipment (the window is bounded by the shipping interval). |

## 8. Alternatives considered

| Option | Data changes by all users | User attribution | SELECT excluded | Superuser bypass | Cost / impact | Verdict |
|---|---|---|---|---|---|---|
| **A. `server_audit`, D21 events (recommended)** | Statement text (not row images); inner statements of procedures are logged; EVENT DDL is not | ✅ user, host, connection | ✅ | can switch off or redirect, but the switch itself is logged; needs A6 | see benchmark | Recommended, with A6 |
| B. Binary log (ROW format, `binlog_annotate_row_events`) | ✅ every row change, including those made by triggers and routines | ⚠️ only through the annotated statement and thread id, not per row | ✅ | `SET sql_log_bin=0` (superuser), `PURGE BINARY LOGS` | Disk similar to or larger than A; also enables point-in-time recovery | Complement for recovery, not a replacement for A |
| C. Audit triggers into audit tables | ✅ row images | ⚠️ `CURRENT_USER()` only | ✅ | the application user itself can drop the triggers (it has `ALL` on its schema) | Heavy write amplification; maintenance burden on about 900 tables | Rejected |
| D. Application-level only (Frappe Version, 2B hash chain) | ❌ only changes made through the application | ✅ application user | ✅ | any direct DB access bypasses it | already in place | Not sufficient for A5 |
| E. Proxy (for example MaxScale) query logging | ✅ for traffic through the proxy | ✅ | configurable | direct connections bypass it | extra component; licence (BSL) | Rejected for now |

## 9. Technical plan for implementing A5 (needs separate PO approval)

1. **Configuration in `deploy/dev/compose.yml`, and later in the production template:**
   - `server_audit_events = CONNECT,QUERY_DDL,QUERY_DML_NO_SELECT,QUERY_DCL`
   - `server_audit_excl_users` empty
   - `--plugin-load-add=server_audit` with **`--server-audit=FORCE_PLUS_PERMANENT`**, so that the
     plugin cannot be uninstalled at runtime
   - rotation size and rotations derived from the volume in section 4. Dev: 100 MB × 9. Production:
     at least 14 days of local retention at the site's measured rate.
   - `server_audit_query_log_limit = 65535` (+18 % volume; truncation falls from 2.7 % to almost zero)
   - **EVENT gap:** `REVOKE EVENT` on the site schema from the application user. Frappe uses its own
     scheduler, not MariaDB events; this must be confirmed in the implementation tests. Keep
     `event_scheduler=OFF`, and alert on any row in `information_schema.EVENTS`.
2. **Dev rollout:** recreate the dev DB container (the data volume is kept); a one-off backup first.
   The DB audit test (`test_direct_database_access_is_written_to_the_db_audit_log`) is extended:
   - the application user's DML is logged;
   - SELECT is not logged;
   - the application user cannot change the audit;
   - the plugin cannot be uninstalled.
3. **Separate maintenance identity (proposal):** a `twob_maint` account for backups and restores
   with only the privileges it needs. Only provisioning keeps using root. Production root is limited
   to `localhost` (with A7).
4. **Monitoring:**
   - a daily job reports the log size, a rotation that is about to discard unshipped files, and
     whether `server_audit_logging` is ON;
   - an alert if the plugin variables differ from the template. **`server_audit_events` must be
     checked explicitly**, because changing it is not logged (§6);
   - the check runs from outside the DB host (with A6), so a root user cannot also silence the monitor.
5. **A6 follows:** ship the audit file off the server (syslog or a shipper), and keep off-server
   checkpoints of both the audit file and the application hash chain (G24).
6. **Root:** limit `root` to `localhost` (with A7). Today `root@%` exists in dev.
7. **Effort:** about 1–1.5 days for the configuration, REVOKE EVENT, tests and monitoring check. A6 is
   estimated separately.

## 10. Recommendations and open decisions

**A5 (recommended for approval, as configuration only)**
- D21 events, no excluded users, `FORCE_PLUS_PERMANENT`, query log limit 65,535, rotation sized per §4.
- Close the EVENT gap with `REVOKE EVENT` and a monitored `event_scheduler=OFF`.
- Extend the DB audit test as in §9.2, plus an EVENT check.
- Monitor the plugin variables, including `server_audit_events`.
- Roll out on dev first. Production follows only with the production template (Phase 4 / A7).

**A6 (separate decision; it is what addresses the superuser risk)**
- Continuous off-server shipping of the audit file to syslog or a shipper.
- Off-server checkpoints (hashes) of the audit file and of the application hash chain (G24), with a daily comparison.
- Local development can use a second local container as the "remote". **Production needs a separate host or write-once storage, which is a D8 cost request.**

**Open issues**

| # | Issue | Proposed handling |
|---|---|---|
| 1 | Root can blind the audit; changing `server_audit_events` is silent | A6 + external variable monitoring; root only on `localhost` |
| 2 | EVENT DDL is not logged | `REVOKE EVENT` + scheduler OFF + `information_schema.EVENTS` alert (A5) |
| 3 | No separate maintenance identity (migrate and backup run as the application user) | `twob_maint` proposal (§9.3), decide with A7 |
| 4 | Per-document volume is an estimate | Re-measure on pilot data (Phase 2) |
| 5 | Payroll on/off difference not settled | Alternating repeated runs during the A5 implementation |
| 6 | Refused tampering attempts by the application user are not logged | Accept: they are refused; the attempt is visible only in the application logs |
| 7 | Dev's current audit still logs SELECT (`QUERY_DML`) | Fixed by the A5 rollout, if approved |

**Product Owner decisions needed**
1. Approve the A5 configuration above for **dev** (this recreates the dev DB container; the data volume is kept and a backup is taken first)?
2. Approve `REVOKE EVENT` for the application user?
3. Start A6 next, local design first, with the production storage request coming later through D8?
4. Remove the temporary `twob-a5-bench` environment now? It was verified to be A5-only (`bench.sh check`).
