# G56 ledger proof (L8), preserved copy

The technical proof of G56, built on 2026-12-21 with the PO's permission L8, on `ui-run1.localhost` only. It is a separate Frappe app, `twob_ledger`: archive triggers on GL, payment and stock ledger rows, a cause register for reposts, and a late-entry control. The results are in [evidence/g56-proof/](../../evidence/g56-proof/README.md).

The accepted implementation is not this app. It is `twob_core/ledger/archive.py` (G56 M1-A′, decision D44), with its own table and trigger names.

## What is here

| Folder | Copy of | Content |
|---|---|---|
| `twob_ledger/` | `apps/twob_core/twob_ledger/` | the proof app (archive, runs, late-entry control, hooks) |
| `tests/` | `tests/g56/` | the 23 proof tests; they run only against `ui-run1.localhost` |
| `scripts/` | `scripts/g56_benchmark.py` | trigger cost measurement on `ui-run1` |

`CHECKSUMS.txt` shows that the copies were byte-identical to the originals when copied (2026-12-25).

## Status: moved (M2 done, 2026-12-25)

M3 removed `twob_ledger` from `ui-run1.localhost` on 2026-12-25. Its proof archive stays there, frozen: the ledger triggers were removed, and the archive's own refusal triggers kept. Then the originals were removed, so this folder is now the only copy of the proof code:
- `apps/twob_core/twob_ledger/` → here;
- `tests/g56/` → here;
- `scripts/g56_benchmark.py` → here;
- the `twob_ledger` line in `sites/apps.txt` → removed.

Nothing imports from here; `poc/` is not on the Python path or in the test collection. The M1-A′ repost test used 9 stock helpers from the proof library; they now live in `tests/g56_core/stock_lib.py`.

Evidence: [evidence/g56-m3/](../../evidence/g56-m3/README.md).

**Rollback:** move the folders back, put the `apps.txt` line back, and restore `ui-run1` from the backup named in the evidence.

## Running the copy

Not meant to run from here. `tests/conftest.py` loads `tests/policy/conftest.py` by a relative path, and the app must be on the bench's Python path. To rerun the proof, copy the folders back to their old places and install the app again on `ui-run1` only. To verify the frozen archive on `ui-run1`, load `twob_ledger/archive.py` from here by path in the site's console.
