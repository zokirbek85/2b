# C1 discovery report: ginning joint cost

Date: 2026-12-21. Phase A, analysis and design only. No C1 code exists.
**Status: C1 — A PHASE DOCUMENTATION COMPLETED / PENDING GL ARCHITECTURE DECISION**

C1 splits the cost of a ginning run (raw cotton and processing) between fiber, cotton seed and linter. It is a mandatory condition of [ADR-0001](../../adr/0001-erp-foundation.md).

**Conclusion.** C1 can be built without changing ERPNext or Frappe. The open obstacle is not the split: when stock value is recalculated, ERPNext deletes posted GL rows and writes new ones. On the development site this is proven for one document. It is solved separately and before C1, see [C1_REVALUATION_CANCELLATION_RISK.md](C1_REVALUATION_CANCELLATION_RISK.md).

## 1. Decisions of the Product Owner (2026-12-21)

| Subject | Decision |
|---|---|
| Module | C1 approved |
| Method | Relative market value at the split-off point approved **as the basis of the design**. As an accounting policy it still waits for the Chief Accountant |
| Roles | Model B: warehouse staff enter, the warehouse manager confirms quantities, the Chief Accountant approves the final calculation |
| Rewriting of GL rows | Separate task before C1; registered as gap G56. An unchangeable copy with a measured restriction (options 2 and 1) is the main candidate, **not finally approved** |
| Test site | Only the existing `ui-run1.localhost` |

## 2. How sure each statement is

These marks are used in all seven documents.

| Mark | Meaning |
|---|---|
| **[code]** | Read in the installed source code. Not executed |
| **[data]** | Seen in existing local data with a read-only query |
| **[calc]** | ERPNext's own calculation run in memory in a read-only database session; nothing was saved |
| **[assumption]** | Not checked. Must be tested in phase B |

Nothing here has been tested by posting, cancelling or reposting a document.

## 3. State of the repository and of the test site

- Branch `phase-1/sprint-1.3`, HEAD `d10a4b4`. Not committed: four documents and `docs/accounting/` from the C2 work, and these seven files.
- Frappe 16.65.0, ERPNext 16.62.0. Paths below that start with `erpnext/` or `frappe/` are inside the installed apps.
- 2B apps: `twob_core` (roles, approvals, audit), `twob_uz` (accounting, C2), `twob_ui` (interface). `twob_factory` does not exist.
- `ui-run1`: FIFO; negative stock not allowed; perpetual inventory on; immutable ledger on; item-based reposting on; no closed period; no BOM. **[data]**

## 4. How ERPNext works today

| Finding | Source |
|---|---|
| Additional cost goes only to rows marked as finished item, for Repack and Manufacture | `StockEntry.get_additional_cost_allocation` **[code]** |
| A Repack with several finished items is refused unless every rate is set by hand | `StockEntry.validate_repack_entry` **[code]**, **[calc]** |
| Without that check a Repack gives every output the same rate per kilogram | `get_basic_rate_for_repacked_items` **[calc]** |
| A secondary row with valuation "Manual" keeps its value and takes it out of the finished item | `is_costed_out_of_finished_item`, `get_costed_out_items_cost` **[code]**, **[calc]** |
| Rows with zero quantity are refused | `validate_qty_is_not_zero` **[code]** |
| Order on submit: stock rows out, stock rows in, GL rows, then the repost queue | `StockEntry.on_submit`, `update_stock_ledger` **[code]** |
| Order on cancel: stock reversal, GL reversal, then always the repost queue | `StockEntry.on_cancel`, `repost_future_sle_and_gle` **[code]** |
| A repost recalculates the Stock Entry through its class | `stock_ledger.py`, `recalculate_amounts_in_stock_entry` **[code]** |

## 5. Extension mechanism

`extend_doctype_class` adds a class in front of the standard one. The class that reposting loads (`get_lazy_controller`) is built from the same extended class, so an extension also acts there. **[code]** `frappe/model/document.py`: `import_controller`, `_get_extended_class`, `get_lazy_controller`.

No other extension or override of Stock Entry is installed on `ui-run1`. **[data]** 2B already uses the mechanism for User, Customize Form and Email Queue ([hooks.py](../../../apps/twob_core/twob_core/hooks.py)).

**It is enough for the cost split.** The rest of C1 needs other official mechanisms: new DocTypes, `doc_events`, and the existing approval engine.

## 6. Recommended technical route

One Stock Entry of type **Repack**:
- raw cotton is the source row;
- **fiber is the only finished item**;
- seed, linter and waste are secondary rows with the value calculated by C1;
- processing cost is entered as additional cost.

Fiber then receives the rest of the cost, including the rounding difference. BOM and Work Order are not needed.

Repack is preferred to Manufacture: on reposting ERPNext refreshes the rate of every received row of a Repack, but of a Manufacture entry only the finished rows (`get_dynamic_incoming_outgoing_rate`). **[code]**

The extension is needed for one case only: when the cost of the raw cotton changes later. Without it the whole difference goes to fiber ([allocation design](C1_ACCOUNTING_ALLOCATION_DESIGN.md), section 4).

## 7. Existing 2B controls that C1 uses

| Control | Where |
|---|---|
| Company, warehouse and operation type are checked on the server | `validate_stock_scope` in [guards.py](../../../apps/twob_core/twob_core/guards.py) |
| The creator or requester cannot approve; one person cannot approve two levels | `assert_can_act` in [engine.py](../../../apps/twob_core/twob_core/approvals/engine.py) |
| An approval is void when the document changes | `fingerprint` in the same file |
| Cancelling needs an approved request | `CANCEL_GOVERNED` in the same file |
| The audit trail is hash-chained and protected by database triggers | [audit.py](../../../apps/twob_core/twob_core/audit.py) |

**Gap found:** the approval fingerprint leaves out every field that starts with `twob_`. A link from the Stock Entry to the ginning run would therefore not be covered by the approval. C1 must protect that link itself.

## 8. Documents

| Document | Content |
|---|---|
| [Accounting allocation design](C1_ACCOUNTING_ALLOCATION_DESIGN.md) | Method, algorithm, prices |
| [Data model and workflow](C1_DATA_MODEL_AND_WORKFLOW.md) | Documents, fields, steps |
| [Role and permission matrix](C1_ROLE_PERMISSION_MATRIX.md) | Model B in detail |
| [Revaluation and cancellation risk](C1_REVALUATION_CANCELLATION_RISK.md) | Rewriting of GL rows: options, evidence, design of the main candidate |
| [Test strategy](C1_TEST_STRATEGY.md) | Tests and acceptance criteria |
| [Decisions required](C1_PO_DECISIONS_REQUIRED.md) | What is missing before phase B |
