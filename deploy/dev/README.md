# 2B dev stack (`twob-dev`)

Local only. Loopback port 8092, own Docker network and volumes. Never used for production data.

```bash
cp deploy/dev/.env.example deploy/dev/.env      # then set local-only passwords
docker build -f deploy/dev/Dockerfile -t twob/erpnext-dev:16.62.0-hr .   # from repo root (includes Frappe HR, D15)
cd deploy/dev && docker compose -p twob-dev up -d                  # creates dev.localhost with erpnext + 2B apps
```

- 2B apps are bind-mounted from `apps/`; Python changes need `docker compose -p twob-dev restart backend queue-short queue-long scheduler frontend`.
- New patches / translations: `docker exec twob-dev-backend-1 bench --site dev.localhost migrate` and `bench compile-po-to-mo --app twob_uz`.
- Tests: `scripts/test.sh` (add `--control` to rerun C3 against `vanilla.localhost`, an ERPNext-only site kept as a control).
- Sites: `dev.localhost` (ERPNext + twob_core + twob_uz), `vanilla.localhost` (ERPNext only, control).
- The 2B permission policy (roles, matrix, settings) is applied automatically on every `migrate`.
- Reference approval rules for a company (configuration data, edit in Desk afterwards):
  `docker exec twob-dev-backend-1 bench --site dev.localhost execute twob_core.setup.demo.install_reference_rules --kwargs "{'company': '2B Test Co'}"`.
  The policy tests (`tests/policy/`) expect these rules on "2B Test Co".
- App assets (`/assets/twob_core/...`) are served through symlinks created in the image (Dockerfile). Rebuild the image after changing the Dockerfile.
- **Frappe HR (hrms)** is in the dev image for local development and testing only (D15): installed on `dev.localhost`, not on `vanilla.localhost`. Never copy this image to a server. Licence inventory: `docs/legal/frappe-hr-licence-review.md`. Payroll test masters: `bench --site dev.localhost execute twob_core.tests.payroll_setup.ensure_payroll_masters`.
- **First administrators** (no second person exists yet on a new site), console only, logged as `Bootstrap`:
  `docker exec twob-dev-backend-1 bench --site dev.localhost execute twob_core.access.bootstrap_admin --kwargs "{'email': 'admin1@example.test', 'first_name': 'Admin1'}"` (repeat for a second administrator). From the third administrator on this is refused. Without `password` (allowed on test sites only) the person gets a link by e-mail. All later role and User Permission changes are TwoB Access Change requests approved by a different administrator; rule and settings changes need activation by a second person.
- **Passwords of test users**: an account loses the password given at creation when it gets its first role (G45). Set one for a `*.test` user with `bench --site dev.localhost execute twob_core.tests.standard_users.set_password --kwargs "{'email': 'x@policy.test', 'password': '...'}"`.
- **Administrator web access**: `bench --site <site> set-config twob_admin_web_access deny`, then restart `backend` (web workers cache site config). Set `allow` and restart to undo. Every Administrator web session is logged in TwoB Approval Log.
- **DB audit (A5)**: the `db` service loads MariaDB `server_audit` with `FORCE_PLUS_PERMANENT` and events `CONNECT,QUERY_DDL,QUERY_DML_NO_SELECT,QUERY_DCL` into `/var/lib/mysql/server_audit.log` (100 MB × 9 rotation, statements up to 65,535 bytes). **No DB user is excluded**, application users included; SELECT is not logged. The application DB users have no `EVENT` privilege (EVENT DDL is not audited; `bench new-site`/`restore` grant it again, so revoke it after those). `twob_core.db_audit` checks this hourly and writes drift to the Error Log. `DB_AUDIT_EXCLUDE_USERS` is no longer used. Details and rollback: [docs/security/a5-dev-rollout.md](../../docs/security/a5-dev-rollout.md).
- **Audit chain**: `bench --site dev.localhost execute twob_core.audit.verify_chain` (also runs daily from the scheduler).
- **Browser tests**: `.venv/bin/pip install -r tests/requirements.txt && .venv/bin/python -m playwright install chromium`; screenshots go to `evidence/sprint-1.2/ui/`.
