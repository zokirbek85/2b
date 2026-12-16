# Security hardening plan: G43, G44, G46, G47, G49 and two new gaps

Date: 2026-12-15. Status: **audit and plan only, waits for the Product Owner.** No application code, right, setting or migration was changed. Code examined: commit `70e89dc`.

> **Update, 2026-12-15:** the Product Owner approved step 1 and the eight decisions of section 8. G50 and G44 are implemented and, after acceptance by the Product Owner, closed (dev only), see [g50-g44-fix.md](g50-g44-fix.md). Update, 2026-12-16: step 2 (G51, G49, G47), step 3 (G43, with G53) and step 4 (G46) are accepted and closed as well (dev only), see [g51-g49-g47-fix.md](g51-g49-g47-fix.md), [g43-fix.md](g43-fix.md) and [g46-fix.md](g46-fix.md). The text below is the plan as it was approved.

## 1. Summary

| Gap | What is proven | Risk before | Risk now | Pilot blocker |
|---|---|---|---|---|
| **G50** (new) | `Administrator` can still sign in as any other person, in spite of the G45 fix, through the setup wizard or the mail server setting | – | **High** | Yes |
| **G44** | One rule added by `Administrator` opened the employee list to the internet without login; another setting switched off the separation of companies. Both survive `migrate` | Medium | **High** | Yes |
| **G51** (new) | A company without approval rules posts everything without approval: one accountant posted a payment of 900 million UZS alone | – | **High** | Yes |
| **G49** | On a new site a warehouse worker **posted** a write-off of 5 million UZS alone. The register said this was not possible | Medium | **High** | Yes |
| **G47** | 2B first, wizard second: the wizard stops. Wizard first, 2B second: the first user keeps 46 roles and posts 500 million UZS alone | Low | **High** (second order) | Yes |
| **G43** | Salary figures are readable in the change history by System Administrators, and by a Chief Accountant without a company limit | Medium | Medium | Before real salaries are entered |
| **G46** | Names and e-mail addresses of all users are visible to users of other companies, through five ways | Low | Low; Medium if unrelated companies share a site | Before unrelated companies share a site |

**About G45.** The protections accepted as G45 work as tested for System Administrators and for the direct ways of `Administrator`. G50 describes further ways of `Administrator` that the 55 attack tests did not cover. The statement in [g45-fix.md](g45-fix.md) that `Administrator` cannot enter another account is therefore not complete. That document was left as it is; G50 is tracked here.

**Proposed order:** G50 + G44, then G51 + G49 + G47, then G43, then G46. Reasons are in section 5.

### How it was tested

Attacks need writes, so they ran on two temporary sites (`hardening-probe`, `hardening-probe2`) in the dev stack, with the current code and invented data. Both sites and their databases were removed afterwards. `dev.localhost` was only read. Eleven of its tables (rights, roles, rules, settings, audit log, history) and the user list are identical before and after. Each result below was seen over HTTP unless marked *in process* or *from the code*.

Evidence: [evidence/sprint-1.3/hardening-audit/](../../evidence/sprint-1.3/hardening-audit/), files 1–13; the scripts are in `probes/`.

## 2. The gaps in detail

### G50 (new): `Administrator` can still take over an account

| Item | Finding |
|---|---|
| Cause | The G45 check sits on the User document. Frappe has functions that set a password or open a session without that document. The setup wizard calls `update_password` and `login_as` directly. The mark "setup finished" is an ordinary field that `Administrator` can clear over REST |
| Affected | `frappe.desk.page.setup_wizard` (`setup_complete`), *Installed Applications*, *Email Account*, *LDAP Settings* |
| Who is at risk | Every account of every company, administrators included |
| Impact | Maker-checker fails completely: one person holds two or more approvers. The audit trail then shows the names of the victims |
| Protection today | `twob_admin_web_access = "deny"` refuses `Administrator` on the web (tested in Sprint 1.2). **It is not the default**: without the setting, access is open |

| Way in | Result |
|---|---|
| Clear "setup finished", run the wizard with the e-mail of a System Administrator and a new password | **Works.** `Administrator` is signed in as that person; the owner's password no longer works. The trail has no *Credential Change* entry, only a general "Administrator Action" on *Installed Applications* |
| The same on a new site before the first setup | **Works** |
| Point the outgoing mail account to an own server, then use "Forgot password" for the CFO | **Works.** The link arrives at the attacker; signed in as CFO. The link is not stored in *Email Queue* |
| Own LDAP server | The G45 check lets the LDAP step pass for a System Administrator (*in process*). A complete sign-in was not tried |
| Own external login provider | **Refused and logged** by G45 |
| The wizard called by a System Administrator or a user without roles | **Refused** |

