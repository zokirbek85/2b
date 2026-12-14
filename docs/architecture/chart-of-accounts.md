# Statutory chart of accounts, NSBU 21 (A2)

Date: 2026-12-14. Status: implemented and tested on the local dev stack. Not production-ready as a whole (see the [validation plan](validation-plan.md)). **The chart is a draft and no company uses it.** Before use, the Chief Accountant verifies the official text, a different CFO or administrator activates it, and the company needs an accounting framework (D4).

Code: `apps/twob_uz/twob_uz/charts/`. Tests: `apps/twob_uz/twob_uz/tests/test_charts.py` (in-bench), `tests/policy/test_chart.py` (real users over HTTP and in the browser).

## 1. Scope

| Requirement (Sprint 1.3 plan and PO authorization of 2026-12-14) | Implementation |
|---|---|
| Account list from the official text, names in uz, ru, en, ERPNext account types | `charts/data/nsbu_21_2025-09-24.csv`, loaded as a draft `TwoB Chart Template` |
| Effective dates and versions | Each chart belongs to a rule version of the A1 registry, subject `chart-of-accounts` |
| Install function per company | `TwoB Company Chart`: activation installs the accounts |
| Maker-checker | Dual control, as for the registry and VAT |
| No automatic assignment before D4 | Installation needs an active primary framework for the company; none is assigned |
| Can an app supply a chart template to ERPNext? | No. ERPNext reads charts only from its own folder, so 2B installs the accounts itself. No ERPNext code was changed |

## 2. Legal basis

Read on lex.uz on 2026-12-14.

