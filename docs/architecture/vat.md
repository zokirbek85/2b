# VAT 12% (A3)

Date: 2026-12-14. Status: implemented and tested on the local dev stack. Not production-ready as a whole (see the [validation plan](validation-plan.md)). **The VAT rate is still a draft**: a named person must check the official text, and a second person must activate it.

Code: `apps/twob_uz/twob_uz/vat/`. Tests: `apps/twob_uz/twob_uz/tests/test_vat.py` (in-bench), `tests/policy/test_vat.py` (real users over HTTP and in the browser).

## 1. Scope

Approved Sprint 1.3 plan, item A3: sales and purchase tax templates, item tax templates (12%, 0%, exempt) and VAT accounts; rate and accounts verified against the Tax Code on lex.uz; the rule effective-dated through A1.

| Requirement | Implementation |
|---|---|
| Effective-dated rate | Rule version in the A1 registry: framework NAS, subject `vat-rates`, parameter `{"standard_rate": 12}`, valid from 01.01.2023 |
| VAT accounts | `TwoB VAT Setup`, one per company: output account (liability) and input account (asset) |
| Templates | Created when the setup is activated: 12% on top of the price, 12% included in the price, 0% (sales and purchase); 12%, 0%, exempt (item) |
| Lawful rate on documents | Sales and purchase invoices are checked on save and on submit |

## 2. Legal basis

Tax Code of 30.12.2019, read on [lex.uz](https://lex.uz/ru/docs/4674893) on 2026-12-14, edition of 12.12.2026.

| Rule | Article | In 2B |
|---|---|---|
| 12% from 01.01.2023 (Law ZRU-812 of 30.12.2022) | 258 | Rule version |
| 0% for exports and other listed cases | 258, 260 ff. | 0% templates |
| Exempt turnover | 243 ff. | "ozod" item template: no VAT line for the item |
| Base is the price without VAT, after discounts | 248 | ERPNext calculation, tested |
| Date of turnover | 242 | Sale: invoice date. Purchase: the supplier's invoice date, otherwise the posting date |
| Returns, price changes and discounts are corrected by an additional invoice | 257 | Credit and debit notes carry the VAT rate of the original invoice, even after a rate change |

The Tax Code names no ledger accounts. They come from the NAS chart ([chart-of-accounts.md](chart-of-accounts.md), A2), where 4410 and 6410 are groups by type of tax. In a company with that chart the Chief Accountant adds two working accounts by hand, for example 44101 (input) and 64101 (output), and selects them in the setup. In other companies the setup uses "VAT payable" and "VAT recoverable", created without numbers.

## 3. How it works

1. The VAT rule version is activated by two persons, like every rule version.
2. The Chief Accountant or an administrator prepares the VAT setup of a company. "Create VAT accounts" on the form adds the two accounts if the chart has none; with the statutory chart it is refused, because every account there needs a number.
3. A different authorized administrator or CFO activates it. The templates are created in the same transaction: if anything fails, nothing is created and the setup stays a draft.
4. When a new rate is activated, its templates are added in every company with VAT. Old templates stay, because corrections of older invoices need them.

**No rate is written in code.** If no activated version covers the date, the invoice is refused; 2B does not guess.

**Why VAT is under framework NAS.** VAT is tax law and is the same under every accounting framework. One record in one place avoids two different rates. It does not need a company to be assigned to a framework, so it does not depend on D4.

## 4. What invoices may not do

In a company with an active VAT setup:

- use a rate other than the one in force on the VAT date, 0% or exempt;
- use the input account on a sale, the output account on a purchase, or ERPNext's outdated 20% account;
- enter a VAT amount by hand, or include input VAT in the item cost;
- have a taxable item or a VAT template but no VAT row (an API caller could otherwise post without VAT);
- correct an invoice with VAT different from the original.

**Posted invoices are never touched.** Tested: ending a rate leaves the document and its ledger rows identical. Cancellation needs approval (D14) and adds reversal rows; the corrected invoice is a new document.

## 5. ERPNext behaviour changed

| ERPNext | 2B |
|---|---|
| Creates "Uzbekistan Tax" templates with an outdated **20%** for every new company in Uzbekistan | Disabled as soon as they are created, and for existing companies by a patch. Not deleted. The account "VAT" stays; invoices refuse it once the VAT setup is active. The Chief Accountant may deactivate it |
| Adds every account of an item tax template to the invoice | The option `add_taxes_from_item_tax_template` is turned off for the whole site when a VAT setup is activated. With it on, input VAT would appear on a sale |

No ERPNext or Frappe code was changed.

## 6. Rights

Policy v1.4. `TwoB VAT Setup` has the rights approved for the framework registry (D24): administrators and the Chief Accountant prepare, a different administrator or CFO activates, and the Chief Accountant never activates. The PO approved this for VAT on 2026-12-14 (D25). After activation the accounts are locked; only "Enabled" can change.

## 7. Rounding: provisional (D25)

**The PO approved rounding on the whole invoice for local development and testing only. It is not approved for production or real e-invoices.** No VAT rounding rule was found in the Tax Code text. The site setting was not changed. Present behaviour, fixed in a test:

| Question | Now | Alternative |
|---|---|---|
| Where is VAT rounded? | On the whole invoice: three lines of 10.04 give 3.61 | On each line: 3.60 |
| How is an exact half rounded? | To the even digit (banker's) | Half up |

**What the official text says.** Regulation on invoice forms, Annex 2 to Cabinet resolution No. 489 of 14.08.2020, read on [lex.uz](https://lex.uz/docs/4948595) on 2026-12-14:

| Para. | Rule |
|---|---|
| 8 | The value of goods is shown in so'm, rounded to hundredths |
| 15 | VAT is shown **for each line** (column 10), and so is the value with VAT (column 11) |
| 15, last sentence (resolution No. 471 of 22.08.2022) | For correct e-invoices, numbers are rounded "within up to 10 digits" after the whole number |

**Still unknown:** how paras. 8 and 15 work together, how an exact half is rounded, and whether the operators check the total against the sum of the lines. The technical format used by the e-invoice operators was not found in public sources.

**Recommendation:** line rounding to hundredths, half up, because the official form shows VAT per line. Confirm it first with the technical documentation of the chosen operator or the Tax Committee, before the first real posting. The difference is a few tiyin per invoice, but switching after real postings would mix two methods.

## 8. Limits

1. **Not covered:** VAT on imports, VAT for non-residents (reverse charge), non-deductible and proportional input VAT (Art. 267 and 268), VAT on advances in Payment Entry, the VAT return and e-invoices.
2. **Import VAT** is a fixed customs amount, which invoices refuse. For now it is booked by a journal entry with approval.
3. **Orders, quotations, receipts and delivery notes** are not checked; they post no VAT. The invoice made from them is.
4. **POS is not supported** in a company with VAT setup: POS consolidation writes fixed VAT amounts.
5. **The reason for 0% or exemption** is not recorded or checked, nor is the one-year limit for corrections.
6. **2B does not know whether a company is a VAT payer.** Activating the setup is that statement. Nothing is set as a default template.
7. **When the rate changes**, item cards need the new item template with its start date; this is not automatic.
8. **An amount of 1 trillion so'm or more does not fit** ERPNext's amount fields; the save fails with a database error (gap G39).
9. **Journal entries** to VAT accounts are controlled by the journal approval rules only.
