# 2B Approval Engine and Permission Enforcement

Status: implemented in Sprint 1.1 (2026-12-11, D12) and extended in Sprint 1.2 (2026-12-11, D13–D15: requester execution, cancellation approval, payroll, dual control, access changes, audit chain, Administrator hardening; sections 9–14). App `twob_core`.
Related documents: [permission matrix](../security/permission-matrix.md), [security gaps](../security/security-gaps.md), test reports [1.1](../phase-1/sprint-1.1-test-report.md) and [1.2](../phase-1/sprint-1.2-test-report.md).

## 1. Principles

1. **Enforced at the document, not the screen.** Every check is a server-side document hook in `twob_core`. Desk, REST (`/api/resource`, `frappe.client.*`), RPC, bulk actions, Data Import, background jobs, the scheduler and integrations all end in `Document.submit()`, so they pass through the same check. Nothing relies on the frontend.
2. **No exemptions.** `Administrator`, `ignore_permissions` and users with *Submit* rights still cannot post a governed document without an approved, unchanged request. Holding the Submit permission is necessary but not sufficient.
3. **Configuration, not code.** Thresholds, levels, currencies, business units and conditions are data in **TwoB Approval Rule**, kept per legal entity. No limit is hardcoded.
4. **Least privilege.** Fourteen 2B roles receive exactly the rights in `permission_policy/policy.json`. A user with a 2B role cannot also hold a standard ERPNext/Frappe role, so no right is inherited from ERPNext defaults.
5. **Immutable, tamper-evident trail.** Every request, approval, rejection, invalidation, posting, cancellation, configuration change, access change and Administrator session is written to **TwoB Approval Log**. Its controller refuses updates and deletes for every user, Administrator included, and every entry is hash-chained to the previous one (section 13).
6. **No framework changes.** ERPNext and Frappe are unmodified. The only interception of ERPNext behaviour is one `override_whitelisted_methods` entry (asset scrapping, section 6).

## 2. Components

| Component | Where | Purpose |
|---|---|---|
| TwoB Approval Rule (+ TwoB Approval Level) | `twob_core/twob_core/doctype/` | Configurable rule: company, document type, purpose (Submit / Cancel / Dispose / Post Payroll), closed-period role, currency scope, amount band, business unit (cost center), optional condition, priority, auto-post flag, ordered levels (role, optional named user). Versioned (track changes). |
| TwoB Approval Request | same | One approval cycle for one document: status Pending → Approved / Rejected / Invalidated; current level; snapshot of the levels; SHA-256 fingerprint of the document; `posted_on` (single use). Written only by the engine. |
| TwoB Approval Log | same | Append-only audit trail. Insert only by the engine; update and delete always refused, also by the database (G55). Names are text: an entry keeps the name a document had at the time. |
| TwoB Security Settings | same (single) | Stock operations allowed per role; roles with chart-of-accounts authority. |
| Engine | `twob_core/approvals/engine.py` | Rule matching, fingerprint, hooks, whitelisted API (`request_approval`, `approve`, `reject`, `get_status`, `get_my_pending_approvals`). |
| Guards | `twob_core/guards.py` | Chart-of-accounts controls, stock scope, deletion of posted records, role separation on User. |
| Asset disposal gate | `twob_core/overrides/assets.py` | Wraps ERPNext's `scrap_asset` endpoint; requires an approved Dispose request. |
| Policy applier | `twob_core/setup/policy.py` | Creates roles, applies the matrix as Custom DocPerm, adds approval fields, account audit, settings. Runs on install and **after every migrate** (idempotent). |
| Reference rules | `twob_core/setup/demo.py` | Starter rule set for a company (configuration data). |
| UI | `public/js/twob_approval.js`, report **TwoB Pending Approvals** | Approval panel on every governed form (status indicator, history, Send for approval / Approve / Reject). Dashboard of requests the user may decide. |
| C3 workflow guard | `twob_core/approval.py` | Closes Frappe's workflow bypass (direct submit jumps to the first submitted state) for doctypes that also use a Frappe Workflow. |

## 3. Life cycle

