# G56 M4 — Performance measurement report (copy site, dev only)

| | |
|---|---|
| Status | **Time results ACCEPTED FOR DEV (D49, M4-1); storage criterion OPEN (M4-2).** M4 as a whole is not accepted. The criteria used are the proposal of plan §7 (M3, TECHNICAL RECOMMENDATION, not approved) |
| Scope | Performance part of M4 only. The regression and security part of M4 was not repeated on the copy site (see §9) |
| Code | `7d6ae71` (M1-A′ + M1-B′ as accepted, D44, D48). No code was changed for M4 |
| Where | Copy site `g56-perf1.localhost` on an isolated MariaDB container `g56-perf-db` (label `purpose=g56-m4-perf`), built from the backup of `g56-core-run1.localhost` taken 2026-12-26 16:02. No other site, database or container was used for measurements. Removed after the measurements (M4-4) |
| Dates | 2026-12-26 (series 1), 2026-12-29 (series 2, extras) |
| Evidence | `evidence/g56-m4/` (scripts, raw JSON lines, logs, summary) |

## 1. Summary

| Criterion (plan §7, proposal) | Result | Met? |
|---|---|---|
| 20,000 movements, one item: with archive ≤ 1.5× without | warm: median 36.1 s vs 31.8 s, **1.14×**; cold: 38.0 s vs 38.5 s, **0.99×** | yes |
| 20,000 movements: under 15 minutes | at most 40.4 s (warm), 38.3 s (cold) | yes |
| 1,000 and 5,000 movements: same ratio | 1.07× (1k FIFO), 1.21× (5k FIFO), 1.21× (5k moving average) | yes |
| 50 items × 400, one merged repost: completes, seal < 60 s, no deadlock | completes in every run (median 124 s with, 105 s baseline, 1.18×); seal of 496,000 rows 10.5 s; no failed run | yes |
| Ordinary posting during a repost: p95 at most +100 ms | p95 162 ms during a protected repost, 159 ms during the baseline repost (+3 ms) | yes |
| Per-chunk protection check ≤ 50 ms | `protection_gaps()` p50 4.9 ms, p95 5.8 ms, max 12.5 ms (100 calls) | yes |
| Daily `verify` with 1 million archive rows < 10 minutes | 16.5 s at 996,723 rows (half of them synthetic, see §6) | yes, with a caveat |
| Storage per 1,000 rewritten rows (projection 2–4 MB) | **5.6 MB** on disk per 1,000 archive rows; about **120 MB per 20,000-movement repost** | measured; **above the projection** |
| Archive rows not counted by Frappe's write limit | the 20,000 case completes with 22,000 archive rows in one run | yes |

**Reading:** time overhead is small (≤ 1.21× in every set). **Storage is the real cost.** In about two hours of measurements the archive of the first copy site grew to **4.8 GB** (1.22 million rows), 38 times the stock ledger table it protects, and filled the Mac disk (§7). Storage has no approved criterion yet; it needs a PO decision before M5 (§10).

The method of plan §7 was not followed in full (§8). Because of that, and because the criteria themselves are unapproved, nothing here is called a pass of M4.

## 2. Environment

| Item | Value |
|---|---|
| Machine | Apple M4, 10 cores, 16 GB RAM, internal Apple SSD (AP0256Z) |
| Docker | Docker Desktop, engine 29.4.3, 10 CPUs, 7.75 GiB memory for the VM |
| MariaDB | 11.8.10, same command-line settings as `twob-dev-db-1`: `innodb_buffer_pool_size` 128 MiB, `innodb_flush_log_at_trx_commit` 1, `innodb_autoinc_lock_mode` 1, binary log off, server_audit on (`CONNECT,QUERY_DDL,QUERY_DCL,QUERY_DML_NO_SELECT`) |
| Frappe / ERPNext | 16.65.0 / 16.62.0 |
| App process | Frappe console in `twob-dev-backend-1` (shared with the other dev sites; nobody used them during the runs, the dev scheduler ran for the other sites) |
| Site config | `twob_g56_archive = 1`, scheduler disabled for the copy site |

