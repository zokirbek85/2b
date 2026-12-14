# Proposal: atomic payroll posting and cancellation as a background job

Status: **proposal, not implemented.** Needs a Product Owner decision (architecture change).
Context: Sprint 1.3B, gap G28. Written 2026-12-12.

## 1. Measurement

Today payroll posting (B1) and cancellation (B3) run inside the final approver's web request, in one
database transaction. I measured this on the local dev stack: 2 gunicorn workers with 4 threads, a
120 s request timeout, and MariaDB in Docker on a laptop.

| Slips | Post (s) | ms per slip | Cancel (s) | ms per slip | Peak CPU, backend / db | Peak memory, backend / db |
|---|---|---|---|---|---|---|
| 50 | 0.74 | 15 | 0.82 | 16 | low (shorter than one sample) | 338 / 353 MiB |
| 200 | 2.73 | 14 | 1.88 | 9 | 75 % / 18 % (post), 55 % / 32 % (cancel) | 338 / 356 MiB |
| 500 | 6.61 | 13 | 4.33 | 9 | 75 % / 19 % (post), 54 % / 42 % (cancel) | 360 / 366 MiB |
| 1000 | 13.66 | 14 | 9.72 | 10 | 77 % / 19 % (post), 51 % / 46 % (cancel) | 417 / 390 MiB |

An earlier version of the script included one `docker stats` sample (about 2 s) in each timing.
It was fixed, and all the figures above come from the corrected version.

How it was measured:
- Raw data: `evidence/sprint-1.3/payroll-scale.jsonl`.
- Script: `tests/policy/test_payroll_scale.py`. It is skipped unless `TWOB_PERF_SLIPS` is set.
- CPU and memory come from `docker stats` samples about every 2 s. They are coarse peaks, not
  profiles.

Findings:
- Time grows linearly, at about 13 ms per slip to post and 9 ms per slip to cancel. Memory grows
  slowly: the backend gains about 80 MiB at 1000 slips.
- At this rate, a single request would reach the 120 s timeout at around 8,000 slips to post. The
  pilots, at 100 to 1,000 employees, need 2 to 15 s.
- The test structure has only 2 components. Real Uzbek structures have about 6 to 10 components
  (PIT, INPS, social tax, allowances and so on). The "accounting entry per employee" setting would
  also make the accrual journal grow with headcount. Expect 3 to 5 times these figures. Re-measure
  once B4 (Uzbek components) exists.
- The salary slips and the Payroll Entry stay locked (`SELECT … FOR UPDATE`) for the duration. HR
  edits on the same payroll wait meanwhile, which is expected.

**Recommendation:** the synchronous design is adequate for the pilots. Implement the background
variant before onboarding a tenant with more than about 2,000 employees per payroll, or when
measured posting time exceeds 30 s.

## 2. Proposed design (keeps atomicity)

The essential rule is that **one background job does all the work in one transaction.** It must
never split the work into batches with commits in between, because that is exactly Frappe HR's
partial-posting behaviour (G19).

1. **On final approval**, the engine records the approval as it does today. Instead of posting, it
   sets the request state to `Queued`, stores the approver, and commits.
   - The approval is then *granted but not used*: `posted_on` stays empty.
   - It enqueues `twob_core.approvals.payroll.run_posting_job(request)` on the `long` queue, with a
     timeout of, for example, 3600 s. The job id is derived from the request
     (`job_id=f"twob-payroll-{request}"`, `deduplicate=True`), so it can be queued only once.
2. **The job** runs as the requester, as `_execute` does now. It calls the existing `run_posting` or
   `run_cancellation` unchanged:
   - lock the slips, re-verify the approval and the fingerprint, post everything, verify the result,
     mark the request used, commit;
   - on any error, roll back, write a committed `Posting Failed` / `Cancellation Failed` entry, and
     set the request back to `Approved`. A retry is allowed; the approval is not used up.
3. **The request has a visible state:** `Queued → Running → Posted | Failed`, shown in the approval
   panel. The user is notified when the job finishes.
4. **Concurrency:**
   - A second posting attempt is refused while the request is `Queued` or `Running`. A database
     row lock on the request prevents a double start.
   - Recalculating the slips while queued is refused, because the `FOR UPDATE` lock is taken as the
     job starts and the fingerprint is re-checked.
5. **Database:**
   - Set `innodb_lock_wait_timeout` and `max_statement_time` for the job's connection so that long
     transactions are bounded.
   - Above about 10,000 slips, measure undo-log growth before go-live.
6. **Tests:**
   - Every B2/B3 failure-injection test is repeated through the job path.
   - New tests: a worker killed mid-job (the transaction rolls back and the request stays
     `Approved`); a duplicate enqueue; a job running while the requester has lost the right
     (refused).

What does **not** change: the approval rules, the fingerprint, the posting routine, the audit
entries, and the refusal of Frappe HR's own bulk path.

Effort: about 2 to 3 days including tests and UI state. No new infrastructure: the `long` queue
already exists.

## 3. Decision needed

Should the background job be implemented now (Sprint 1.3B P1), or deferred until a tenant needs it?
The recommendation is to defer it and re-measure after B4.
