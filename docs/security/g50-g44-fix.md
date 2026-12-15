# G50 and G44: account takeover by Administrator, and rights outside the 2B roles

Date: 2026-12-15. Step 1 of the [security hardening plan](security-hardening-plan.md), approved by the Product Owner the same day (D32). Scope: local development only. No accounting right (A4) was opened. G43, G46, G47, G49 and G51 are unchanged.

> **Status: Closed (dev only).** The Product Owner accepted G50, G44 and the G52 fix on 2026-12-15, for commits `8fc9351` (code), `51b21c0` (tests), `4e7eddb` (evidence) and `6097f97` (documents). The acceptance covers the implementation and the test results in the local dev environment. It does not mean production-ready or pilot-ready.
>
> - Production: `twob_admin_web_access` must be set to `deny`.
> - The 23 skipped HTTP tests were not run and do not count as passed (section 4).
> - G43, G46, G47, G49 and G51 stay open. A4 rights stay closed.

| Gap | Before | Now |
|---|---|---|
| **G50** | On a site that allows web access, `Administrator` could enter any account | `Administrator` is refused on the web unless a site allows it. Where it is allowed (dev, test), every known way into another account is closed too |
| **G44** | Only rights of 2B roles were guarded. A right for `Guest` or `All`, a property setter, a script or a share opened data of all companies | Rights and everything that widens them change only through reviewed code, for every role and every user |

## 1. G50: rules now

| Rule | Where |
|---|---|
| Login, session, token and API key of `Administrator` are refused, unless the site config contains `twob_admin_web_access = allow`. A missing or misspelled value means refused | `access.py` |
| A session starts only in the functions where the owner proved a secret (password, second factor, own reset link, own login link). Any other code path is refused | `credentials.py`, `SIGN_IN` |
| The Setup Wizard sets up the company only: e-mail, password and name are dropped and the attempt is logged | `overrides/setup_wizard.py` |
| A finished setup cannot be opened again over REST, RPC or Desk | `policy_guard.guard_setup_state` |
| The list `installed_apps` is locked. Without it, one request switched off all 2B rules | `policy_guard.guard_default` |
| An outgoing mail account, and the mail domain it uses, change only by request of one 2B System Administrator and approval of another (`TwoB Mail Change`). `Administrator` does neither. The password is never shown | `mail_control.py` |
| Mail with a sign-in link does not stay readable in the mail queue when it cannot be sent | `mail_control.SecretMail` |
| OAuth tokens are not written for anybody, keys of other document types open no session, LDAP and social login cannot be switched on | `credentials.py` |

## 2. G44: rules now

`policy_guard.py` runs before validation, on delete and on rename. It also runs when code skips permissions or validation, and in background jobs. It lets through only install, migrate and patches.

| Object | Rule at runtime |
|---|---|
| Rights (`Custom DocPerm`, Role Permission Manager), roles, role profiles, `Custom Role`, document types | Refused for every role: `All`, `Desk User`, `Guest`, standard, custom and 2B |
| Client Script, Server Script, Webhook, Notification, Auto Email Report, web forms and pages, public document links | Refused |
| Property Setter, Customize Form | Refused. ERPNext's own settings pages may still set properties that only change the look |
| Custom Field | Ordinary fields are allowed. `ignore_user_permissions`, permission level, virtual fields, HTML, buttons and free JavaScript conditions are refused, and so is any change of 2B's own fields |
| Report | Report Builder reports without roles are allowed, because they follow the rights of the reader. Query and script reports and report roles are refused |
| DocShare | Refused. Taking a share away is allowed and logged |
| System Settings and Website Settings | The fields behind accounts, isolation, sharing and page code are locked |

**Audit.** Every refused attempt is logged as `Policy Change Refused` with user, time, role, document type, right given or removed, and company. Rights apply to all companies of a site, so the log then says "all companies"; for a share it names the company of the document. The entry survives the rollback of the refused request. Rights applied by `migrate` are logged as `Policy Applied`.