## 3. Dataset (`scripts/gen_dataset.py`, seed 56)

Company 2B Test Co, warehouse Stores - TBT. Pairs of Stock Entries with 10 rows each: a Material Receipt (qty 5 per row, rate 9,000–11,000) then a Material Issue (qty 5, one row 4), dated from 2026-02-01.

| Set | Items | Valuation | Stock ledger rows |
|---|---|---|---|
| fifo1k | 1 | FIFO | 1,000 |
| fifo5k | 1 | FIFO | 5,000 |
| ma5k | 1 | Moving Average | 5,000 |
| fifo20k | 1 | FIFO | 20,000 |
| merged50x400 | 50 (5 groups of 10) | FIFO | 20,000 (400 per item) |

Each measurement: `ws@policy.test` posts a late Purchase Receipt (qty 3 at 20,000 per item) dated in January, before every movement of the set. ERPNext v16 queues one "Item and Warehouse" repost per row; the repost then rewrites every later stock row and the GL of every later voucher.

The documents were made in the console as Administrator with `frappe.flags.in_patch` set, so that the approval engine and D18 stepped aside. This is a data-making shortcut on a throw-away copy, not a measured path. **Side effect found:** Frappe skips Custom DocPerm when it builds metadata under `in_patch` (`frappe/model/meta.py` `set_custom_permissions`), and the generator cached Item metadata without the 2B permissions; `ws` could then not read items on the copy site until `bench clear-cache`. On a real site a migrate clears the cache at the end; noted for anyone who runs code under `in_patch` outside migrate.

## 4. Repost time (`scripts/measure.py`, `scripts/run_all.sh`, `summary.md`)

Variants, alternated in ABBA order on the same copy:

- **with** — M1-A′ and M1-B′ as shipped: copy triggers, recorded run, D18 exception, commit guard.
- **baseline** — copy triggers dropped (`archive.unprotect()`), the setting 0 in the measuring process, D18 exception replaced in that process by "allow the three ledger tables"; `protect()` after every run, checked before the next.
- Both run `repost_entries()` in the console with the job context a worker has (`frappe.local.job`), and commit at the end as a worker does.

### Series 2 — the comparison

| Set | Cache | With: median s (min–max) | Baseline: median s (min–max) | Ratio | Runs | Archive rows per run |
|---|---|---|---|---|---|---|
| fifo1k | warm | 1.6 (1.5–1.7) | 1.5 (1.4–1.8) | 1.07 | 3+3 | 1,106 |
| fifo5k | warm | 9.3 (8.8–10.5) | 7.7 (7.1–9.1) | 1.21 | 3+3 | 5,502 |
| ma5k | warm | 8.1 (8.0–8.3) | 6.7 (6.3–6.8) | 1.21 | 3+3 | 5,490 |
| merged50x400 | warm | 124.1 (117.8–170.1) | 105.3 (104.7–109.4) | 1.18 | 3+3 | 39,626 |
| fifo20k | warm | 36.1 (35.2–40.4) | 31.8 (30.7–34.5) | 1.14 | 5+5 | 22,000 |
| fifo20k | cold (DB restarted before each) | 38.0 (37.7–38.3) | 38.5 (33.9–43.2) | 0.99 | 2+2 | 22,000 |

All 38 runs completed; protection was complete after every run. The 20k part of series 2 ran on the rebuilt copy (§7); the other sets on the first copy.

### Series 1 — kept as evidence, not the comparison

Series 1 used a baseline **without** the job context. On the merged set that baseline took 166–224 s against 106–131 s with the archive, which cannot be right. A control run of the baseline with the job context took 96–103 s (`results-control.jsonl`). The job context changes how ERPNext's code behaves (for example, translations resolve the job user's language once per job, `frappe/utils/translations.py`), so the first baseline was not like-for-like. Series 2 repeated everything with the job context in both variants. Series 1 numbers are in `results.jsonl` and `summary.md`.

