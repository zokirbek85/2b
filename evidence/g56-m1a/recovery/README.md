# Recovery check: archive rows 23 and 35, seals 2 and 6 (g56-core-run1)

Date: 2026-12-23. Read-only. Nothing was written back to the test site.

## What was lost

The first version of test 11 deleted, as the database superuser, archive row 23 with seal 2 and later archive row 35 with seal 6. It failed to put them back. The binary log is off. See `../known-damage-test-site.json`.

## Source used

The MariaDB audit plugin (A5) logs every DML statement, including the INSERT that a trigger runs, with the values of its local variables (`NAME_CONST`). The limit is 65,535 characters a statement, and no line was cut. The lines are in the dev DB container, `/var/log/mysql/server_audit.log.2` and `.1` (UTC). These files rotate (9 × 100 MB), so the lines needed are copied to `audit-log-excerpt.txt`.

Not in the log: `old.voucher_type`, `old.voucher_no`, `old.company` (taken from the logged `old_row` JSON) and `@twob_run` (taken as NULL). The check below shows that both choices are right.

## Method

1. `rebuild.py` parses all 232 logged archive INSERTs of the test site and computes the row hash the trigger computes.
2. **Parser check:** the rebuilt hash equals the stored `row_hash` for all 197 rows that exist in the archive.
3. **Candidates:** exactly one logged INSERT is missing from the archive in each gap: 08:05:20.747234 (connection 3743), between seal 1 and row 24, and 08:05:41.076581 (connection 3809), between row 34 and row 36.
4. **Proof by seal hash:** with them, `sha256(seal1 + h23)` and `sha256(seal5 + h32 + h33 + h34 + h35)` give exactly the seal hashes anchored in the hash-chained audit trail:

| Seal | Rows | Anchor | Rebuilt hash | Equal |
|---|---|---|---|---|
| 2 | 23 | APL-2026-000008 | 3c9c8388de272664e6dc5a36860827cb9d7ed18e3836f530eb9a6d932a991730 | yes |
| 6 | 32–35 | APL-2026-000013 | 6cfa09f1c41fa290115d4f5977406f26e89c1da8c633386edc4c8377fd85a888 | yes |

## Result

- **Rows 23 and 35:** every hashed column is recovered, proven by the anchored seal hashes. The content is in `recovered_rows.json`: GL Entry DELETE copies, synthetic company `G56 Co A`.
- **Seals 2 and 6:** `id`, `first_id`, `last_id`, `rows_sealed`, `prev_hash` and `seal_hash` are recovered, from the anchors and the logged INSERTs. The `at` column is not: the database filled it in (default) and the log has it to the second only (08:05:21 and 08:05:41 UTC). `at` is not covered by any hash.
- **Not restored:** the rows are not put back in the archive. That needs the superuser, past the refusal triggers, and the PO's decision. Until then `verify()` keeps reporting the six known problems, which is correct.

The audit log also shows who deleted them and how: `root@localhost` dropped the refusal trigger, then deleted (`audit-log-excerpt.txt`). This is the detection path for a DB owner that the design relies on (A5).

## Reproduce

```
python3 -I rebuild.py <excerpt or full test-site audit lines> logged.json
```
then compare with `select id, row_hash from twob_g56_archive` and the two anchors, as above.
