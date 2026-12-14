# A5 rollout to the dev stack: what was applied, verification, rollback

Date: 2026-12-12. Approval: PO decision D22, "A5 dev rollout + A6 design". The approval covers the local
dev stack (`twob-dev`) only. Production, the PoC stacks and other projects were not touched. Background and measurements are in
[a5-db-audit-benchmark.md](a5-db-audit-benchmark.md).

## 1. What was applied

| Item | Before | After |
|---|---|---|
| Plugin load | `--plugin-load-add=server_audit` (load option `ON`) | the same plus `--server-audit=FORCE_PLUS_PERMANENT` |
| `server_audit_events` | `CONNECT,QUERY_DDL,QUERY_DML,QUERY_DCL` (**SELECT logged**) | `CONNECT,QUERY_DDL,QUERY_DML_NO_SELECT,QUERY_DCL` (D21) |
| `server_audit_excl_users` | `_d7a347acb5210d48,_65adf7b311889508` (the application users) | empty: **no user is excluded** |
| `server_audit_query_log_limit` | 1024 | 65535 |
| Rotation | 100 MB, 9 files (default) | 100 MB, 9 files (now explicit) |
| EVENT privilege of the application users | granted (part of `ALL PRIVILEGES`) | **revoked** on both site schemas |
| Monitoring | none | `twob_core.db_audit.scheduled_check`, hourly. Any drift goes to the Error Log ("2B DB audit configuration drift"). Auditors can call `twob_core.db_audit.check_config`. |

Files changed:
- `deploy/dev/compose.yml`: the db command.
- `deploy/dev/README.md` and `deploy/dev/.env.example`: `DB_AUDIT_EXCLUDE_USERS` removed; the local `.env` still contains the line, but it is unused.
- `apps/twob_core/twob_core/db_audit.py` and `hooks.py`: the monitor and its hourly job.

## 2. Order of execution (all verified)

1. **Pre-checks.** Git: `phase-1/sprint-1.3`, clean tree, HEAD `ea4ae4d`. DB inventory: users and grants, no events, `event_scheduler` OFF.
2. **Logical backup** of all databases as root, then a restore test in an isolated container (`--network none`). Evidence: `evidence/sprint-1.3/a5-rollout-backup-restore.txt`.
3. **EVENT dependency check.** Code search, plus the backup and migrate paths, plus the full API suite with EVENT revoked in the temporary bench. Evidence: `evidence/sprint-1.3/a5-rollout-event-verification.txt`.
4. **Monitor run on the old configuration.** It reported all 5 drifts, so it is not a check that always passes. Evidence: `evidence/sprint-1.3/a5-rollout-monitor.txt`.
5. **`REVOKE EVENT`** on both application users.
6. **Stopped only `twob-dev-db-1` and took a cold copy of the data volume.**
7. **Recreated only `twob-dev-db-1`** (`up -d --no-deps --force-recreate db`). The `twob-dev_db-data` volume was kept.
8. **Data check after the recreate:**
   - all 1,745 tables present;
   - row counts equal, except scheduler logs written since the backup;
   - `CHECKSUM TABLE` equal for GL Entry and Salary Slip;
   - the audit chain still has 22,030 entries.
9. **Monitor result:** `ok = True`.
10. **Tests:** migrate, backup, the full suite twice, and payroll with 200 slips. Evidence: `evidence/sprint-1.3/a5-rollout-test-run.txt`.

## 3. Backups made for this rollout (outside the repository, never committed)

Directory: `~/Documents/Projects/2B-backups/a5-rollout-20261212/` (mode 700)

| File | What | Check |
|---|---|---|
| `dev-all-databases.sql.gz` | `mariadb-dump --all-databases --single-transaction --routines --events --triggers --hex-blob`, taken as root before any change | `SHA256SUMS`, `gzip -t`; restored and compared |
| `dev-db-volume-cold.tar.gz` | Cold copy of the `twob-dev_db-data` volume, taken while the DB was stopped, after the REVOKE and before the recreate | `SHA256SUMS`, `gzip -t` |
| `compose.yml.before` | The dev compose file before the change | n/a |
| `source-rowcounts.tsv`, `restored-rowcounts.tsv`, `after-recreate-rowcounts.tsv` | Per-table row counts | compared |

## 4. Rollback

**Rollback has not been executed, because nothing required it.** The steps below are prepared. The backup they rely on has been restored successfully in isolation; the configuration rollback itself has not been rehearsed.

**Level 1: configuration only (data kept). Expected time: 2 minutes.**
1. Restore the old db command:
   ```sh
   git checkout ea4ae4d -- deploy/dev/compose.yml deploy/dev/README.md deploy/dev/.env.example
   ```
   Or copy `compose.yml.before` from the backup directory.
2. Recreate only the db container:
   ```sh
   docker compose -p twob-dev -f deploy/dev/compose.yml up -d --no-deps --force-recreate db
   ```
   `FORCE_PLUS_PERMANENT` cannot be undone at runtime. Recreating the container is the way to undo it.
3. Give EVENT back:
   ```sql
   GRANT EVENT ON `_d7a347acb5210d48`.* TO '_d7a347acb5210d48'@'%';
   GRANT EVENT ON `_65adf7b311889508`.* TO '_65adf7b311889508'@'%';
   ```
4. Turn off the monitor's hourly job by removing the `hourly` entry in `twob_core/hooks.py`. Otherwise it will report the old configuration as drift every hour.

**Level 2: data from the logical backup (overwrites current data; needs PO approval).**
1. Stop the dev application containers: backend, queues, scheduler and websocket.
2. Load the backup:
   ```sh
   zcat dev-all-databases.sql.gz | docker exec -i twob-dev-db-1 sh -c 'mariadb -uroot -p"$MYSQL_ROOT_PASSWORD"'
   ```
   This also restores the users and grants from the `mysql` schema.
3. Start the application containers again and run `scripts/test.sh`.

**Level 3: physical copy of the volume (destroys the current volume content; needs PO approval).**
1. Stop the db container.
2. Empty `twob-dev_db-data` and unpack `dev-db-volume-cold.tar.gz` into it. Use a temporary `mariadb:11.8` container with the volume mounted, then run `tar xzf`.
3. Start the db container and verify the row counts against `after-recreate-rowcounts.tsv`.

## 5. Things to know

- **EVENT comes back after a restore.** `bench new-site` and `bench restore` grant `ALL PRIVILEGES` again, which includes EVENT. The hourly monitor reports that. Revoke EVENT again after any site restore.
- **The monitor runs inside the database it checks.** A DB superuser can change the configuration and can also silence the Error Log. Independent detection is A6 (see [a6-audit-shipping-design.md](../architecture/a6-audit-shipping-design.md)).
- **The audit file now also holds the application users' writes.** At the rates measured in A5, rotation (100 MB × 9) keeps about 40 days for a small pilot site, but only about 9 days for a medium one. Until A6 ships the file off the server, older rotated files are lost when rotation runs.

> **Update 2026-12-12 (A6, D23):** the audit file moved to its own volume (`twob-dev_db-audit`,
> `/var/log/mysql/server_audit.log`). The pre-A6 file was kept unchanged in the data volume, and copied to
> `legacy/` in the new volume. `twob_core.db_audit` also expects this path and `general_log=OFF`.
