# Accounting framework registry (A1, decision D3)

Date: 2026-12-14. Status: implemented and tested on the local dev stack. Not production-ready as a whole (see the [validation plan](validation-plan.md)).

Code: `apps/twob_uz/twob_uz/frameworks/`. Tests: `apps/twob_uz/twob_uz/tests/test_frameworks.py`, `tests/policy/test_framework_registry.py`.

## 1. Scope

From the approved Sprint 1.3 plan (PO, 2026-12-12), item A1:

| Requirement | Implementation |
|---|---|
| Framework (NAS/BHMS, NFRS, IFRS) | `TwoB Accounting Framework` |
| Rule-set version per standard with valid-from/to | `TwoB Rule Set Version`, with its legal source |
| Company assignment, primary or parallel, IFRS mapped to a Finance Book | `TwoB Framework Assignment` |
| Overlapping periods are refused | `registry.py`, checked on save and again on activation, with row locks |
| A resolver answers which framework and rule version applies on a date | `resolver.py` |
| Changes go through the existing dual control | `twob_core.dual_control`, opened to other 2B apps through the `twob_dual_control` hook |

**Not in scope:** reports that change per framework (C2, Phase 2). Two modules use the registry: VAT (A3) takes the rate from it ([vat.md](vat.md)), and the statutory chart (A2) takes its legal source, dates and format ([chart-of-accounts.md](chart-of-accounts.md)). No company is assigned to a framework.

## 2. How it works

- **Only activated configuration is in force.** A saved change is a draft until a second authorized person activates it. Administrator cannot activate.
- **An activated record is history.** Afterwards only its end date, the enabled flag and (frameworks, versions) the title can change, again through dual control. Anything else needs a new record. Records are never deleted.
- **Periods include both end dates.** An empty end date means no end.
- **Phased transition.** A framework may *continue from* another one. NFRS continues from NAS, so a subject without its own NFRS is still resolved to the NAS version in force. When the next NFRS is registered, one new version takes over that subject only.
- **Subjects, not standards, are resolved**, because the split differs: NSBU 1 covers both financial statements and accounting policy, while NFRS uses NSFO 1 and NSFO 2 for them.

## 3. Rules enforced

| Record | Rule |
|---|---|
| Assignment | At most one primary framework per company and date; the same framework is not assigned twice in one period |
| Assignment | A parallel framework, and any framework that requires it (IFRS), needs a Finance Book; a primary framework otherwise has none |
| Assignment | One Finance Book never holds two frameworks of a company, at any time |
| Assignment, Company | The company's default Finance Book cannot be a parallel one, because ERPNext includes the default book in statutory reports |
| Rule version | Within a framework, no overlap for the same subject or the same standard |
| Rule version | Activated only when marked as verified against the official text, at an `https://` address; parameters are a JSON object |
| Framework | No circular continuation; cannot be disabled while in use |

## 4. Using the resolver

```python
from twob_uz.frameworks.resolver import rule_for, primary_framework

rule_for("My Company", "financial-statements", posting_date)                # primary framework
rule_for("My Company", "financial-statements", posting_date, framework="IFRS")  # an assigned parallel framework
```

Other code must use the resolver and never read the documents directly. It **never guesses**: no date, no primary framework, no version in force or two conflicting records is an error. `get_accounting_context(company, on_date)` gives the same information over HTTP to users who can read the assignment and the company.

## 5. Initial content

| Record | State after install |
|---|---|
| Frameworks NAS, NFRS, IFRS; Finance Book "IFRS" | Active, logged as `Bootstrap` |
| NSBU 1 (reg. 3544), 01.01.2025 – 31.12.2026 | **Draft** |
| NSFO 1 (reg. 3923) and NSFO 2 (reg. 3810), from 01.01.2027 | **Draft** |
| VAT rates (Tax Code, Art. 258), from 01.01.2023 (A3) | **Draft** |
| Chart of accounts NSBU 21 (reg. 3593), from 24.09.2025 (A2) | **Draft** |
| Company assignments | None (D4 is open) |

Dates and numbers were read on lex.uz on 2026-12-14. The versions stay drafts on purpose and are marked "Not verified", so they cannot be activated. The Chief Accountant verifies the official texts and effective dates and records the result; a different CFO or administrator then activates them (PO, 2026-12-14).

## 6. Rights

Approved by the PO on 2026-12-14 (D24), policy file v1.3.

| Who | Prepare and edit drafts | Activate |
|---|---|---|
| 2B System Administrator, 2B Company Administrator | yes | yes, but not a record they edited |
| 2B Chief Financial Officer | no | yes, but not a record they edited |
| 2B Chief Accountant | yes, own companies only | **never** |
| Accountant, Director, Auditor | read only | no |
| Administrator | technical only | no |

Saving a draft puts it in "Pending activation"; that is how it is submitted for approval, and there is no separate send step. A person who holds both the Chief Accountant and the CFO role still cannot activate a record they edited. Nobody can delete a draft once the audit trail refers to it.

Tested through REST, `frappe.client` calls, the Desk save request and bulk update in `tests/policy/test_framework_registry.py`.

## 7. Known limits

1. **An end date can be changed for a past period** through dual control. The change is in the audit trail, but the registry does not check whether entries were already posted in that period.
2. **Direct SQL can change a record.** The DB audit (A5) records it, and two conflicting records make the resolver refuse, but a single consistent change is not detected by the registry itself.
3. **The resolver reads the database on every call.** C2 should resolve once per report and period, not once per ledger row.
4. **The legal scope** of NSFO 1 and 2 (not for public-interest entities) is a note, not a check, because the company's status is not known (D4).
