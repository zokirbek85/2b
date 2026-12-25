# G56 technical proof on ui-run1.localhost

Date: 2026-12-21. Permission: L8 (Product Owner). Development only. Nothing is committed, and nothing here is approved for use.

## Result

The combination "unchangeable copy + restriction of late entries" is technically possible without changing ERPNext or Frappe. The proof also found a defect in 2B as it is today, see "Finding".

## What was built

App `twob_ledger` (`apps/twob_core/twob_ledger`), tests `tests/g56`, benchmark `scripts/g56_benchmark.py`.

| Part | File |
|---|---|
| Triggers on four ledger tables, archive, seal, check | `archive.py` |
| Late entries: reason, approval, cause of each repost | `late.py` |
| Runs: state, report, restart by two persons, confirmation | `runs.py` |

A separate app was used so that no hook runs on other sites. It refuses to be installed elsewhere. `twob_core`, `twob_uz` and `twob_ui` were not changed. The restriction of late entries is off after the tests (`twob_late_control`), because the number of days is decision L3.

## Finding: reposts that change GL amounts fail in 2B today

- The first run of the main case ended as "Failed": `twob_core.admin_policy.AdminBusinessActionError: Administrator cannot submit business documents (GL Entry ...)`.
- D18 allows the repost itself but not the GL rows it writes. The scheduler runs it as `Administrator`.
- Effect measured on `MAT-RECO-2026-00005`: stock ledger −90,000, GL −60,000. The refusal comes from `twob_core`, not from the proof app.
- All other local sites were checked read-only: none has such a difference now.
- For the proof, `runs.py` allows ledger rows inside a recorded repost, in memory and on this site only. The failed run was then restarted and both ledgers agree.

## Tests

| Case | Result |
|---|---|
| The case of dev repeated: approved 60,000, a late receipt makes it 90,000 | Both old GL rows found in the archive with 60,000; report shows approved, old and new amount; document no longer matches its approval |
| Rollback; copy impossible | Copy disappears with the change; change is refused |
| Failure after the stock rows | Run "Incomplete", document with different ledgers named; repaired after restart by two persons |
| Process killed between deletion and new rows | Old rows still there; continued without loss or double copy |
| Merged reposts | One report names both causes |
| Several items on one account | Nothing replaced |
| Protection missing | Repost does not start |
| New column not covered | Reported |
| Change, deletion, replacement in all six archive tables | Refused by the database |
| Database owner: changed amount, changed amount with a new hash, emptied table, removed last seal | Not prevented; every one reported |
| Late entry: within the days, beyond them, own approval, changed after approval, four other posting paths, final approval, cancellation, repost by hand | As designed |
| Other company, warehouse roles, auditor, Administrator | Report, confirmation, approval and restart refused where not allowed |

- Proof tests: 23 passed. Six protections were removed on purpose. Four were noticed at once; two were not, so two tests were added, and then all six were noticed.
- Full regression with the archive on and the restriction off: 276 in-bench tests OK; 942 HTTP and browser tests passed (919 earlier ones and the 23 new), 0 failed, 23 skipped as before ([full-run1.log](full-run1.log)). No existing test was changed.
- After the regression: audit trail intact (17,457 entries), archive intact (475 rows, 12 waiting for the hourly seal).
- The 22 other sites are identical before and after: apps, triggers, tables, audit entries and their hashes, GL totals ([before](sites-before.json), [after](sites-after.json)).

## Speed

5,000 rows per statement, median of 5 (`scripts/g56_benchmark.py`):

| Operation | Without | With | Added per row |
|---|---|---|---|
| Delete GL rows | 67 ms | 327 ms | 0.05 ms |
| Change stock rows | 10 ms | 418 ms | 0.08 ms |
| Rename GL rows (no copy) | 25 ms | 114 ms | 0.02 ms |

About 2.1 KB of text per archived row. Measured on copies with the same columns, on a laptop; not a load test with users.

## Backup and restore

The site backup was restored into a temporary database container without network (removed afterwards).
- 22 of 22 triggers and 104 of 104 archive rows came back, every hash correct, checksums of GL and archive identical.
- **All 22 triggers keep the old database user.** If that user does not exist, every change of the ledger fails (error 1449). The protection check reports a different owner and `protect` corrects it; this step belongs in the restore procedure.

## Limits

1. A database owner can still remove the protection. It is detected, not prevented.
2. No screen: reports and approvals exist only as server functions.
3. A late entry is approved with the number and list of later documents, not with the effect in money.
4. Not tested: many thousand movements in one repost, an ERPNext update, several workers in parallel, months of use.
5. Archive times are in the database clock (UTC); ERPNext times are Asia/Tashkent.
6. Landed Cost Voucher, Subcontracting Receipt, Asset Capitalization and invoices that update stock use the same hooks but were not tested.

7. Payment reconciliation changes payment ledger rows outside a repost. They are archived, but without a named cause (10 rows).
8. The restriction was tested with 3 days in its own tests, not with the full regression: the old tests enter documents many days late.

## State left behind

- `ui-run1.localhost`: app installed, archive on, restriction off, test documents and items `G56-…` kept. Backups from before and after the installation are in its backup folder.
- `sites/apps.txt` of the bench has one more line, `twob_ledger`. ERPNext needs it to find the app; it installs nothing on other sites.
- Removal: `bench --site ui-run1.localhost uninstall-app twob_ledger` drops the triggers on ERPNext's tables; the archive tables stay. **Not tested.**