```
 draft ──request_approval──▶ Pending L1 ──approve──▶ Pending L2 … ──final approve──▶ Approved ──post──▶ (posted_on set)
                               │                       │                               │
                               └──reject──▶ Rejected   └── material change ──▶ Invalidated + new Pending at L1
```

- **Request** (`request_approval(doctype, name, purpose)`): needs write permission on the document. The engine selects the rule, snapshots its levels, stores the fingerprint and logs `Requested`. A rejected document cannot be re-requested unchanged.
- **Approve / reject**: the caller must hold the level's role (and be the named user, if one is set) and be able to read the document, which enforces company scope through User Permissions. The caller must not be the owner, the requester, or an approver of an earlier level. `Administrator` and `Guest` can never decide. A rejection needs a reason.
- **Final approval**: if the rule has *Post automatically on final approval* set, the document is submitted (or the asset scrapped) in the same transaction, so a posting error rolls the approval back. Posting runs **under the requester's identity**. The approval authorizes the governed document itself; documents ERPNext creates as side effects (for example Asset Movement) still need the requester's own rights. An approval therefore grants nobody new powers. The log records both the approver and the posting.
- **Without auto-post**: anyone with Submit permission may post the approved document. The check at posting time is the same.
- **Material change**: every draft save recomputes the fingerprint. A change to an approved or pending document marks the request **Invalidated** and opens a new request at level 1, requested by the person who made the change (who therefore cannot approve it). Non-material fields such as remarks do not invalidate.

## 4. The posting check (`before_submit` and again `on_submit`)

For every submittable document:

1. Skip only during install, migrate and patches. These are server-side states a client cannot set.
2. If the document is a Journal Entry created by one of the listed ERPNext system routines (depreciation schedule, scrap of an approved disposal, reversal of depreciation, revaluation of an approved Asset Value Adjustment, exchange gain/loss on reconciliation, deferred revenue, common-party netting), log `System Posting` and allow it. The origin is detected from the Python call stack, which an HTTP client cannot influence. A JE that merely *says* `voucher_type = Depreciation Entry` is still a manual JE (tested).
3. If the latest request is **Rejected**, refuse, even if the document has since been edited below every threshold. This stops invoice splitting.
4. Find the rule. If none applies, allow.
5. Require the latest request to be **Approved**, unused (`posted_on` empty), granted under the **same rule** that applies now, and to carry the **same fingerprint** as the document being posted. Otherwise refuse with `ApprovalRequiredError` (HTTP 403).
6. In `on_submit`, mark the request used and log `Posted`. The check runs twice in one transaction, so ledger rows written in between are rolled back on failure.

## 5. Rule selection

A rule matches when it is enabled, its company, document type and purpose match, and:

- **Currency scope:**
  - *Any currency*: the amount is the company-currency amount (for example `base_grand_total`), so a USD invoice is measured in UZS.
  - *Specific currency*: only documents in that currency, measured in that currency.
- **Amount band:** `min ≤ amount < max`, where `max = 0` means no upper limit. Default amount fields per doctype:
  - PI, SI, PO, SO, PR, DN: grand total.
  - PE: paid or received amount.
  - JE: total debit.
  - Asset: net purchase amount.
  - Asset Value Adjustment and Stock Reconciliation: the difference.
  - Stock Entry: the larger of incoming and outgoing value.
  - Any rule can override its amount field.
- **Business unit:** the document or any of its rows uses the rule's cost center.
- **Condition:** an optional expression such as `doc.payment_type == 'Pay'`.
  - It is evaluated by Frappe's `safe_eval` against an attribute-only snapshot of the document, so a condition cannot call methods on the real document.
  - A condition that raises an error blocks posting (fail closed).

If several rules match, the **strictest** wins:

1. Highest priority.
2. Then most levels.
3. Then currency-specific before any-currency, and cost-center-specific before general.
4. Then the higher minimum.

Each rule's levels apply in full. Rules are not merged.

## 6. Other controls

- **Asset disposal**:
  - ERPNext's *Scrap Asset* endpoint is routed to `twob_core.overrides.assets.scrap_asset`. It requires an approved, unused Dispose request whose fingerprint matches, then calls ERPNext's own implementation.
  - The resulting Asset Disposal JE is a recognised system posting.
  - An asset sale through a Sales Invoice is governed by an SI rule with the condition `any(i.is_fixed_asset for i in doc.items)`.
