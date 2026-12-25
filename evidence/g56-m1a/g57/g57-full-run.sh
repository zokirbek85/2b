#!/bin/bash
# Final acceptance: full regression on the fully configured M1-A' test site (twob_ui installed, payroll
# masters seeded by the named HR manager), like scripts/test.sh: in-bench twob_core, twob_uz, twob_ui, then API/browser tests.
cd /Users/zokir/Documents/Projects/2B
S=g56-core-run1.localhost
echo "# G57 (G55 owner check) full regression on $S, HEAD $(git log -1 --format=%h) plus uncommitted M1-A' files, $(date '+%F %T')"
for app in twob_core twob_uz twob_ui; do echo "== in-bench $app"; docker exec twob-dev-backend-1 bench --site $S run-tests --app $app 2>&1 | grep -v RuntimeWarning; done
echo "== API tests ($S)"
TWOB_SITE=$S .venv/bin/python -m pytest tests -q -p no:cacheprovider -rfEs 2>&1
echo "# finished $(date '+%F %T')"