**Recommended**
1. `Administrator` web access is denied unless a site explicitly allows it. Test and dev sites set "allow".
2. On a 2B site the wizard never handles a user: the e-mail and password parts are refused, and "setup finished" cannot be cleared outside installation.
3. LDAP and external login providers stay off. Outgoing mail settings change only with a second named person (existing dual control).
4. A test lists every place in Frappe, ERPNext and HR that sets a password or opens a session. It fails when an upgrade adds one.

**Alternative:** only step 1. Cheap and effective for production, but one changed setting reopens everything.

**Changes:** `hooks.py`, `credentials.py`, `access.py`, a small wizard override, `dual_control.py`. **Migration:** none for 1, 2 and 4; additive fields for the mail approval in 3. **Effect on existing functions:** people who use `Administrator` in the browser must use named accounts; installation moves to the console.

### G44: rights outside the 2B roles are not protected

| Item | Finding |
|---|---|
| Cause | `access.guard_policy_perms` protects only roles whose name starts with "2B ". `policy.apply_permission_policy` also rewrites only those. `All`, `Desk User` and `Guest` apply to everybody automatically |
| Affected | *Custom DocPerm*, Role Permission Manager, *Property Setter*, *DocShare*, *Custom Role*, *Client Script*, *Webhook*, *Notification* |
| Who can do it | `Administrator`, and any account with ERPNext's *System Manager* role (see G47). 2B System Administrators are refused |
| Who is at risk | All companies; with `Guest` also persons without an account |
| Impact | Confidentiality: salaries and personal data. Company isolation. Operations: rights that nobody approved |
| Protection today | Each change is logged as "Administrator Action", but without saying which right was given. Posting by `Administrator` remains refused |

| Attempt by `Administrator` | Result |
|---|---|
| Right for a 2B role | Refused |
| Read on salary assignments for `Desk User` | The accountant and the System Administrator read the salary. Company limits still apply to the accountant |
| Read on Employee for `Guest` | The list opens **without login** |
| Create and submit on Journal Entry for `Desk User` | Accepted; a warehouse worker can open the list. Posting by that worker was not tried |
| `ignore_user_permissions` on the company field of Payment Entry | Accountants of both companies see **each other's payments** |
| Share one salary document; open the salary report to accountants; client script on the approval form; webhook and notification with salary data | All accepted. The effect of each was not tried. A client script runs in the browser of the approver |
| `migrate` afterwards | Added rights and the isolation switch **remain** |

On dev no such change exists today: no added right for an automatic role, no isolation switch, no client script or webhook (file 11).

**Recommended**
1. Rights of **every** role change only through the reviewed policy file, at installation or migration.
2. Settings that weaken protection are refused at runtime: `ignore_user_permissions`, permission levels, switching off the history, sharing of governed documents, report roles, scripts, webhooks, notifications on salary and finance documents.
3. After every `migrate` and once a day the rights are compared with the rights files of the installed apps plus the 2B policy (the present `erpnext_defaults.snapshot.json` covers only 15 document types) and each difference is reported. Nothing is removed automatically.
4. The log entry names the role, document type and right.

**Alternative:** add only `All`, `Desk User` and `Guest` to the present check. Smaller, but leaves the isolation switch, shares and scripts open.

**Changes:** `access.py`, `hooks.py`, `setup/policy.py`, `emergency.py`, the daily check in `audit.py`. **Migration:** none. **Effect:** print formats and ordinary custom fields stay possible; scripts and webhooks need a reviewed code change.

### G51 (new): no approval rule means no approval

| Item | Finding |
|---|---|
| Cause | `engine.check_submit` returns without a check when no rule exists for the document type; `find_rule` looks only at rules of the same company. Rules are installed by hand per company. Cancellation already works the other way round: without a rule it is refused |
| Affected | Every document that the approval policy covers, on every path, background jobs included |
| Who is at risk | Every new site, and **every new company on an existing site** |
| Impact | Financial: a single person posts payments, journal entries, write-offs and salary changes |
| Protection today | None; installing the reference rules is a manual step |
| Proof | Same site, same role, 900 million UZS: refused in the company with rules, **posted to the ledger** in the company without |

