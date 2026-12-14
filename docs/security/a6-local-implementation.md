# A6 local implementation: off-server audit shipping, signed checkpoints, end-to-end heartbeat

Date: 2026-12-12, test results 2026-12-14. Approval: PO decision D23 (local implementation approved).

Status: **implemented and tested on the local dev stack. Not production-ready.**
- Production needs a real separate host, write-once storage and a D8 cost approval.
- No production change was made, nothing was pushed, and no paid service is used.

Design: [a6-audit-shipping-design.md](../architecture/a6-audit-shipping-design.md).
Code: `deploy/audit-vault/`. Tests: `tests/a6/` (`scripts/test-a6.sh`).

## 1. What runs

The compose project is `twob-audit`.

| Component | Role | Network | Data |
|---|---|---|---|
| `shipper-dev` | DB side. Reads the dev DB audit volume **read-only**, as the mysql user. Follows rotation by identity (inode + first line). Keeps a **disk spool** written in the same transaction as the read position; spool rows are removed only after the vault acknowledges them. | `transport` (internal) | `shipper-dev-data` |
| `vault` | Append-only ingest over **mTLS**. Immutable line store. Deterministic hash-chained segments. Monitoring and alerts. Retention. | `transport`, `vault-net` (both internal) | `vault-data` |
| `signer` | **The external key.** Generates its Ed25519 key itself; the key never leaves. Assigns and chains checkpoints, keeps its own copy, and **refuses head regression and forks**. | `vault-net` only | `signer-data` |
| `checker` | Vault side. Runs the heartbeat end to end, checks the DB audit configuration from outside, and checks the application chain head (G24). | `transport`, dev DB network | `checker-data`, `checker-secrets` |
| `shipper-lab` | A test stream for destructive file scenarios, so the dev audit file is never damaged. | `transport` | `lab-audit` |
| `pki` (one-off) | Local CA. Each component's key is written only into that component's volume. | none | `pki-*` |

Hardening applied to every container:
- read-only root filesystem;
- `no-new-privileges`;
- all capabilities dropped;
- non-root users (10001; the dev shipper runs as 999 so it can read the audit files).

**Changes in dev (D23):**
- The audit file moved to its own volume, `twob-dev_db-audit`, at `/var/log/mysql/server_audit.log`. The shipper therefore has no access to the InnoDB files.
- The pre-A6 audit file was copied unchanged to `legacy/server_audit-pre-a6-20261212.log` (SHA-256 identical) and shipped once.
- New DB objects:
  - schema `twob_audit` with the `heartbeat` table and a test table, `chain_probe`;
  - account `twob_checker` with `INSERT` on `heartbeat`, `SELECT` on `chain_probe`, and `SELECT` on only 4 columns of `tabTwoB Approval Log` (name, entry_hash, prev_hash, creation).
- The A5 monitor (`twob_core.db_audit`) now also expects that file path and `general_log=OFF`.
- A fresh logical backup was taken before the db container was recreated: `~/Documents/Projects/2B-backups/a6-setup-20261212/`.

## 2. How each PO requirement is met

