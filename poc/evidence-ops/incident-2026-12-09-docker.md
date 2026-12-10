# Ops note: Docker Desktop stall and recovery (2026-12-09 → 2026-12-10)

| Time (UTC) | Action | Actual result |
|---|---|---|
| 12-09 ~12:19 | Started Docker Desktop (PO-authorized) | Engine up. Existing asptex, gold_ai and kip_tarozi containers auto-started through their restart policies. |
| 12-09 ~12:22 | `docker compose pull/up` for ERPNext | Image layers stuck at "Pulling fs layer". `busybox` also stuck. Direct HTTPS to the registry worked (7.6 MB/s), so the problem was inside Docker Desktop's proxy. |
| 12-09 ~13:00 | Graceful quit via `osascript 'quit app "Docker"'` | Docker Desktop hung mid-shutdown and the API returned HTTP 500. **No SIGKILL was used.** Work stopped and the PO was asked. |
| 12-10 04:05 | Checked state | Docker Desktop had finished quitting on its own (only `com.docker.vmnetd` left). Socket absent. |
| 12-10 04:06 | `open -a Docker` (graceful start) | Engine API responded after ~8 s (v29.4.3). |
| 12-10 04:06 | Inventory (see `docker-inventory-before.txt`) | 13 existing containers Up, healthy where a healthcheck exists. 18 volumes present. |
| 12-10 04:06 | PostgreSQL logs (read-only) | **All 3 instances logged "database system was not properly shut down; automatic recovery in progress", then "redo done" and "ready to accept connections".** The VM ended without a clean Postgres shutdown during the stalled quit. WAL crash recovery completed in < 0.05 s on each. |
| 12-10 04:07 | Read-only data check (`postgres-health.txt`) | asptex: 51 tables, 31 non-empty, 254 rows. goldai: 19 tables, 13 non-empty, 210,670 rows. kip_tarozi: 11 tables, 5 non-empty, 13 rows. Redis ×2: PONG. |
| 12-10 04:07–04:10 | Pulled ERPNext v16.62.0, MariaDB 11.8, Redis 6.2 | Completed in 2 m 46 s. |
| 12-10 04:10 | `docker compose -p twob-erpnext up -d` | Site `t1.localhost` created in 37 s. `/api/method/ping` → `{"message":"pong"}`. |
| 12-10 04:11 | Re-checked existing containers | All 13 still Up/healthy. `pg_isready` OK ×3. |

**Isolation of the PoC:** compose project `twob-erpnext`, its own network `twob-erpnext_frappe_network`, its own volumes `twob-erpnext_*`, and the port bound to `127.0.0.1:8090` only. No existing container, volume, network or configuration was stopped, removed or modified. Nothing was pruned.

**Limitation:** no row counts were captured before the incident, so I cannot prove that zero rows were lost. PostgreSQL's WAL recovery preserves all committed transactions; only work in progress at the moment of the stop could be lost. Each project owner should confirm their data looks as expected, especially `asptex` if it holds anything other than development data.