**Drift report.** `twob_core.policy_drift.report` compares the site with the reviewed list (`permission_policy/policy.json` and `shipped_rights.json`). It **removes nothing**. It runs daily and after each `migrate`, and logs `Policy Drift` once per new set of findings. System Administrators, Auditors and `Administrator` can read it. Correction is a separate, reviewed code change. One exception existed before: `migrate` restores the rights of the 2B roles themselves; now it also logs what it changed.

**Reviewed baseline.** The list holds 86 differences from Frappe's standard rights, mostly rights of `Employee Self Service` added by the installation of hrms, 4 property setters and 9 custom fields. It was generated on a new site. Before this change, dev.localhost had the same 86.

## 3. Attacks found during the work that the audit had not listed

All four worked on the old code and are refused now:

1. `Administrator` writes an OAuth token for another person and uses it as a session.
2. An own document type with API key fields opens a session as another person.
3. Changing `installed_apps` over REST switches off `twob_core`.
4. The reset link is read from the queue of a stopped mail account.

## 4. Tests

| Check | Result | Evidence (`evidence/sprint-1.3/`) |
|---|---|---|
| New attack tests over HTTP on the **old** code | 104 of 112 fail. In 89 the attack has its effect; 8 show only a missing audit entry; 4 call a function that did not exist; 3 fail because an earlier attack removed the rights | `g50-g44-before-fix-FAILED.log` |
| The same 112 tests on the new code | all pass | full runs below |
| Each protection rule removed on its own | 56 of 56 noticed by a test. The first run missed two rules; tests for them were added | `g50-g44-mutation-check.txt` |
| Policy after `migrate` | Rights identical before and after. A `Guest` right written directly into the database is reported and kept; a changed 2B right is restored and logged. Attacks after `migrate` are refused | `g50-g44-migrate-check.txt` |
| Two consecutive full runs on a new clean site, including G40–G42, G45 and G48 | Both green: 88 and 95 tests in the bench, 410 over HTTP. Audit chain intact after each run (4,206 and 6,803 entries). 23 HTTP tests are skipped as before: 22 A6 tests that change the dev database audit, 1 payroll measurement. Run 1 also skipped one bench test; run 2 ran it | `g50-g44-full-run1.log`, `g50-g44-full-run2.log` |
| Historic entries of the dev audit log | All 44,980 unchanged (same SHA-256). `migrate` added two `Policy Applied` entries. Drift report on dev: no findings | `g50-g44-dev-audit-log.txt` |

Tests: `tests/policy/test_admin_takeover.py`, `tests/policy/test_policy_guard.py`, and the modules of the same name in `twob_core/tests/`. One G45 test module changed: its test mail server is now set by two persons, its checks are the same. One G41 test now creates its role profile as reviewed code, because creating one on the site is refused; its check is the same.

Frappe allows 60 new users per hour and site. The suite creates more, so the test site has a higher limit (`throttle_user_limit`).

## 5. Found by the regression: HTML broke the audit chain (G52)

Frappe cleans HTML in a comment when it saves the entry, but 2B took the hash before that. Any approver who typed `<b>` into a comment caused a false "entry content changed" report. The defect is older than this change. The hash is now taken from the cleaned text. The check itself and all old entries are unchanged.

## 6. What changes for users

- Documents are not shared with single persons; access comes from a role. Assigning a document to somebody who has no right to read it is therefore refused, and so are the shares hrms creates for an approver without rights.
- Customize Form, Role Permission Manager, notifications, webhooks and query reports are not available on the site. They come with app code.
- A company of a country whose ERPNext setup adds rights (United Arab Emirates, Italy, South Africa) cannot be created at runtime. Uzbekistan is not affected.
- After an upgrade of Frappe, ERPNext or hrms the drift report must be reviewed and the list renewed.

## 7. What remains

- **The server console, the database root user and whoever can edit the site config** are outside the application (gaps G4, G24).
- **Where `Administrator` is allowed (dev, test)**, that account can still change print formats, letter heads and e-mail templates, and read data through System Console and backups. Production must be set to `deny`.
- Differences that already exist on a site are reported, not removed.
- LDAP and external login stay off until the Product Owner decides.
- G51, G49, G47, G43 and G46 are open, as planned.