| PO requirement | Implementation | Test (all in `tests/a6/`) |
|---|---|---|
| The vault is separate from the DB server | Separate compose project; internal networks. The vault and the signer cannot reach the DB; the shipper and the checker cannot reach the signer. Separate volumes; the shipper has a read-only audit mount. **Local limit: same laptop.** | `test_networks_and_keys_are_separated` |
| Records cannot be changed or deleted | The API has no update or delete (405). Certificates are bound to their stream (403). Every SQLite table refuses UPDATE and DELETE through triggers. Line content can be removed only by a retention purge, after an append-only purge record exists. | `test_api_has_no_update_or_delete_...`, `test_vault_storage_is_append_only` |
| Every segment is hash-linked, and checkpoints are signed with an external key | `line_hash` → `seg_hash` → `chain_hash` per stream. The signer signs `{seq, prev, heads}` hourly (30 s locally) and keeps its own copy. Verification uses the pinned public key. | `test_live_vault_verifies_against_the_external_signer`, `test_tampering_is_detected_at_every_level` (content only; content + hash; full internal rebuild → only the external signature reveals it) |
| The heartbeat proves receipt in the vault, as an audit record | The checker announces seq and nonce to the vault, then runs `INSERT ... VALUES (seq, SHA2('<nonce>',256), NOW(6))`. The DB stores only the digest, so the nonce exists only in the audit line. The vault matches the nonce. **The checker counts a heartbeat only when the vault confirms the line arrived.** A successful INSERT is not enough. | `test_heartbeat_is_confirmed_by_the_vault_not_by_the_db` |
| `server_audit_events` change (the PO's key case) | The INSERT succeeds and the row is in the DB, but the vault never receives the line: `heartbeat_missing`. The external configuration check raises `config_drift`. | `test_events_change_is_detected_by_the_missing_heartbeat` |
| Other blinding | Logging OFF, redirect to another file, the checker user excluded: each gives `heartbeat_missing` + `config_drift`. | `test_audit_switched_off_...`, `test_audit_redirected_...`, `test_checker_db_user_excluded_...` |
| Each fault detected separately | **Interruption:** `silence`, `shipper_silent`, `checker_silent`, `heartbeat_missing`. **Delay:** `heartbeat_late`, `ship_lag`, `spool_high`. **Duplication:** `duplicate_lines` (counted, not stored), `heartbeat_duplicate`. **Lost sequence:** `offset_gap` (per file), `heartbeat_seq_gap`. **Hash mismatch:** `hash_conflict` / `hash_conflict_line` (different content for a stored offset), `checkpoint_mismatch`, plus the verification problems. **Also:** `truncation`, `file_replaced`, `file_lost`, `heartbeat_unknown` (forged nonce), `vault_behind_checkpoint`, `checkpoint_failed`, `app_chain_rewrite`, `app_chain_shrink`. | `test_late_heartbeat_...`, `test_issued_but_never_written_heartbeat_...`, `test_replay_resends_everything_but_duplicates_are_only_counted`, `test_missing_offsets_are_a_gap_until_filled`, `test_different_content_for_a_stored_offset_is_refused`, `test_truncation_...`, `test_forged_heartbeat_lines_are_flagged` |
| Vault outage: no loss, queued | The shipper's disk spool; at-least-once delivery; the vault removes duplicates by (file, offset). | `test_vault_outage_is_queued_and_replayed_without_loss` (15 markers written while the vault was down; all arrived; no gap) |
| Recovery and replay | `vaultctl backup` (consistent online copy). After a restore from an older backup: `vault_behind_checkpoint`; **the signer refuses to sign the rolled-back head**; `shipper.py replay` re-sends from the source; deterministic segments rebuild the same hashes; all old signatures verify again. | `test_restore_from_an_older_backup_then_replay_verifies_the_old_signatures` |
| G24: rewrite of the application chain | The checker pulls the head and re-checks earlier heads; the entry count must never drop. | `test_rewritten_application_chain_is_detected` (on `twob_audit.chain_probe`, never on the real chain) |
| Retention: 5-year default, 12-month technical category, legal hold | §4 | `test_retention_categories_hold_and_purge_on_a_copy` |

## 3. Differences from the design document (reported, not hidden)

1. **Shipper.** A small Python shipper (`shipper.py`) is used instead of Vector. It gives exact control of offsets, the spool and replay, which the tests need, and it adds no new dependency. Vector or Fluent Bit stay options for production; that choice must be re-evaluated before production.
2. **Signer.** The signer is a separate service, not a key inside the vault. This meets the PO's "external key" requirement. It also refuses to sign a regressed or forked head, a protection found while writing the restore test.
3. **Application chain checks** use a DB account with 4-column SELECT rights, not an API token, because an API token would need a governed access change.
4. **Local timings** are shorter than production so that the tests run in minutes:

   | Setting | Local | Production proposal |
   |---|---|---|
   | heartbeat | 20 s | 60 s |
   | OK limit | 15 s | 30 s |
   | missing | 60 s | 120 s |
   | silence | 60 s | 120 s |
   | checkpoint | 30 s | 3600 s |

5. **The heartbeat to the DB is not encrypted** (the dev DB has no TLS). With network access, the nonce could be sniffed. Production: TLS to the DB.

## 4. Retention policy (initial, PO decision D23; final table after legal and accounting review)

Each line is categorised when it arrives (`common.category_of`):

| Category | What | Kept until |
|---|---|---|
| `accounting` (**default**) | Every data change by the application DB users that is not in the technical list below: documents, ledger, approvals, payroll | 31 December of the event year **+ 5 years** |
| `security` | Every statement and connection of root, maintenance or unknown accounts; every DDL/DCL/`SET GLOBAL`; failed logins; lines that cannot be parsed | 31 December of the event year **+ 5 years** |
| `technical` | Connect and disconnect of the application and health-check accounts; writes to a fixed list of diagnostic tables (scheduler and error logs, sessions, search index, email queue, heartbeat, ...) | **12 months** after the event |
| Legal hold | `vaultctl hold <category|all> <from> <to> <reason>`; ends only with `vaultctl release` (append-only) | Until released. Never purged automatically, also after the retention period. |

- **Purge is never automatic.** `vaultctl purge --as-of ... --execute` removes only the line *content*, and only from sealed segments. Hashes stay, so the chain and every signature still verify after a purge (tested).
- **Unknown content defaults to 5 years.**
- **Basis:** the 5-year period follows the PO's reference to 3538 Nizom band 26 ("at least 5 years after the reporting year"). This is an initial policy, not a legal opinion.

## 5. Measured (local)

- **Ingest:**
  - legacy file: 45.8 MB, 248,499 lines, 1,398 segments of 32 KB, shipped in seconds;
  - categories: technical 162,340, accounting 49,292, security 36,875.
- **Heartbeat end to end** (DB → audit file → shipper → vault → checker): 0.2–1.3 s while normal.
- **Full verification of the whole vault** (about 250k lines): a few seconds.

### Test results (2026-12-14)

| Run | Result |
|---|---|
| A6 runs 1 and 2 | **21 passed, 1 failed** in each: `test_rewritten_application_chain_is_detected` |
| A6 runs 3 and 4 (after the test fix) | **22 passed, 0 failed** in each |
| A6 runs 5 and 6 (consecutive, **final code**, after the acknowledgement fix) | **22 passed, 0 failed** in each (about 12 minutes per run); the DB audit was back in its approved state after each |
| Main suite (`scripts/test.sh`, after run 4) | 33 + 4 in-bench tests OK; API 154 passed, 23 skipped (22 A6 tests that run only through `scripts/test-a6.sh`, 1 on-demand payroll scale test), 0 failed |

- **Failure in runs 1 and 2: the test, not the vault.** Every run used the same source name, `probe`. The vault keeps earlier heads, so it correctly reported a rewrite when the next run restarted the probe table. Each run now uses a new source name. No assertion was removed or relaxed.
- **Unplanned recovery check:** the machine was off for about 42 hours (12 to 14 December), and the first logs of these runs were lost with the temporary folder. After the restart the vault verified completely (266,319 lines, 1,609 segments, 69 checkpoints) and reported no new alert.
- **Defect found in the vault and fixed: acknowledgements did not hold.** The monitor raised an acknowledged `heartbeat_seq_gap` again within seconds, for 24 hours, so a new real gap could have been lost among old ones. An acknowledged heartbeat number now stays closed, while a new missing number is still reported. Conditions that continue (for example `config_drift`) are still raised again. The new check in `test_issued_but_never_written_heartbeat_is_a_sequence_gap` failed on the old code and passes on the new code.
- **Alerts:** every open alert was a `heartbeat_seq_gap` raised during a test run. All were acknowledged with that reason, and none is open now.
- **Evidence:** `evidence/sprint-1.3/a6-*`. The two failed runs are kept as `a6-run1-FAILED.log` and `a6-run2-FAILED.log`.

## 6. Known limits (production work, D8)

| # | Limit | Production answer |
|---|---|---|
| 1 | Everything runs on one machine. A host root controls the vault and the signer too. | Separate host for the vault; the signer key in a separate trust domain (an HSM or the security officer's machine); write-once storage |
| 2 | A host root who steals the shipper certificate could inject forged lines. Forged heartbeats are flagged (unknown nonce), and conflicting offsets are refused, but new fake lines in a new file would be accepted. | Per-host certificates on a separate machine; the vault accepts only the expected streams and files; alert on unexpected new files |
| 3 | A restored vault loses the alerts written after the backup | Second copy of the vault (daily) to a different location (D8) |
| 4 | Alerts are rows in the vault plus container logs. Nobody is notified. `vaultctl summary` lists open *conditions* only; single events (`hash_conflict`, `app_chain_rewrite`, `truncation`, ...) appear only in `vaultctl alerts`. | Mail or chat notification to the security officer |
| 5 | The heartbeat to the DB has no TLS | DB TLS |
| 6 | The window before the first shipment: lines written and destroyed within about 1 s | Accepted (documented) |
| 7 | The lab stream holds test data | Remove the lab stream in production |
| 8 | **No compression.** The vault database is about 2.9 × the raw log (153.6 MB for 52.6 MB), while the design assumed 1/8. | Store sealed segments as compressed blocks, then repeat the tamper, restore and purge tests. Cost effect: [D8 estimate](../architecture/a6-d8-cost-estimate.md) |

## 7. Operations

```sh
deploy/audit-vault/setup.sh                                    # idempotent setup / start
docker exec twob-audit-vault-1 python vaultctl.py summary      # streams, segments, heartbeats, open alerts
docker exec twob-audit-vault-1 python vaultctl.py verify       # full verification against the signer
docker exec twob-audit-vault-1 python vaultctl.py alerts --since 0
docker exec twob-audit-vault-1 python vaultctl.py ack <kind> <key> <who> "<reason>"
docker exec twob-audit-vault-1 python vaultctl.py backup /vault-data/backup-$(date +%F).sqlite
docker exec twob-audit-shipper-dev-1 python shipper.py replay  # after a vault restore
scripts/test-a6.sh                                             # A6 integration tests (blinds the dev audit briefly)
```

**Rollback of the dev change:**
1. `git checkout 8115089 -- deploy/dev/compose.yml`, then `docker compose -p twob-dev -f deploy/dev/compose.yml up -d --no-deps --force-recreate db`. The audit file goes back into the data volume.
2. Revert the `server_audit_file_path` and `general_log` expectations in `twob_core/db_audit.py`.
3. `docker compose -p twob-audit -f deploy/audit-vault/compose.yml down`. Add `-v` only with approval: it destroys the vault and the signer key.
