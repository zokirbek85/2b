#!/bin/bash
# Full regression on the M1-A' test site, as scripts/test.sh: in-bench (twob_core, twob_uz), then API/browser tests.
cd /Users/zokir/Documents/Projects/2B
S=g56-core-run1.localhost
echo "# G56 M1-A' full regression on $S, HEAD $(git log -1 --format=%h) plus uncommitted M1-A' files, $(date '+%F %T')"
for app in twob_core twob_uz; do echo "== in-bench $app"; docker exec twob-dev-backend-1 bench --site $S run-tests --app $app 2>&1 | grep -v RuntimeWarning; done
echo "== API tests ($S)"
TWOB_SITE=$S .venv/bin/python -m pytest tests -q -p no:cacheprovider -rs 2>&1
echo "# finished $(date '+%F %T')"