On dev, one company has 45 active rules, the second 1 and the third none.

**Recommended:** a company may post a document type of the approval policy only when an active rule for that type exists. Otherwise posting is refused with a clear message. Amounts below a limit keep working as today, because the rule exists and simply does not match.

**Alternative:** a company is "open for posting" only after a second person has confirmed its rules. Clearer for users, but needs a new field and a new step.

**Changes:** `approvals/engine.py`, `setup/demo.py`. **Migration:** none (the alternative: one additive field). **Effect:** companies without rules stop posting until rules are active; some tests need rules for their second and third company.

### G49: stock operation limits are not active on a new site

| Item | Finding |
|---|---|
| Cause | At installation the operation types do not exist yet (the wizard creates them), so an **empty** list is activated. The next `migrate` fills the list, but as a draft that needs a second person. `guards.validate_stock_scope` treats an empty list as "no limit" |
| Affected | `setup/policy.ensure_security_settings`, `guards.validate_stock_scope`; Stock Entry on every path |
| Who is at risk | All companies of a new site, until activation |
| Impact | Stock and ledger: write-offs by one worker |
| Protection today | Warehouse and company limits work. Approval helps only if rules are installed (G51) |

| State of the site | Write-off by warehouse staff |
|---|---|
| New, no rules, list empty | **Posted** (5 million UZS) |
| After `migrate`, list waits for activation | **Posted** (1 million UZS) |
| Rules installed, list still waits | Draft accepted, posting refused |
| List activated | Draft refused |

**Recommended:** installation activates the standard list at once, independent of the operation types on the site, and an empty list refuses stock entries for the two warehouse roles.

**Alternative:** only the refusal. Safe too, but the warehouse cannot work until a second person activates the list.

**Changes:** `setup/policy.py`, `guards.py`. **Migration:** none; existing active lists are not touched. **Effect:** none where the list is active, as on dev.

### G47: setup wizard and order of installation

| Item | Finding |
|---|---|
| Cause | The wizard gives the first user every role. If 2B is installed, the role check refuses and the wizard rolls back. If 2B is installed **later**, nobody checks the accounts that already exist |
| Affected | ERPNext setup wizard, `setup/policy.before_install` |
| Who is at risk | First order: nobody, the installation just stops. Second order: all companies |
| Impact | Second order: a superuser outside the 2B policy |
| Protection today | `bootstrap_admin` for the first administrators; the order is not enforced or described |

| Order | Result |
|---|---|
| 2B, then wizard with a first user | Error 403, nothing is created, the site stays usable. Without a first user it works |
| Wizard with a first user, then 2B | Installation succeeds. The user keeps 46 roles, *System Manager* included, posts a journal entry of 500 million UZS alone and gives a salary right to `Desk User` |

The dev site has such an account: `dev.admin@example.com`, enabled, with the standard roles, last sign-in 2026-12-10. It was not changed.

**Recommended**
1. The wizard on a 2B site creates the company only (shared with G50, step 2).
2. `before_install` lists enabled accounts with standard business roles or *System Manager* and stops. The operator removes the roles and repeats.
3. The daily check reports such accounts on existing sites.
4. An installation runbook with one fixed order and a final check that must be green.

**Alternative:** installation removes the roles itself. More convenient, but it changes accounts without a decision.

**Changes:** `setup/policy.py`, wizard override (G50), `audit.py`, a new runbook. **Migration:** none. **Effect:** installation over an existing ERPNext needs a clean-up first.

### G43: salary figures in the change history

| Item | Finding |
|---|---|
| Cause | `company_scope._condition` returns "no limit" for users without a company limit. The rule "history only of documents you may read" therefore applies only to limited users |
| Affected | *Version*: list, count, single record over REST, Desk. CSV export is refused |
| Who can read | System Administrators; also a Chief Accountant without a company limit. A Chief Accountant with a company, an accountant, a company administrator and a user without roles see nothing |
| Who is at risk | Employees of all companies. On dev the 6 administrator accounts are the only users without a limit |
| Impact | Confidentiality; nothing can be changed. Wider than salaries: payments, invoices, journal entries and approval requests too |
| Protection today | Salary documents themselves are refused; history is read only |
| Proof | The document gives 403; its history shows "7 777 777,00 → 8 888 888,00 so'm" |

