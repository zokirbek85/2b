# G55: entries of the audit trail never change

Date: 2026-12-17. Order of the Product Owner (D37). Scope: local development only. No accounting right (A4) was opened. ERPNext and Frappe are unchanged.

**Status: ACCEPTED / CLOSED — DEV ONLY** (PO, 2026-12-18, D39), on the evidence of the [security baseline audit](security-baseline-audit-g40-g55.md). The remaining limits below stay. Not a production-ready or pilot-ready status.

## 1. Cause

When a document is renamed, Frappe replaces its name in every field of type Link or Dynamic Link in the whole database, with direct SQL (`frappe/model/rename_doc.py`, `rename_dynamic_links` and `update_link_field_values`). The checks of a document do not run. Three fields of the approval log (`TwoB Approval Log`) were such links: document type, document name and person.

| Operation | What happened to old entries before the fix |
|---|---|
| Rename, from the form or the API | The old name was replaced by the new one. The hash chain then reported "entry content changed" |
| Merge | The same function, so the same replacement |
| Restore of a deleted document | Creates the document again, changes no entry |
| `migrate` | Changes no entry. A renaming inside an update would have done so |
| "Like" or a tag on an entry | Changed technical columns of the entry. Found by the new tests; the chain does not cover these columns |
| Edit or delete in the application | Already refused by the log itself |
| Direct SQL, also from program code | Possible; reported by the chain afterwards |

Accounts cannot be renamed at all (G45), so the person in an entry was not at risk in practice.

**The chain.** Each entry holds a SHA-256 sum over its content and the sum of the entry before. `verify_chain` computes all sums again and only reads.

**Other tables.** Frappe's change history (`Version`) and the 2B approval requests also carry the name of their document, and a renaming still updates them. They are working data that must lead to the present document. Only the approval log is the protected trail, and it records the renaming.

## 2. What changed

| Part | Change | File (`apps/twob_core/twob_core/`) |
|---|---|---|
| Names are text | The three fields are plain text. Frappe finds no link to replace. The database column is the same, so no stored value changes | `twob_approval_log.json` |
| The database refuses | Two triggers refuse every UPDATE and DELETE of the table, whoever asks: API, ORM, SQL, Administrator | `audit.py`, `protect` |
| New entries | "Renamed" or "Merged" is written with the new name, the old name as comment and the person, if the document has entries. It is written right after the renaming is saved, in a short transaction of its own, so the renaming never waits for the chain. A deadlock is retried three times; if the entry still cannot be written, an error is logged and the old entries stay hidden from the readers of the document (never shown to others) | `audit.py`, `record_rename` |
| Damage is an event | The daily check writes "Audit Trail Damaged" once for each new state, for a broken chain or a missing trigger. It repairs nothing | `audit.py`, `record_damage` |
| History stays readable | Whoever may read the document sees its entries under earlier names. If an earlier name is used again for another document, its readers see only their own entries | `company_scope.py` |
| Deleting | A document with entries is still not deleted. Frappe did this through the links, now 2B does it | `audit.py`, `keep_documents_with_history` |
| Signal | `readiness.report` lists a missing or changed trigger | `readiness.py` |

There is no function that may change an entry. Only an administrator of the database can remove the triggers; that is recorded by the database audit (A5), makes the site "not ready" and becomes an event with the next daily check.

## 3. Tests

