# Installing 2B on a new site

For the server operator. Status: tested on local development sites only. It does not make a site ready for a pilot or for production; the open conditions are in [security-gaps.md](../security/security-gaps.md) and [validation-plan.md](../architecture/validation-plan.md).

The order matters. Every step closes something that the next one relies on.

| # | Step | Command or place | Result |
|---|---|---|---|
| 1 | Create the site with ERPNext and, where it is approved, Frappe HR (D2) | `bench new-site <site> --install-app erpnext --install-app hrms` | Empty site, only `Administrator` |
| 2 | Set the time zone before 2B | `bench --site <site> execute frappe.db.set_single_value --args "['System Settings','time_zone','Asia/Tashkent']"`, then `bench --site <site> clear-cache` | The audit trail starts with the right time |
| 3 | Install 2B | `bench --site <site> install-app twob_core`, then `twob_uz` | Rights, security settings and stock limits are active at once. `Administrator` is refused on the web |
| 4 | Take the EVENT right from the database user again (G36) | [deploy/dev/README.md](../../deploy/dev/README.md) | Also after every restore |
| 5 | Finish the setup from the console, **without a user** | command below | Company and chart of accounts exist |
| 6 | Outgoing mail, from the console | `bench --site <site> execute twob_core.mail_control.bootstrap_mail`, see [deploy/dev/README.md](../../deploy/dev/README.md) | Must come before step 7: the administrators get their sign-in link by mail. The mail server must be reachable, Frappe connects to it at once. Later changes need two persons |
| 7 | Create two System Administrators | `bench --site <site> execute twob_core.access.bootstrap_admin --kwargs "{'email': '...', 'first_name': '...'}"`, once per person | From here on every change of access needs two persons |
| 8 | Approval rules for **each** company | Desk, TwoB Approval Rule: one person prepares, a second activates | The company can post. Without rules it posts nothing (G51) |
| 9 | Refuse `Administrator` on the web explicitly | `bench --site <site> set-config twob_admin_web_access deny`, restart the web workers | Production requirement of the Product Owner |
| 10 | Final check | `bench --site <site> execute twob_core.readiness.report` | Must answer `"ready": true`. Each open point is named |

Step 5, with the values of the company:

```
bench --site <site> execute frappe.desk.page.setup_wizard.setup_wizard.setup_complete --kwargs "{'args': {
  'language': 'English', 'country': 'Uzbekistan', 'timezone': 'Asia/Tashkent', 'currency': 'UZS',
  'company_name': '...', 'company_abbr': '...', 'chart_of_accounts': 'Standard',
  'fy_start_date': '2026-01-01', 'fy_end_date': '2026-12-31'}}"
```

## An ERPNext that is already in use

If the site has enabled accounts with ERPNext's own roles (System Manager, Accounts User and others), step 3 stops, names them and changes nothing. Such an account posts alone and is outside every rule of 2B.

1. Decide for each named account: disable it, or take its roles away.
2. Repeat step 3.
3. Continue with step 4. People get 2B roles by access change.

A disabled account that still holds such roles is not enabled again by 2B.

## A further company on a running site

The new company posts nothing until its approval rules are prepared by one person and activated by another. `twob_core.readiness.report` lists the document types that are still closed.

## After every upgrade or restore

Run `bench --site <site> migrate`, then steps 4 and 10, then review `twob_core.policy_drift.report`. Restart the web workers, the queue workers and the websocket service: each loads the 2B rules only at its start (G46, G54).

**Live messages (G54).** Start the websocket service with `node apps/twob_core/realtime/server.js`, never with `apps/frappe/socketio.js`. Check it after every restart:

1. `node apps/twob_core/realtime/health.js` in its container says "the 2B rule is in force".
2. `bench --site <site> execute twob_core.readiness.report` lists no problem about live messages or the websocket service.

If one of them reports a problem, no live messages are sent, or they are sent by an outdated rule. Work goes on; screens refresh only when they are loaded again.

| Message | What to do |
|---|---|
| No signal from the websocket service of 2B | It does not run, has no connection to Redis, or Frappe's own service was started. Check the start command, then restart it |
| Could not load the 2B rule | Look for "NOT SENT" in its log; compare `apps/twob_core/realtime/` with the release; restart it |
| Runs with other rules than installed | Restart it |
| Checks of live messages failed | The web server could not answer. Look at its log (`twob_live`) and at the last reason; no restart of the websocket service is needed |

**Audit trail (G55).** `migrate` puts two database triggers in place that refuse every change of the trail. `readiness.report` lists a missing one. After a restore also run `bench --site <site> execute twob_core.audit.verify_chain`.

- *Restore, always from a copy without the owner of the triggers.* A backup names the database account of the site as owner of the two triggers. `bench restore` creates that account again for the host it runs on, so MariaDB refuses the triggers (error 1227) and the restore stops in the middle, also for the same site. Restore this copy instead, then run `migrate`:

  ```bash
  gunzip -c backup.sql.gz | sed -E 's#/\*!50017 DEFINER=`[^`]*`@`[^`]*`\*/##' | gzip > restore.sql.gz
  ```
- *Binary logging on:* set `log_bin_trust_function_creators=1` on the database server before `migrate`, otherwise the triggers cannot be created (error 1419).