- **Chart of accounts** (Account validate and on_trash):
  - These need chart authority:
    - creating group accounts;
    - changing structural fields: parent, group flag, root type, report type, account type, number, company, currency, freeze, balance-must-be, critical flag;
    - any change to critical, root, group or company-default accounts.
  - Chart authority is set in Security Settings. The default is Chief Accountant, CFO and System Manager.
  - Deactivation is refused when any of these remain:
    - a non-zero balance;
    - a company default;
    - a mode-of-payment, party, item or asset-category default;
    - active child accounts.
  - Deletion is refused if any GL or payment-ledger entry exists.
  - Every change is versioned.
- **Stock scope** (validate on Stock Entry, Stock Reconciliation, Purchase Receipt and Delivery Note):
  - **Company:** the document's company must be among the user's Company permissions.
  - **Warehouse:** warehouse roles must have at least one Warehouse permission, and every warehouse in the header and rows must be permitted.
  - **Operation type:** the Stock Entry Type must be allowed for the user's roles.
- **Posted records**: submitted and cancelled financial documents, and all GL, payment-ledger and stock-ledger rows, cannot be deleted by anyone, Administrator included. Corrections are made by cancellation (reversal) or adjustment.
- **Role separation** (D13): a User that holds a 2B role may additionally hold only the technical roles in `policy.json → technical_roles` (today `Desk User`) and the automatic All/Guest. Any standard ERPNext/Frappe business role is refused, both when an access change is requested and when the User is saved (section 12).

## 7. Configuration without code (deliverable 3)

| What | Where in Desk | Who can change it |
|---|---|---|
| Approval rules: thresholds, levels, currency, business unit, conditions, auto-post | **TwoB Approval Rule** list and form (one rule per company × document type × purpose × band) | Edited by 2B System / Company Administrator; **effective only after activation by a second person** (System/Company Administrator or CFO), section 11. Readable by CFO, Chief Accountant, Director, Auditor. |
| Stock operations per role; chart-of-accounts authority roles | **TwoB Security Settings** | Same dual control as rules |
| Company and warehouse scope of each user | **TwoB Access Change** (request + approval by a different administrator) | 2B System Administrator, 2B Company Administrator (not for administrator roles) |
| Who holds which 2B role | **TwoB Access Change** | Same; administrator roles only by 2B System Administrators |
| Pending approvals | Report **TwoB Pending Approvals** (filter by company) | Approver roles |
| Status and history of a document | Form → *Approval* menu: History / Send for approval / Approve / Reject; fields *Approval Status* and *Approval Request* | Anyone who can read the document |

The permission matrix itself is code-reviewed configuration (`policy.json`). It is applied on every migrate and verified by `tests/policy/test_matrix.py`. This is deliberate: changes to role rights go through review, not a Desk screen.

## 8. Extensibility

- **New governed document types:** create a rule. Custom approval fields are added automatically, and the generic hooks cover any submittable doctype, including future 2B doctypes such as payroll once Frappe HR is installed.
- **New actions** beyond Submit, Cancel, Dispose and Post Payroll (for example Restore asset or Amend): add a purpose and a gate at that action's entry point, following the Dispose pattern.
- **New system posting routines:** add the routine to `SYSTEM_ORIGINS`, with a test.
- **Notifications** (email, Telegram) can hook into the request log without changing the engine.

## 9. Execution as the requester (D13)

**Administrator never executes an approved action** (PO, 2026-12-12; gap G25): `_require_approved`
refuses Administrator and Guest for every governed submit and cancel, also when the rule does not
auto-post. An approved action is executed by a named user with the rights for it, or, with auto-post,
as the requester. Payroll "Posted" and "Cancelled" entries record the requester, the approvers and
the executor separately ("executed by X with the rights of Y" for auto-execution).

On final approval with auto-post, `_execute` re-validates the **requester's** rights at that moment (user enabled; the purpose's permission on the document: submit / cancel / write; plus Journal Entry submit for a disposal and Salary Slip submit for payroll posting), then switches the session to the requester, performs the action **without** `ignore_permissions`, and switches back. The approver's rights are never used, and nothing is posted with elevated rights. If the requester lost the right after requesting (for example a role removed by an access change), the final approval fails, the request stays Pending, and nothing is posted (tested). `request_approval` refuses a requester who does not hold the right in the first place.