| Check | Result | Evidence (`evidence/sprint-1.3/`) |
|---|---|---|
| New tests on the **old** code | 8 of 9 HTTP tests fail: renaming by the Chief Accountant and by Administrator, merge, "like", API update and delete changed entries or were not refused | `g55-before-fix-FAILED.log`, `g55-rename-rewrites-audit-log.txt` |
| New code | 9 HTTP and 7 bench tests pass: renaming (several entries, Chief Accountant, Administrator), merge, restore, API update and delete refused, every way to write refused also for Administrator, change after renaming is a new entry, damage is an event of its own and is not repaired, the chain is never built again, renamings while approvals write entries at the same time | full runs |
| Each rule removed on its own | 18 removals; 15 noticed at first, the tests were extended, then all 18 noticed. Removals 7 and 8 (about `record_rename`) repeated on the present code: noticed | `g55-mutation-check.txt` |
| Full regression on new clean sites, with G40–G54 | **Runs 8 and 9 green**: each 855 HTTP tests passed, 23 skipped, 0 failed; 154 (1 skipped) + 95 bench tests OK; chain intact; no protection gap. Runs 1 and 3–7 each had one failure (two in run 1): a deadlock of parallel renamings inside Frappe, or a reused payment number in another test, both handled in the tests without weakening a check (the deadlock: see section 5; the payment number: the test counts only entries created after its own start). Run 2 was cut off when Docker stopped and does not count | `g55-full-run1.log` … `g55-full-run9.log`, `g55-parallel-renaming-deadlock.txt` |
| `migrate` twice on an older site (built before G54 and G55) | Entries the same before and after (6,020 entries, SHA-256 over all columns); triggers installed; chain intact. Afterwards 193 of 194 tests passed: one G54 test (live message from a background job) failed once and passed 5 of 5 times when repeated; the cause is not proven | `g55-migrate-check.txt` |
| Restore of a backup | As it is: fails. From the copy of the runbook: works into the same and into another site, entries the same, triggers back, chain intact | `g55-restore-check.txt` |
| Dev site | One `migrate`. The 44,986 old entries have the same SHA-256 before and after (also over all 22 columns: `45912f19…`). Triggers installed. The chain reports the same 18 old problems before and after; nothing was repaired | `g55-dev-check.txt` |

In each full run 23 HTTP tests and 1 bench test were skipped. They do not count as passed. The browser test `test_vat_in_the_desk_form` alone: 10 of 10 (run 8), 9 of 10 (run 9).

**Dev site, SHA-256 of the old entries, before and after `migrate` (equal):**

| Up to | Entries | SHA-256 |
|---|---|---|
| APL-2026-052544 | 44,980 | `e3dd25b03e6af293e02f1910d79244fc7979e80e0f73800bbedc556647081cb0` |
| APL-2026-052546 | 44,982 | `8ec812a005897569bbcc281c94bbc53b48210afe91805d0a0608b9354b93bb9e` |
| APL-2026-052550 | 44,986 | `a8e427c4016076864c018f4169633e6ca38260abdf67f80353ff8d137420dc5c` |

## 4. What changes for users

- Entries show the name a document had at the time. The entry "Renamed" leads from the new name to the old one.
- In the log, document and person are text and no longer clickable.
- "Like" and tags on an entry are refused.
- Administrator can now merge master data with history. Before, the merge failed, because the entry about the deletion blocked the deletion itself. The merge is recorded.

## 5. What remains

- **Damage from before the fix stays.** Nothing was repaired, signed again or recomputed. The chain of the dev site therefore still reports its old problems.
- **The owner of the database can remove the triggers.** On the dev stack the application itself is that owner. A separate database account without this right needs a decision about operations, before production.
- **TRUNCATE and dropping the table** are not stopped by triggers. They need the same rights. Removing the last entries is not visible in the chain itself; the separate audit vault (A6) covers this, and it is not active.
- **A backup cannot be restored as it is**, also not into the same site: it names the database account as owner of the triggers, and `bench restore` creates that account again for another host. MariaDB refuses (error 1227) and the restore stops in the middle. Restored from the copy of the runbook it works, into the same site and into another one, with all entries unchanged (`g55-restore-check.txt`). A restore without the runbook leaves a broken site.
- **Two renamings of documents of the same type at the same moment** can block each other inside Frappe (it updates the payments of a supplier by a scan and then writes a comment). One of them is refused and rolled back completely; the trail takes no part. Seen in 5 of 7 full runs while the test renamed six suppliers at once (`g55-parallel-renaming-deadlock.txt`). The test now renames one after another while approvals run in parallel.
- **The entry "Renamed" is written right after the renaming**, not in the same transaction. If the process stops in this moment, the renaming has no entry; the old entries are then hidden from the readers of the document, not shown to others.
- **A database with binary logging** (usual in production) allows triggers only with `log_bin_trust_function_creators=1`. `migrate` stops with an error otherwise.
- Not a production-ready or pilot-ready status.
