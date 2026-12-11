# 2B Approval Engine and Permission Enforcement

Status: implemented in Sprint 1.1 (2026-12-11), app `twob_core`. This implements the PO's "Approval & Permission Policy: Final Decisions" (D12).
Related documents: [permission matrix](../security/permission-matrix.md), [security gaps](../security/security-gaps.md), [test report](../phase-1/sprint-1.1-test-report.md).

## 1. Principles

1. **Enforced at the document, not the screen.** Every check is a server-side document hook in `twob_core`. Desk, REST (`/api/resource`, `frappe.client.*`), RPC, bulk actions, Data Import, background jobs, the scheduler and integrations all end in `Document.submit()`, so they pass through the same check. Nothing relies on the frontend.
2. **No exemptions.** `Administrator`, `ignore_permissions` and users with *Submit* rights still cannot post a governed document without an approved, unchanged request. Holding the Submit permission is necessary but not sufficient.
3. **Configuration, not code.** Thresholds, levels, currencies, business units and conditions are data in **TwoB Approval Rule**, kept per legal entity. No limit is hardcoded.
4. **Least privilege.** Fourteen 2B roles receive exactly the rights in `permission_policy/policy.json`. A user with a 2B role cannot also hold a standard ERPNext/Frappe role, so no right is inherited from ERPNext defaults.
5. **Immutable trail.** Every request, approval, rejection, invalidation, posting and cancellation is written to **TwoB Approval Log**. Its controller refuses updates and deletes for every user, Administrator included.
6. **No framework changes.** ERPNext and Frappe are unmodified. The only interception of ERPNext behaviour is one `override_whitelisted_methods` entry (asset scrapping, section 6).

## 2. Components

| Component | Where | Purpose |
|---|---|---|
| TwoB Approval Rule (+ TwoB Approval Level) | `twob_core/twob_core/doctype/` | Configurable rule: company, document type, purpose (Submit / Dispose), currency scope, amount band, business unit (cost center), optional condition, priority, auto-post flag, ordered levels (role, optional named user). Versioned (track changes). |
| TwoB Approval Request | same | One approval cycle for one document: status Pending → Approved / Rejected / Invalidated; current level; snapshot of the levels; SHA-256 fingerprint of the document; `posted_on` (single use). Written only by the engine. |
| TwoB Approval Log | same | Append-only audit trail. Insert only by the engine; update and delete always refused. |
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
- **Role separation**: saving a User that holds a 2B role together with any non-2B role (other than the automatic All, Guest and Desk User) is refused.

## 7. Configuration without code (deliverable 3)

| What | Where in Desk | Who can change it |
|---|---|---|
| Approval rules: thresholds, levels, currency, business unit, conditions, auto-post | **TwoB Approval Rule** list and form (one rule per company × document type × band) | 2B System Administrator, 2B Company Administrator. Readable by CFO, Chief Accountant, Director, Auditor. |
| Stock operations per role; chart-of-accounts authority roles | **TwoB Security Settings** | 2B System Administrator, 2B Company Administrator |
| Company and warehouse scope of each user | **User Permission** | 2B System Administrator, 2B Company Administrator |
| Who holds which 2B role | **User** → Roles | 2B System Administrator |
| Pending approvals | Report **TwoB Pending Approvals** (filter by company) | Approver roles |
| Status and history of a document | Form → *Approval* menu: History / Send for approval / Approve / Reject; fields *Approval Status* and *Approval Request* | Anyone who can read the document |

The permission matrix itself is code-reviewed configuration (`policy.json`). It is applied on every migrate and verified by `tests/policy/test_matrix.py`. This is deliberate: changes to role rights go through review, not a Desk screen.

## 8. Extensibility

- **New governed document types:** create a rule. Custom approval fields are added automatically, and the generic hooks cover any submittable doctype, including future 2B doctypes such as payroll once Frappe HR is installed.
- **New actions** beyond Submit and Dispose (for example Cancel or Amend approval): add a purpose and a gate at that action's entry point, following the Dispose pattern.
- **New system posting routines:** add the routine to `SYSTEM_ORIGINS`, with a test.
- **Notifications** (email, Telegram) can hook into the request log without changing the engine.
