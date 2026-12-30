# G56 M4-2 evidence — option (a) old row only for stock UPDATE copies, (b) compression tried (D50)

Report: `docs/architecture/g56/G56_M4_PERFORMANCE_REPORT.md` §12. No password is stored here.

| File | What |
|---|---|
| 01-deploy.txt | test site g56-core-run1: backup, fail-closed gaps before migrate, migrate, triggers after |
| 02-mutation.txt | two mutations of `OLD_ROW_ONLY`, each caught; code restored byte-identical |
| g56-m1a-integration-results.json, g56-m1b-integration-results.json | G56 + G57 suite results with the change (32 passed); the committed files elsewhere were restored |
| 03-copy-build.txt | copy site build (scripts/build_copy.sh), 20k dataset, drain |
| series.log | console output of scripts/series.sh |
| results-a.jsonl | (a): 20k set, with vs baseline, 5+5 |
| size-a.json | archive size after (a) |
| size-b.json | the same rows after `ALTER TABLE … ROW_FORMAT=COMPRESSED KEY_BLOCK_SIZE=8` (copy only) |
| results-b.jsonl | (a) + compressed table: with vs baseline, 3+2 (the last baseline run did not happen: Docker stopped) |
| 04-cleanup.txt | copy site removed (D51) |
| scripts/ | build_copy.sh, series.sh (measure.py, extras.py, gen_dataset.py, drain.py are in evidence/g56-m4/scripts) |
| 05-compress-deploy.txt | (b) code on g56-core-run1: backup, migrate, archive Compressed, gaps |
| 06-compress-mutation.txt | mutation of `COMPRESSED`, caught by test_19; code restored |
| b-g56-m1a-integration-results.json, b-g56-m1b-integration-results.json | suite results with (b): 33 passed |
| sites-after.tsv | 24 dev DB fingerprints after (b) |
