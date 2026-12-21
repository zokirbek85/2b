#!/usr/bin/env bash
# 2B local test run (dev stack must be up: deploy/dev, project twob-dev).
#   scripts/test.sh            in-bench unit tests + API tests on dev.localhost
#   scripts/test.sh --control  also run C3 against vanilla.localhost (ERPNext without 2B; failures expected)
set -euo pipefail
cd "$(dirname "$0")/.."
SITE="${TWOB_SITE:-dev.localhost}"
echo "== in-bench tests ($SITE)"
for app in twob_core twob_uz; do
  docker exec twob-dev-backend-1 bench --site "$SITE" run-tests --app "$app"
done
if docker exec twob-dev-backend-1 bench --site "$SITE" list-apps | grep -q '^twob_ui'; then
  docker exec twob-dev-backend-1 bench --site "$SITE" run-tests --app twob_ui
fi
echo "== API tests ($SITE)"
.venv/bin/python -m pytest tests -q -p no:cacheprovider -rs
if [[ "${1:-}" == "--control" ]]; then
  echo "== control: C3 on vanilla.localhost (ERPNext only) — failures here demonstrate the gap 2B closes"
  TWOB_SITE=vanilla.localhost .venv/bin/python -m pytest tests/c3/test_approval_invariant.py -q -p no:cacheprovider || true
fi