| Act | Effect |
|---|---|
| Order No. 191 of 14.11.2024, reg. **3593** of 27.12.2024 ([uz](https://lex.uz/uz/docs/7282737), [ru order page](https://lex.uz/ru/docs/7282759)) | The NSBU 21 in force from 01.01.2025. It replaced the 2002 standard (reg. 1181) |
| Reg. 3593-1, order No. 282 of 26.08.2025 ([uz](https://lex.uz/uz/docs/7741462)), in force 24.09.2025 | Adds account 0870. The only change to the chart |
| Reg. 3593-2, order No. 336 of 04.03.2026 | Changes the instruction only, not the chart |

- Para. 2: the standard does not apply to budget organizations and non-bank credit organizations.
- Para. 4: organizations build their working chart on the basis of this one. 2B therefore allows working accounts under the official codes.
- **The chart for NFRS is not the same chart.** The ministry published a recommended NFRS chart, which is not a registered act (secondary source: buxgalter.uz, 04.11.2026). It gives the same numbers other meanings; for example, 1110 is animals in NSBU 21 and goodwill there. 2B therefore never moves a company between charts by matching numbers.

The seeded version starts on 24.09.2025, the date of the current edition. Anyone who needs the chart for an earlier date must register the earlier edition (without 0870) as its own version.

`scripts/check_nsbu21_source.py` compares the data with lex.uz. Result on 2026-12-14: 338 official accounts, 338 in 2B, no difference in code, name or nature (`evidence/sprint-1.3/a2-source-check.log`). This helps the Chief Accountant; it does not replace their check.

## 3. Structure

| | Count |
|---|---|
| Summary accounts (xx00) | 74 |
| Accounts below them | 248 |
| **Installed in the ledger** | **322** |
| Off-balance accounts 001–016 | 16, kept in the template, not installed |
| Summary numbers reserved by the standard, without a name | 25, not entered |

ERPNext needs one top-level account per type, so 2B adds five without numbers: assets, liabilities, equity, income, expenses.

The official name is Uzbek in Cyrillic and is stored unchanged. The Latin name is a transliteration. The Russian name is adapted from the official Russian text of the repealed 2002 standard, because Annex 1 of the new order exists only in Uzbek. The English name is a 2B translation. **Only the Cyrillic name is official.**

### Checks on a chart

- code of exactly 4 digits (3 for off-balance), no duplicates; the length and the currency UZS come from the rule version, not from code;
- every account has an existing summary account of the same type; two levels only;
- the type fits the nature in the standard (active, passive, transit and so on), and the ERPNext account type fits the type;
- a foreign currency account is a group with one working account per currency;
- all names are present; each company default is named once and is not a group.

## 4. How a company gets the chart

1. The rule version "NSBU 21" is marked as verified and activated by two persons.
2. The chart template is activated by two persons. A rule version has at most one active chart. After activation the accounts are locked.
3. The company gets a primary framework (D4).
4. A `TwoB Company Chart` draft is prepared: company, chart, start date, language of the account names. **Check** shows what activation would do and changes nothing.
5. A different authorized person activates it. One of the two must be a Chief Accountant or CFO. Everything is installed in one transaction: if anything fails, nothing remains.

Installation is refused if the company has ledger entries, another currency, accounts that already use the codes, or existing accounts that are in use somewhere. **Posted entries are never re-coded.** A company with history moves by opening balances.

ERPNext's own accounts are disabled, not deleted. Company defaults are taken from the chart; defaults that the chart does not name are cleared, so that nobody posts to an old account by accident.

### New version of the chart

New accounts are added and dropped accounts are disabled. Entries and existing accounts do not change. The update is refused if:

- a code changes its place, type or nature;
- a name changes and nobody confirmed in the chart that only the wording changed;
- a dropped account still has a balance, working accounts or a setting that uses it.

## 5. Accounts after installation

| Action | Result |
|---|---|
| Change the number, name, type, parent or currency of an official account | Refused |
| Delete, merge or rename an official account | Refused, also through ERPNext functions that skip validation |
| Replace the chart with ERPNext's importer | Refused |
| Create a company by copying accounts from one with the statutory chart | Refused; each company has its own record |
| Disable an unused official account | Allowed under the account rules of D12 |
| Add a working account | Allowed if the number continues an official code (44101 under 4410) and it stands under it |

Companies without a statutory chart keep the ERPNext and D12 rules.

## 6. Rights

Policy v1.5, the model approved in D24 and D25: the Chief Accountant and administrators prepare drafts for their own companies; a different administrator or CFO activates; the Chief Accountant and the technical Administrator never activate. Every change is in the audit trail. A user sees only the records of their own companies. The template is common to all companies and holds no company data.

## 7. Open accounting questions (D26)

The standard does not answer these. 2B's proposal is in the draft; the Chief Accountant should confirm it **before activation**, because the chart is locked afterwards.

| # | Question | In the draft | Recommendation |
|---|---|---|---|
| 1 | ERPNext needs accounts that the standard does not have: goods received but not invoiced, stock adjustment, depreciation expense | Not created, the defaults are empty | The Chief Accountant adds working accounts, for example 60109 under 6010, and selects them in the company. Until then, stock receipts with ledger entries fail with an error |
| 2 | 9720 lies in the income group 9700 although it is a loss | Follows the standard: under income, reduces it | Confirm |
| 3 | 9900 "final financial result" has no ERPNext type | Equity, because the year-end closing voucher accepts only a liability or equity account | Confirm |
| 4 | Company defaults | 4010 customers, 6010 suppliers, 5010 cash, 5110 bank, 6310 and 4310 advances, 6710 payroll, 4230 employee advances, 6970 and 9420 expense claims, 9430 rounding | Confirm or correct |
| 5 | Income, cost of sales, inventory and exchange difference defaults | Empty: they depend on the activity (production, trade, services) | Choose per company |
| 6 | Off-balance accounts 001–016 | Not installed: ERPNext has no off-balance ledger | A separate off-balance register in Phase 2 |
| 7 | VAT accounts | 4410 and 6410 are groups by type of tax (para. 274) | Add 44101 and 64101 for VAT, see [vat.md](vat.md) |

Inventory accounts such as 1010 and 2810 have no "Stock" type, because with it ERPNext refuses manual entries. Set the type on the working accounts that are linked to warehouses.

## 8. Limits

1. **Only for companies without ledger entries.** The pilots need opening balances.
2. **An account disabled by a new version cannot take a reversal.** To reverse an old entry on it, the account must be enabled for that time, with approval.
3. **Entries dated before the start date** are not refused by the chart.
4. **The start date does not delay the installation:** accounts appear at activation.
5. **Frappe HR expense claim types created later** need their account to be selected by hand.
6. **"Create VAT accounts"** on the VAT setup cannot be used with this chart, because it creates accounts without numbers.
7. **A change of the act on lex.uz is not noticed automatically.** Run the check script; it reports a difference.
