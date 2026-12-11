# 2B dev stack (`twob-dev`)

Local only. Loopback port 8092, own Docker network and volumes. Never used for production data.

```bash
cp deploy/dev/.env.example deploy/dev/.env      # then set local-only passwords
docker build -f deploy/dev/Dockerfile -t twob/erpnext-dev:16.62.0 .   # from repo root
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