Other logs: a System Administrator has no right on the error, access, activity, e-mail, deleted document, prepared report and approval logs. The approval log uses the same filter, so the fix covers it as well.

**Recommended:** apply the existing rule to every user except `Administrator`. Measured on dev data, read only, with a trial version of the query: 30,255 rows become 3,434 for a System Administrator; counting takes 42 ms instead of 16 ms, a page of 20 rows stays at 2 ms. All 3,500 salary assignment rows disappear.

Side effect: the history of *System Settings*, *Workflow*, *Email Account* and *Custom Field* also disappears, because the role has no right on them. A short fixed list of technical types can stay visible (decision 5).

**Alternative:** take the history right away from the System Administrator in the policy. Simple, but loses oversight and does not fix the Chief Accountant without a limit.

**Changes:** `company_scope.py`; `policy.json` only for the alternative. **Migration:** none. **Effect:** the Auditor and the CFO see the same as before for documents they may read.

### G46: user names and e-mail addresses across companies

| Item | Finding |
|---|---|
| Cause | Frappe treats the user list as common to the site. User has no company field, so company limits do not apply. Two Frappe functions read it without any check |
| Who is at risk | All users of the site |
| Impact | Confidentiality; helps targeted phishing |
| Protection today | User records do not open; phone, last sign-in and IP address are not returned; without login nothing is returned |

| Way (accountant of company 2) | Result |
|---|---|
| User list, search in link fields | All 14 users |
| Mention search `get_names_for_mentions` | Names and e-mails of everybody, **even for a user without any role** |
| `get_user_info_for_viewers` | Name and e-mail of any named account, also `Administrator` |
| Contact list | 14 contacts that Frappe creates for users, with e-mail and the phone field |

**Recommended:** limited users see users who share a company with them, plus themselves. The same rule for contacts that belong to a user, and for the two functions.

**Alternative:** only close the two functions and the contacts. The user list stays open, with less risk for assignment and approver fields.

**Changes:** `company_scope.py`, `hooks.py`, two overrides. **Migration:** none. **Effect:** choosing a person in assignments, shares and approval rules shows fewer names; each screen must be checked.

## 3. Architecture requirements

| Requirement | State | Closed by |
|---|---|---|
| Company isolation at all levels | Holds for documents; can be switched off by one setting; user list open | G44, G46 |
| Same control for API and Desk | Holds where checks sit on the document; the wizard, mention search and viewer functions bypass it | G50, G46 |
| Background jobs keep user and company | These gaps need no background job. The G49 and G51 checks sit on the document, so jobs meet them too; job tests are in section 6 | G49, G51 |
| `Administrator` does not bypass the policy | **Does not hold** | G50, G44 |
| Salaries not visible in history, logs, export | **Does not hold** for history; no other log found open to System Administrators | G43 |
| New site is protected from the start | **Does not hold** | G51, G49, G47 |

### Outside the protection of the application

A person with root, console or database access can change code, run any function, edit the database, set a password and change the site configuration, `twob_admin_web_access` included. No application fix prevents this. It is detected by the database audit (A5) and the separate audit vault (A6, local only until D8). For production: separate persons for server and application, no shared root account, witnessed console work, vault on another host.

## 4. Rules for all fixes

- G45 stays as it is: maker-checker, independent owner, complete audit. No test is relaxed.
- No destructive migration. No old audit entry is changed. Dev log entries stay as they are.
- No ERPNext or Frappe core change; only hooks, overrides and 2B code.
- Going back means reverting the commit; no data has to be restored. Additive fields may stay.
- No A4 right is granted.

## 5. Order of work

| Step | Content | Depends on | Why here | Estimate |
|---|---|---|---|---|
| 1 | G50 + G44 | Decisions 1–3, 7 | Same source: `Administrator` and *System Manager*. Every other control, G43 included, can be undone while this is open | 1.5–2 h |
| 2 | G51 + G49 + G47 | Decision 4; wizard part of step 1 | Money and stock move without a second person on every new site or company | 1.5–2 h |
| 3 | G43 | Decision 5 | Read only, few persons; small change | 0.5 h |
| 4 | G46 | Decision 6 | Lowest impact, most screens to check | 1 h |
| 5 | Acceptance | Steps 1–4 | Two full regressions on a new site | 0.5 h |

