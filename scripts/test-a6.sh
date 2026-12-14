#!/usr/bin/env bash
# A6 integration tests (local twob-audit project + dev stack). Several tests blind the dev DB audit for
# about a minute on purpose and restore it; they are therefore not part of scripts/test.sh.
#   scripts/test-a6.sh            all A6 tests
set -euo pipefail
cd "$(dirname "$0")/.."
docker compose -p twob-audit -f deploy/audit-vault/compose.yml ps --format '{{.Name}} {{.Status}}'
TWOB_A6=1 .venv/bin/python -m pytest tests/a6 -q -p no:cacheprovider -rs "$@"
# the DB audit must be back in its approved state afterwards
docker exec twob-dev-backend-1 bench --site dev.localhost execute twob_core.db_audit.check