### Resources (series 2, 20k set, `docker stats` every ~2 s)

Peak CPU 71–97 % for the DB container and 72–83 % for the backend in both variants; DB memory about 350 MiB warm, backend about 330 MiB. No difference between the variants that stands out of the noise. Disk I/O was sampled (`stats.csv`) but not analysed.

## 5. Ordinary posting (`scripts/poster.py`, `scripts/poster_runs.sh`, `poster.jsonl`)

`ws@policy.test` submits one-row Purchase Receipts (today's date, so no repost is queued), one after another, each insert + submit + commit timed.

| Run | n | p50 ms | p95 ms | p99 ms | max ms |
|---|---|---|---|---|---|
| idle, with | 100 | 63.8 | 97.4 | 119.3 | 393.5 |
| idle, without | 100 | 65.6 | 97.4 | 161.2 | 604.7 |
| idle, without | 100 | 66.1 | 102.3 | 144.0 | 502.4 |
| idle, with | 100 | 62.5 | 105.0 | 223.1 | 401.1 |
| during a 20k repost, with | 60 | 122.4 | 162.0 | 164.4 | 3,076 |
| during a 20k repost, baseline | 60 | 118.7 | 158.9 | 222.2 | 3,090 |

No posting overhead from G56 is measurable. During a repost every variant shows the same lock waits (about 3 s at worst); that is ERPNext's own behaviour.

## 6. Protection check, archive size, seal and verify (`scripts/extras.py`, `extras.jsonl`)

| Measurement | Result |
|---|---|
| G56 `protection_gaps()`, 100 calls | p50 4.85 ms, p95 5.8 ms, max 12.5 ms |
| G55 `audit.protection_gaps()`, 100 calls | p50 0.21 ms, p95 0.31 ms |
| Archive (rebuilt copy, after series 2 20k and the posting runs) | 496,723 rows; 2.68 GB data + 83 MB index; **5.56 MB per 1,000 rows** |
| Archive by source | Stock Ledger Entry UPDATE 480,304 rows, average 4,067 bytes of JSON (old and new row); GL Entry DELETE 16,250 rows, 1,343 bytes |
| First copy, at the disk-full stop | 1,223,769 rows, 3.6 GB of JSON, 4.55 GB data + 188 MB index; stock ledger table 117 MB, GL table 39 MB (`06-archive-size.txt`) |
| `seal()` of 495,998 new rows | 10.5 s |
| `seal()` with nothing new | 3.5 s |
| `verify()` at 496,723 rows | 13.0 s |
| `seal()` of 500,000 synthetic rows, then `verify()` at 996,723 rows | 14.5 s and 16.5 s |

The synthetic rows are copies of one archived GL row (about 1.3 KB of JSON) with correct hashes, inserted the way the trigger inserts. Real stock copies are about 4 KB, so `verify` on a million real rows will take longer than 16.5 s. With the measured rate it stays far under 10 minutes, but that is an extrapolation. Locks on ledger tables during `verify` were not tested; `verify` reads only the archive tables.

`verify()` reports `ok: false` on both copies only because of the two rows and two seals deleted in M1-A′ test 11 (documented in the M1-A′ final acceptance report). No new problem was found.

Why the storage is above the projection (2–4 MB per 1,000 rows): every stock row rewrite stores the full old **and** new row, and FIFO rows carry the whole FIFO queue as JSON, which grows with the number of open lots. One 20,000-movement repost writes 20,000 stock copies + 2,000 GL copies (ERPNext aggregates GL per voucher, so the archive has far fewer GL copies than the plan's projection of 60,000–100,000 rows, but each stock copy is larger).

## 7. Incidents during M4, and what they showed

1. **Docker stopped on 2026-12-26** during a baseline run (merged set). The run had dropped the 8 copy triggers and died before `protect()`. Afterwards the copy had 12 triggers instead of 20; `protection_gaps()` reported it. A migrate restored all 20. Lesson: an emergency `unprotect()` leaves the protection open if the process is killed; detection works (the guard would also refuse a run). The series script now checks protection before every run (`04-restart-recovery.txt`).
2. **The DB user of the copy was bound to the backend container's IP.** `bench new-site --db-host` creates `'_db'@'<backend IP>'`. After Docker restarted, the backend got another IP and the copy site could not connect. Renaming the user to host `%` (as on the dev DB) and a migrate (which rebinds the G55 and G56 triggers to the new owner) fixed it. **This belongs in the restore runbook (§14 of the M1-A′ final acceptance report):** after a root restore on a new DB server, check the user's host before the migrate.
3. **The interrupted run resumed through the shipped path.** The repost left In Progress by the killed process was taken up by the next protected job: events Started → Completed, no stock-to-GL difference, queue empty.
4. **The Mac disk filled on 2026-12-29** (726 MB free). Docker's disk image lives on the Mac disk; the archive of the copy site had reached 4.8 GB. Docker stopped responding. On the PO's permission Docker Desktop was restarted (the hung backend process had to be killed), and the copy container, its volume and the copy site folder were removed; the copy was rebuilt from the same backup with a disk guard (the series stops under 3 GB free) and only the 20k set (`07-cleanup.txt`, `08-rebuild.txt`). After the restart every container came back by its own restart policy, including three PoC containers of `twob-erpnext` (queue-long, queue-short, scheduler, websocket) that had stopped two weeks earlier; they were not touched.
5. **A dataset side effect:** the generator queued 1,301 reposts on the FIFO sets (10 rows of one item per Stock Entry). They were run once through the shipped path before measuring (`03-drain.txt`). A first attempt used a plain dict as job context and failed inside ERPNext; that run ended Incomplete with the stock-to-GL difference recorded and rolled back, as designed.

## 8. Deviations from the method of plan §7

| Plan | Done | Effect |
|---|---|---|
| Movements of several kinds (receipts, issues, transfers, reconciliations, invoices with stock) | Receipts and issues only | Real mixes may archive more GL rows per stock row |
| Baseline on a second restored copy | Same copy, triggers dropped and restored around each baseline run, ABBA order | Data grows by one receipt per run; same machine state for both |
| At least 5 repetitions per scenario | 5+5 for 20k warm; 3+3 for the others; 2+2 cold | Spread reported; small sets less certain |
| 5 simulated users posting at a fixed rate | One user posting back to back (60 documents) | Concurrency lower than planned |
| Resources every second, `SHOW GLOBAL STATUS` deltas, disk I/O | `docker stats` about every 2 s; no status deltas; I/O kept but not analysed | Resource picture coarse |
| Repost in a worker | Repost in the console with the worker's job context | The security path is not measured here (tests 20–30 cover it); timing is that of the same functions |
| Storage projection for one pilot year | Per-unit numbers only | Needs the pilot's volumes of late entries |
| `verify` on 1 million rows | Half real, half synthetic smaller rows | Time on real rows extrapolated |

## 9. Not covered by this report

- The regression and security part of M4 (full regression, bypass tests) was **not** run on the copy site. The last full regression ran on `g56-core-run1` on 2026-12-26 with the same commit (`7d6ae71`, M1-B′ report): in-bench 160/114/2 OK, API 950 passed, 0 failed, 23 skipped.
- Real worker processes on the copy site (a copy site served to the dev workers would need its DB user reachable from the worker containers).
- The pilot's real data or volumes.

## 10. PO decisions (D49, 2026-12-29: "tavsiya bo'yicha davom et")

| ID | Question | Technical recommendation |
|---|---|---|
| M4-1 | Accept the time results with the method deviations of §8, or require the full method first? | Accept the time results for dev (the margin to the criteria is large); keep the deviations listed. **Decided (D49): accepted for dev** |
| M4-2 | Storage criterion: how much archive growth is acceptable? | **OPEN; analysis and recommendation in §11.** Set a criterion before M5. Options with expected effect, each needs separate code permission: (a) store only the old row for stock UPDATE copies (the new state is the next copy or the live row) — about half; (b) InnoDB compression of the archive table — to be measured; (c) archive only accounting columns of stock rows, plus a hash of the full row; (d) leave as is and plan disk for it. (c) and anything that drops stock data needs the Chief Accountant's view (R5 asked for the full old row) |
| M4-3 | Run the regression and security part of M4 on the copy site, or accept the 2026-12-26 regression on the test site (same commit)? | Accept it for dev, since no code changed; repeat before any pilot. **Decided (D49): accepted for dev** |
| M4-4 | Remove the copy site? | **Done on the PO's permission, 2026-12-29:** `g56-perf-db` with its volume and the folder `g56-perf1.localhost` removed (`07-cleanup.txt`); all numbers and scripts are in `evidence/g56-m4/` |
| M4-5 | Add the restore note of §7 item 2 to the restore runbook? | Yes (documentation only). **Done (D49):** M1-A′ final acceptance report §14.5 |

Housekeeping note: `bench new-site` writes its command line, including the throw-away DB server's root password, to the bench's `logs/bench.log` (outside the repository, as in the M1-A′ restore tests). Both M4 servers are removed, so those passwords open nothing.

## 11. M4-2 — archive storage: analysis and recommendation

### 11.1 What takes the space

| Source of archive rows (rebuilt copy) | Rows | Average JSON per row | Share of rows |
|---|---|---|---|
| Stock Ledger Entry UPDATE (old and new row) | 480,304 | 4,067 bytes | 97 % |
| GL Entry DELETE (old row) | 16,250 | 1,343 bytes | 3 % |
| Payment and Advance Payment Ledger | 110 | 550–1,620 bytes | < 0.1 % |

On disk this is 5.6 MB per 1,000 archive rows. One late receipt before 20,000 movements of one item adds 20,000 stock copies and 2,000 GL copies, about 120 MB. The stock copies are the cost: each holds the full old **and** the full new row, and a FIFO row carries its whole FIFO queue (`stock_queue`), which grows with the number of open lots. How much of the 4 KB is the queue was not measured.

Size formula for planning: archive bytes per year ≈ 5.6 MB × (stock and GL rows rewritten per year ÷ 1,000). Rows rewritten by one late or cancelled stock document ≈ the later stock rows of the same item and warehouse, plus the GL rows of their vouchers. The pilot's numbers of late entries and movements per item are needed for a yearly figure; they are not known yet.

### 11.2 Options

| Option | Expected effect | Keeps R5 (full old row)? | What it needs |
|---|---|---|---|
| (a) Store only the old row for stock UPDATE copies; the new state is the next copy's old row, or the live row | About half of the stock copies' size (estimate from 4,067 bytes for old + new) | **Yes** | Change of the copy trigger text in `archive.py` (new trigger version), the report reads the new state from the next copy or the live row; tests 1–30 adapted; measured on a copy site |
| (b) Compress the archive table (InnoDB page compression or `ROW_FORMAT=COMPRESSED`) | JSON usually compresses several times; not measured here; costs CPU on every write | Yes | Table definition change in `archive.py`; measured on a copy site for size and repost time |
| (c) Store only accounting columns of stock rows, plus a hash of the full old row | Largest saving | **No**, changes R5 | The Chief Accountant's view and a PO decision on R5 before any code |
| (d) Keep as is and plan disk for it | None | Yes | A disk budget per site and a retention rule; no code |

### 11.3 Recommendation

1. **Do (a) first.** It keeps the full old row that R5 requires, and the report can still show old against new. It is the smallest change with a large effect.
2. **Measure (b) on top of (a)** on a copy site, with the same method as M4: size per 1,000 rows and repost time with and without.
3. **Proposed criterion, for the PO to set:** at most **2.5 MB per 1,000 archive rows** on disk after (a) and (b), and repost time still at most 1.5× the baseline. Add a yearly projection for each pilot when its volumes are known.
4. **Do not take (c)** unless the Chief Accountant agrees that a stock row's non-accounting columns need not be kept. This would be a change to R5.
5. **Until this is settled, do not start M5** (enabling the archive on other dev sites). Each site that enables it starts to grow at the rate above.

(a) and (b) are code changes in `twob_core`. They need the PO's written permission, a test site, and a copy site for the measurement. Nothing here has been implemented.

## 12. M4-2 follow-up: option (a) implemented, (a) and (b) measured (D50, 2026-12-29)

**Status: (a) committed DEV ONLY on the PO's permission (D51, 2026-12-30); (b) measured on the copy only, implementation permitted (D51).** Evidence: `evidence/g56-m4a/`.

### 12.1 Change

| File | Change |
|---|---|
| `twob_core/ledger/archive.py` | `TRIGGER_VERSION` `g56-m1a-1` → `g56-m4-1`; new `OLD_ROW_ONLY = {"Stock Ledger Entry"}`: the stock UPDATE copy stores the full old row and `new_row` NULL. GL, Payment Ledger and Advance Payment Ledger UPDATE copies still store old and new. Copies made before keep what they stored; `verify()` is unaffected (the row hash covers whatever was stored) |
| `tests/g56_core/test_m1a_archive.py` | `_ledger_case`: for stock rows asserts `new_row` is NULL, version `g56-m4-1`, and the new value in the live row; for the other ledgers asserts a full new row (stricter than before) |
| `tests/g56_core/test_m1a_repost.py` | test_17: the stock copy has the old value and no new row; the new value is asserted on the live row (as before) |

The report (`runs.build_report`) never read `new_row`, so nothing else changed. Option (b) was **not** implemented; it was only tried on the copy site.

### 12.2 Test site `g56-core-run1.localhost` (`01-deploy.txt`, `02-mutation.txt`)

- Backup `20261229_170035` first. The moment the new code was on disk, `protection_gaps()` named every copy trigger as "different", so runs were refused until migrate (fail closed). After the restart of backend, workers and scheduler and a migrate of this site only: both gap checks empty, triggers owned by the site user.
- G56 + G57 suites: **32 passed**.
- Mutations, each with `protect()` so the database had the mutated triggers: stock copies storing the new row again → test_05 fails; GL copies losing the new row → test_01 fails. Code restored byte-identical (sha256 `60ddfc266e657cc3eebc…`), suites green again.
- The suites rewrite the committed `integration-results.json` of `g56-m1a` and `g56-m1b`; the new results are saved in `evidence/g56-m4a/` and the committed files restored.

### 12.3 Copy site measurement (`03-copy-build.txt`, `series.log`, `results-a.jsonl`, `results-b.jsonl`, `size-*.json`)

Copy built from backup `20261229_170035` with `scripts/build_copy.sh` (the restore procedure of the M1-A′ report §14 including the §14.5 step), 20k set generated, queue drained, same `measure.py` as M4.

| | M4 (old and new row) | (a) old row only | (a) + (b) compressed table |
|---|---|---|---|
| Archive JSON written by one 20k repost (22,000 copies) | 84.1 MB | **26.7 MB** (−68 %) | 26.7 MB of JSON, stored compressed |
| Archive table on disk per 1,000 rows (whole table) | 5.56 MB | **3.18 MB** | **1.46 MB** (same 310,723 rows after `ALTER TABLE … ROW_FORMAT=COMPRESSED KEY_BLOCK_SIZE=8`) |
| Repost of 20k, with / baseline, median s | 36.1 / 31.8 (1.14×) | 36.6 / 34.0 (**1.08×**, 5+5) | 39.8 / 33.5 (**1.19×**, 3+2) |
| Runs completed, protection complete after each | 38/38 | 10/10 | 5/5 |

Notes:
- The drop of 68 % is more than the half expected from leaving out the new row. Why was not analysed; the FIFO queue of the new row may be longer than the old one.
- The whole-table figure of (a) includes about 124,000 stock copies made while the dataset was posted (ERPNext updates the stock rows of a voucher during its own posting), at an average 2.3 KB. A table holding only repost copies would be smaller per 1,000 rows than 3.18 MB.
- The `ALTER TABLE` took 13.9 s for 310,723 rows and holds the archive table for that time. Every ledger UPDATE or DELETE writes to the archive, so they wait meanwhile. On a working site this belongs in a migrate or a maintenance window.
- The last planned baseline run (k=16) and the final size reading did not run: Docker stopped during the night of 2026-12-29. The numbers above are from the runs that completed.
- Same method limits as §8 apply: one machine, console with the worker's job context, few repetitions.

### 12.4 Against the proposed criterion (not yet set by the PO)

| Proposed | (a) alone | (a) + (b) |
|---|---|---|
| ≤ 2.5 MB per 1,000 archive rows | 3.18 MB whole table: **not met**; repost copies alone are below it, but no measurement of a table holding only them | **1.46 MB: met** |
| Repost ≤ 1.5× baseline | 1.08×: met | 1.19×: met |

### 12.5 Recommendation

1. **Accept (a)** (implemented, tests green, R5 kept).
2. **Implement (b)** as code: `archive.py` creates the archive table compressed and, on migrate, converts an existing uncompressed table (one `ALTER TABLE`, which holds ledger UPDATE and DELETE for seconds per 100,000 rows). That needs separate permission, the same tests, and a measurement of the migrate on a copy.
3. **Set the storage criterion** at ≤ 2.5 MB per 1,000 archive rows (met by (a) + (b)); then M5 can be planned.
4. Remove the copy site. **Done (D51, 2026-12-30):** container, volume and folder removed (`evidence/g56-m4a/04-cleanup.txt`).

### 12.6 Option (b) implemented (D51, 2026-12-30) — NOT accepted, UNCOMMITTED

| File | Change |
|---|---|
| `twob_core/ledger/archive.py` | `COMPRESSED = {twob_g56_archive: "row_format=compressed key_block_size=8"}`; `protect()` creates the archive table compressed and calls the new `compress()`, which rebuilds an existing archive table in another row format once (`ALTER TABLE`). The rebuild keeps every row and hash and fires no trigger. It runs only from `protect()`, so in install and migrate. A table that is not compressed is **not** a protection gap (storage only). The other G56 tables stay as they are (small) |
| `tests/g56_core/test_m1a_archive.py` | new test_19: compressed after migrate; an archive set back to `Dynamic` is not a gap; `protect()` compresses it again; row count, the hash of all `id`+`row_hash`, and the `verify()` result unchanged |

Test site `g56-core-run1.localhost` (`05-compress-deploy.txt`, `06-compress-mutation.txt`, `b-*-integration-results.json`):

- Backup `20261230_132032`, restart, migrate of this site only: archive `Compressed`, both gap checks empty.
- G56 + G57 suites: **33 passed**. The first run failed in test_19 because the test's own revert statement lacked `key_block_size=0` (MariaDB 1478); fixed in the test, the code was not changed.
- Mutation: `COMPRESSED` emptied → test_19 fails; code restored byte-identical (sha256 `6e253673058f70c34b20…`), archive compressed again, tests green.
- Other 23 dev databases: ledgers, triggers and repost tables identical to the state after M4; each got one known G32 "Administrator Action Refused — Process Subscription" when the scheduler caught up after the restart (`sites-after.tsv`).

Operational notes:
- To set a compressed table back by hand, the statement needs `row_format=dynamic key_block_size=0`. Nothing in 2B does this.
- The first migrate on a site with a large archive holds ledger UPDATE and DELETE while the table is rebuilt (on the copy: 13.9 s for 310,723 rows). For M5, enable the archive on a site and migrate it when no stock posting or repost runs.
- Not measured again here: (a) + (b) together were measured on the copy in §12.3 (1.46 MB per 1,000 rows, repost 1.19×).