Rejected documents (Submit purpose) stay permanently blocked, also after edits. **Create corrected copy** (`create_corrected_copy`) makes a new draft whose `twob_supersedes` field references the rejected document; both documents get a `Corrected Copy` log entry. Rejected Cancel and Dispose requests also block the same action permanently.

## 10. Cancellation approval (D14)

- `before_cancel` / `on_cancel` hooks on every doctype. The posted financial, stock, asset and payroll document types in `CANCEL_GOVERNED` (JE, PE, PI, SI, POS Invoice, PR, DN, Stock Entry, Stock Reconciliation, LCV, Asset, Asset Value Adjustment, Asset Capitalization, Asset Repair, Period Closing Voucher, Exchange Rate Revaluation, Invoice Discounting, Subcontracting Receipt, Payroll Entry, Salary Slip, Expense Claim, Salary Structure Assignment, Additional Salary) can be cancelled only with an approved, unused, unchanged **Cancel** request. If no Cancel rule matches, cancellation is refused (fail closed).
- **Mandatory reason**, stored on the request and in the log. **Separation of duties** as for posting: the requester (and the owner) cannot approve. **Levels** are configured per doctype, amount, company and cost center like any rule (reference: JE/PE/PI/SI Chief Accountant, ≥ 100m + CFO; stock Warehouse Manager + Chief Accountant; assets Chief Accountant + Director; payroll HR Manager + CFO).
- **Reversal, not deletion:** `Accounts Settings → enable_immutable_ledger` is set by the policy applier, so ERPNext posts reversing GL rows dated on the cancellation date and keeps the original rows. Deletion of posted or cancelled records stays refused for everyone.
- **Closed periods:** when the posting date is in a closed period (company `accounts_frozen_till_date`, a closed Accounting Period for the doctype, or a submitted Period Closing Voucher), the request gets one extra level: the rule's *closed period role* (default CFO). The requester must additionally pass ERPNext's own frozen-period check (`role_allowed_for_frozen_entries`, set to 2B Chief Accountant).
- **Audit links:** request (`reason`, `closed_period`) → `Requested` / `Approved` / `Final Approval` log entries → `Cancelled` entry with the reason and the number of ledger rows after reversal, all on the original document; ERPNext links the reversal rows to the same voucher.
- A change to an allowed-on-submit field invalidates an open Cancel request (`on_update_after_submit`).

## 11. Dual control of configuration (gap 1)

`twob_core/dual_control.py`. TwoB Approval Rule and TwoB Security Settings keep an **active configuration** (JSON snapshot) next to the editable draft. The engine (`_active_rules`, cached) and the guards (`active_settings()`) read only the active configuration. Saving an edit sets *Pending activation* and records the editor in `pending_changed_by`; engine-owned fields cannot be set by the client. `activate(doctype, name)` requires a 2B System Administrator, Company Administrator or CFO who is not among the pending editors; Administrator is refused. Every change and activation is logged (`Config Changed`, `Config Activated`). An active rule cannot be deleted. The first configuration of a new site is activated by a logged console bootstrap (`bootstrap_activate`, `Bootstrap` log entry).

## 12. Access changes (gap 2) and role clarification (D13)

`twob_core/access.py`. Role assignments on User and every User Permission change go through **TwoB Access Change**: `request_access_change` (reason mandatory; not for oneself; not by Administrator; least-privilege check on the resulting role set) → `approve_access_change` / `reject_access_change` by a different administrator who is neither the requester nor the affected user. Administrator roles can be requested and approved only by 2B System Administrators. Direct edits are refused by guards on User, User Permission, and Custom DocPerm/Role for 2B roles (the Role Permission Manager cannot change 2B rights; they come from `policy.json` on migrate). The first two administrators of a site are created by `bootstrap_admin` from the server console (logged). Technical roles (`Desk User`) give UI access only, no document rights; business authorization comes only from 2B roles and rules.

