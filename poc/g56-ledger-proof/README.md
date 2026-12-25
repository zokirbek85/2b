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

## Status: copy only, the live originals stay (M2 not finished)

Step M2 of the [migration plan](../../docs/architecture/g56/G56_CORE_MIGRATION_PLAN.md) (§13) moves the proof here. It may only finish after M3, because `ui-run1.localhost` still has `twob_ledger` installed and the bench's `sites/apps.txt` lists it. Moving the originals now would break that site and every bench command that walks the app list.

So, for now:
- the originals stay where they are, unchanged;
- this folder is the preserved copy;
- nothing imports from here, and `poc/` is not on the Python path or in the test collection.

**Finishing M2, after M3 and with the PO's permission:**
1. Remove `apps/twob_core/twob_ledger/`, `tests/g56/` and `scripts/g56_benchmark.py`.
2. Remove the `twob_ledger` line from `sites/apps.txt`.
3. Check that nothing imports `twob_ledger` and that no site lists it.

**Rollback:** move the folders back.

## Running the copy

Not meant to run from here. `tests/conftest.py` loads `tests/policy/conftest.py` by a relative path, and the app must be on the bench's Python path. To rerun the proof, use the originals while they exist, or copy the folders back to their old places.
