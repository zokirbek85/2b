# Evidence register, Sprint 1.3 (security G40–G55, N1)

One line per gap: where the weakness is proven on the old code, where each rule was removed on its own, and the full runs on new clean sites. The status of each gap is in [docs/security/security-gaps.md](../../docs/security/security-gaps.md).

| Gap | Weakness on old code | Rule removals | Clean-site full runs | Other |
|---|---|---|---|---|
| G40–G42 | `g40-g42-before-fix-FAILED.log` | `g40-g42-mutation-check.txt` | `g40-g42-full-run1/2.log` | |
| G43, G53 | `g43-before-fix-FAILED.log` | `g43-mutation-check.txt` | `g43-full-run1/2.log` | `g43-migrate-check.txt`, `g43-dev-check.txt` |
| G44, G50, G52 | `g50-g44-before-fix-FAILED.log` | `g50-g44-mutation-check.txt` | `g50-g44-full-run1/2.log` | `g50-g44-migrate-check.txt`, `hardening-audit/` |
| G45, G48 | `g45-before-fix-FAILED.log`, `g45-chain-order-before-fix-FAILED.log` | `g45-mutation-check-1/2.txt` | `g45-full-run1/2.log`, `g45-acceptance-run1/2.log` | `*-FAILED.log` of the setup attempts kept |
| G46 | `g46-before-fix-FAILED.log` | `g46-mutation-check.txt` | `g46-full-run1/3.log` (run 2 failed: `g46-full-run2-FAILED.log`) | `g46-migrate-check.txt`, `g46-dev-check.txt` |
| G47, G49, G51 | `g51-g49-g47-before-fix-FAILED.log` | `g51-g49-g47-mutation-check.txt` | `g51-g49-g47-full-run1/2.log` | `g51-g49-g47-install-check.txt` |
| G54 | `g54-before-fix-FAILED.log`, `g54b-before-fix-FAILED.log` | `g54-mutation-check.txt`, `g54b-mutation-check.txt` | `g54-full-run2…6.log` | `g54b-migrate-check.txt`, `g54b-dev-check.txt`, `g54b-dropped-connection.txt` |
| G55 | `g55-before-fix-FAILED.log`, `g55-rename-rewrites-audit-log.txt` | `g55-mutation-check.txt` | `g55-full-run1…9.log` (8 and 9 green) | `g55-migrate-check.txt`, `g55-restore-check.txt`, `g55-dev-check.txt`, `g55-parallel-renaming-deadlock.txt` |
| Baseline audit G40–G55 | — | — | `security-baseline/full-regression.log` | `security-baseline/clean-site-install-migrate.txt`, `probes-part1/2.txt` |
| N1 | `n1-before-fix-FAILED.log` | — (not run for N1) | `n1-full-run1.log`, `n1-full-run2.log` | `n1-clean-site-run1/2.txt`, `n1-dev-check.txt`; **accepted by the PO on 2026-12-18 (D40)**, commits `2214761` (code), `e5aa9f9` (tests), `76d2c4e` (evidence), `ad5908a` (docs) |

Removal of throw-away test sites: `test-site-cleanup.txt`. Sites still present, each removed only on the word of the Product Owner: g46-run1..3, g50-test, g54-run4..6, g55-run1..9, audit-run1, n1-run1, n1-run2.