**Limits added on 2026-12-14** ([g40-g42-fixes.md](../security/g40-g42-fixes.md)): only 2B and technical roles can be granted, to any user (G41). An administrator with a company limit handles only users, companies and values inside it, as requester and as decider (G42). A user with a company limit reads only audit rows about documents they may read (G40, `company_scope.py`).

**Account protection, 2026-12-15** ([g45-fix.md](../security/g45-fix.md)): sign-in data of an account with roles is set only by its owner; `request_account_recovery` + `approve_access_change` by two administrators mails a link to the owner; accounts are not renamed, merged or impersonated; the first 2B role and any administrator role remove earlier sign-in data.

**Policy protection, 2026-12-15** ([g50-g44-fix.md](../security/g50-g44-fix.md)): rights of *every* role, property setters, scripts, webhooks, notifications, shares and report roles change only through reviewed code (`policy_guard.py`); `policy_drift.py` reports differences and removes nothing. The outgoing mail account changes by request and approval of two System Administrators (`mail_control.py`).

**No rule, no posting, 2026-12-15** ([g51-g49-g47-fix.md](../security/g51-g49-g47-fix.md)): for the twelve document types of the approval policy (`SUBMIT_GOVERNED`) a company needs an active posting rule; without one the posting is refused, as cancellation already was. `twob_core.readiness.report` lists what a company cannot post yet.

## 13. Tamper-evident audit trail and DB access (gap 4)

`twob_core/audit.py`. Each TwoB Approval Log entry stores `prev_hash` and `entry_hash = SHA-256(prev_hash + canonical entry)`; the last entry is read `FOR UPDATE`, so concurrent writers are serialized. `verify_chain()` (whitelisted, needs read on the log) recomputes the chain and reports changed and missing entries; a daily scheduler job logs an Error Log entry on failure. Tests prove that a direct SQL `UPDATE` or `DELETE` is detected. A database superuser could rewrite the whole chain consistently; anchoring the chain head outside the database is a production item (gap G24). At the DB layer the dev stack loads MariaDB `server_audit` (CONNECT, DDL, DML, DCL) for every DB user except the application users; root access is logged (tested).

## 14. Administrator hardening (gap 3)

Administrator cannot request or decide approvals, activate configuration or decide access changes, in a web request, in-process or in a background job (tested in the RQ worker). Every Administrator web session is logged (`Administrator Session`). Unless the site config contains `twob_admin_web_access = "allow"` (development and test sites only; since 2026-12-15 refusal is the default, G50), login and every web/API request as Administrator are refused (`Administrator Session Refused` is logged). Site config is cached by the web workers: the setting takes effect after a backend restart. Console (`bench`) access remains the break-glass path and is outside the application (gap G4).

## 14a. Administrator never performs business actions; emergency access (D18, 2026-12-12)

- **Ban** (`twob_core/admin_policy.py`, `doc_events["*"]` `before_submit` (first hook), `before_cancel`, `before_update_after_submit`): Administrator and Guest cannot submit, post, cancel or change after submission any **business document**. A business document is any submittable type of the modules Accounts, Assets, Buying, Selling, Stock, Manufacturing, Subcontracting, Projects, CRM, Maintenance, Quality Management, Regional, HR and Payroll, plus every governed or cancel-governed type and Transaction Deletion Record (about 130 types on the dev site). The ban applies on every path: REST, the Desk form, the console, background jobs and the scheduler.
- **Exceptions:**
  - install, migrate and patch;
  - system postings recognised by the engine (`SYSTEM_ORIGINS` / payroll origins), whose approval the engine checks;
  - technical documents that the scheduler submits as Administrator (`TECHNICAL_DOCTYPES`: reposting, deferred-accounting runs, payment-reconciliation runs, BOM update log, leave ledger).
