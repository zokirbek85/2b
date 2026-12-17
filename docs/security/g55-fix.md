# G55: entries of the audit trail never change

Date: 2026-12-17. Order of the Product Owner (D37). Scope: local development only. No accounting right (A4) was opened. ERPNext and Frappe are unchanged.

**Status: IMPLEMENTED / TESTED — AWAITING PO ACCEPTANCE.**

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
| New entries | "Renamed" or "Merged" is written with the new name, the old name as comment and the person, if the document has entries | `audit.py`, `record_rename` |
| Damage is an event | The daily check writes "Audit Trail Damaged" once for each new state, for a broken chain or a missing trigger. It repairs nothing | `audit.py`, `record_damage` |
| History stays readable | Whoever may read the document sees its entries under earlier names. If an earlier name is used again for another document, its readers see only their own entries | `company_scope.py` |
| Deleting | A document with entries is still not deleted. Frappe did this through the links, now 2B does it | `audit.py`, `keep_documents_with_history` |
| Signal | `readiness.report` lists a missing or changed trigger | `readiness.py` |

There is no function that may change an entry. Only an administrator of the database can remove the triggers; that is recorded by the database audit (A5), makes the site "not ready" and becomes an event with the next daily check.

## 3. Tests

@@RESULTS@@

## 4. What changes for users

- Entries show the name a document had at the time. The entry "Renamed" leads from the new name to the old one.
- In the log, document and person are text and no longer clickable.
- "Like" and tags on an entry are refused.
- Administrator can now merge master data with history. Before, the merge failed, because the entry about the deletion blocked the deletion itself. The merge is recorded.

## 5. What remains

- **Damage from before the fix stays.** Nothing was repaired, signed again or recomputed. The chain of the dev site therefore still reports its old problems.
- **The owner of the database can remove the triggers.** On the dev stack the application itself is that owner. A separate database account without this right needs a decision about operations, before production.
- **TRUNCATE and dropping the table** are not stopped by triggers. They need the same rights. Removing the last entries is not visible in the chain itself; the separate audit vault (A6) covers this, and it is not active.
- **Restoring a backup into a site with another database account** fails at the triggers, because a backup names their owner. The runbook has the command for it. Restoring into the same site works.
- **A database with binary logging** (usual in production) allows triggers only with `log_bin_trust_function_creators=1`. `migrate` stops with an error otherwise.
- Not a production-ready or pilot-ready status.