The estimate is working time of Claude Code, about 5–6 hours in total, and is rough. Its basis: setting up a new site and running the full regression twice took about 12 minutes on 2026-12-15. Waiting for decisions and review by people is not included.

**Difference from the order proposed by the Product Owner** (G43, G44, G49, G46, G47):
- G43 moves behind G44, because G44 gives the same salary to **every** employee with a login, and a fix of G43 could be undone through G44.
- G47 moves up to G49, because in one order of installation it leaves a superuser, and both belong to the same installation step.
- G50 and G51 are new and more serious than G43.

G43 can also be done first without a technical problem, if the Product Owner prefers.

## 6. Test plan

Every fix follows the G45 procedure: the attack test fails on the old code first; then the fix; then each new rule is removed in turn and a test must notice it.

| Gap | Security tests (REST, client API, Desk, job) | Functions that must keep working |
|---|---|---|
| G50 | Wizard with existing and new user, before and after setup; "setup finished" cleared by document and child row; own mail server; LDAP with a test server; external login; web access without a setting; list of password and session functions | Installation without first user; recovery by e-mail; own password change |
| G44 | Every role incl. `All`, `Desk User`, `Guest`; add, update, remove, reset; isolation switch; share; report role; script; webhook; notification; drift report after a change made directly in the database | `migrate`; matrix test; print format; custom field |
| G51 | Each covered document type in a company without rules; rule disabled or pending; second company; job; amount below the limit | All approval, payroll, asset and cancellation tests |
| G49 | New site before and after `migrate`; empty, pending and active list; both warehouse roles; job | Receipts and transfers by staff; stock tests |
| G47 | Both orders of installation; existing superuser; repeated installation | Fresh installation; C3 tests |
| G43 | Unlimited System Administrator, Chief Accountant, CFO, Auditor; list, count, one record, Desk, export; salary slip, payment, approval request | History for authorised readers; response time on dev data |
| G46 | Five ways above; two companies; user without a role; `Administrator` not shown | Assignment, approver in a rule, access change, timeline names |

**Mandatory in every full regression:** G40–G42 (32 HTTP + 11 in-bench tests), G45 (55 + 11) and G48 (1 + 1), as in the acceptance of 2026-12-15.

**Regression:** twice in a row on a new site, audit chain intact after each. The dev site cannot be used for this because its audit trail stays damaged by decision.

**Installation and recovery:**
1. New site, 2B first. Limits active, no posting without rules, before any other step.
2. Existing ERPNext with a first user, then 2B. Installation stops and names the account.
3. Second company on a running site. Nothing posts until its rules are active.
4. Backup, restore to a new site, `migrate`. Same rights, rules and limits; chain intact; EVENT right revoked again (G36).
5. Upgrade of a copy of the dev database. Drift report, no data changed.

## 7. Blockers for the pilot

1. **G50 and G44.** Until then maker-checker and company isolation depend on the honesty of whoever has the `Administrator` password.
2. **G51, G49 and G47.** A new pilot site would start without protection.
3. **G43** before real salaries are entered.
4. **G46** before companies of different owners share one site.

I also recommend not opening A4 rights before steps 1 and 2 are closed: A4 gives more people posting rights, which rest on the same approvals.

Still open from before: outgoing mail and account recovery, the third System Administrator, D2, D4, D8, D26, D29, D30, VAT rounding.

## 8. Decisions for the Product Owner

| # | Question | Recommendation |
|---|---|---|
| 1 | Is G50 handled as a separate gap, ahead of all others? | Yes |
| 2 | Is `Administrator` refused on the web unless a site allows it? | Yes; dev and test sites allow it |
| 3 | May rights, scripts, webhooks and isolation settings change only through reviewed code? | Yes. The alternative protects only the three automatic roles |
| 4 | Is posting refused in a company without active approval rules? | Yes, for all document types of the approval policy |
| 5 | Which history may a System Administrator see? | Documents they may read, plus *System Settings*, *Workflow*, *Email Account* and *Custom Field* |
| 6 | Whom may a user see in the user list? | Users who share a company |
| 7 | Do LDAP and external login stay off until a separate decision? | Yes |
| 8 | What happens to `dev.admin@example.com` on dev? | Disable it when step 2 is carried out; do not delete it |

Nothing starts before the Product Owner approves this plan.