- **Audit:** each refused attempt is written as "Administrator Action Refused" once the caller's transaction ends (rollback or commit). The entry names the context: web, console or background job.
- **Approvals:** Administrator cannot request, approve or execute an approved action (§9, §14).
- **Chart of accounts:** Administrator has no chart authority. Only roles starting with "2B " in the chart-authority setting count; `System Manager` is ignored.
- **Recording of Administrator writes:** every document Administrator writes (insert, update, delete, submit, cancel) from the console or the web goes into the hash chain as "Administrator Action". Scheduler jobs, install and migrate are not recorded.
- **Emergency window** (`twob_core/emergency.py`):
  - Opened with `start(operator, reason, ticket)` and closed with `finish(summary)`, only from the server console as Administrator. It is refused over the web and in jobs. One window per console process.
  - Operator, ticket and a reason of at least 20 characters are mandatory.
  - "Emergency Access Started", one "Emergency Action" per document written, and "Emergency Access Finished" (with the action count) are written to the hash chain.
  - The daily integrity check reports any window that was never finished.
  - **The window grants nothing:** every business control, approval, dual control and access guard stays in force inside it. This is tested.

## 15. Payroll (Frappe HR, local development only, D15)

| Step | Control |
|---|---|
| Salary change (Salary Structure Assignment), Additional Salary | Submit rules: HR Manager + CFO / HR Manager |
| Payroll Entry submit (creates **draft** slips only) | Submit rule: HR Manager (another than the requester) |
| Posting the slips and the accrual Journal Entry | **Post Payroll** request on the submitted Payroll Entry: HR Manager + CFO. Its fingerprint covers every computed slip (employee, gross, deductions, net, payment days), so any recalculation invalidates it. **Atomic (Sprint 1.3B / B1):** on final approval `twob_core.approvals.payroll.post_payroll` locks all slips, re-checks the approval, submits every draft slip and creates the accrual (and employer-contribution) entries in the approver's single transaction, verifies that every slip is submitted and linked to a submitted entry, then marks the request used once. Any error, in any slip or entry, rolls everything back. Frappe HR's own `submit_salary_slips` (partial, per-slip savepoints, commits) is refused on 2B sites through `override_doctype_class` (`overrides/payroll.py`); slips and accrual entries are system postings only while the 2B routine posts that Payroll Entry. For rules without auto-post, a user with the execution rights (Payroll Entry write + Salary Slip submit; not Administrator) posts later with `post_approved_payroll`, the same rule as for any approved document without auto-post. **Failures (B2):** `run_posting` rolls the transaction back, then writes a "Posting Failed" audit entry (committed on its own, in the hash chain) and re-raises; the approval stays unconsumed and can be retried. Slips are posted in name order. Before the request is marked used, the fingerprint of what was actually posted must still equal the approved one. Failure tests use `twob_core.testing` fault points (`salary_slip.before_submit`, `payroll.accrual_on_submit`, `payroll.before_mark_used`), armed from the console only and inert unless the site has `allow_tests`. |
| Salary Slip outside a payroll run | Submit rule: HR Manager + CFO |
| Cancellation of a posted payroll | **Cancel request on the Payroll Entry** (HR Manager + CFO). **Atomic (Sprint 1.3B / B3):** `TwoBPayrollEntry.cancel` → `twob_core.approvals.payroll.run_cancellation` → `cancel_payroll` re-checks the approval, then runs Frappe HR's synchronous cancellation (never its >50-slip background job) in one transaction: every slip is cancelled and **kept** (Frappe HR would delete it; drafts are still deleted), every payroll journal entry is reversed by the immutable ledger, then the result is verified (all slips and entries cancelled, original GL rows kept, reversal rows equal in number and netting to zero). Slip and journal-entry cancellations are system cancellations only while that routine runs (`PAYROLL_CANCEL_ORIGINS`). A slip or the accrual entry of a posted payroll **cannot be cancelled on its own** (refused at request time and in `before_cancel`). Any failure rolls back and commits a "Cancellation Failed" entry; the approval stays unused. The "Cancelled" entry names reason, slips, entries, requester, approvers and executor. |
| Cancellation of other payroll documents (salary assignment, additional salary, a slip outside a payroll) | Cancel rules: HR Manager + CFO |

Without the Post Payroll approval nothing can post slips or payroll entries: Frappe HR's bulk submission is refused outright, and a direct slip submit needs the "Salary slip outside payroll" approval. HR roles have no ledger access; accountants, warehouse and sales roles cannot read salaries; CFO and Chief Accountant read only. HRMS rolls back its own transaction when slip creation fails; the engine then reports the payroll error recorded on the Payroll Entry instead of a misleading approval message.
