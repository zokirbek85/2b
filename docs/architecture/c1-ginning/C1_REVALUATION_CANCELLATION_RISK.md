# C1 revaluation and cancellation risk: rewriting of GL rows

Date: 2026-12-21. **No option in this document is finally approved.** A technical proof of options 2 and 1 exists on `ui-run1.localhost` only (permission L8, section 13). The Product Owner accepted the combination of options 2 and 1 as the main candidate (section 8). The work is separate from C1 and comes before it. The gap is registered as **G56** in the [security gap register](../../security/security-gaps.md). Marks are explained in the [discovery report](C1_DISCOVERY_REPORT.md), section 2.

## 1. The problem

When the value of earlier stock changes, ERPNext recalculates later stock movements. If the GL amounts of a posted document then differ, ERPNext **deletes the GL rows of that document from the database and writes new ones with the old posting date**. The immutable ledger setting does not prevent it. **[code]**

This conflicts with the project rule "posted entries are never edited or deleted". It concerns every stock operation, not only C1.

**It has already happened on the development site.** Stock Reconciliation `MAT-RECO-2026-00001` on `dev.localhost` was approved for 60,000 and stands in the ledger today with 90,000, under the old posting date. Nothing in the audit trail mentions the change. Section 11 separates what is proven from what is inferred.

## 2. Call chain

All **[code]**.

1. A stock document is submitted or cancelled → `StockController.repost_future_sle_and_gle`.
2. A technical document **Repost Item Valuation** is created in the same transaction, if:
   - later stock movements exist for the same item and warehouse (`future_sle_exists`); or
   - the document takes the same item from the same warehouse more than once under FIFO (`repost_required_for_queue`); or
   - the document is **cancelled**: then always.
3. An hourly job runs it (`repost_entries` → `repost`), or a 15-minute job if parallel reposting is on.
4. `repost_sl_entries` recalculates the stock rows and **updates them in place** (`update_sle_valuation_fields`). Progress is committed in parts.
5. `repost_gl_entries` → `repost_gle_for_stock_vouchers`: for each affected document that is still posted, the expected GL rows are compared with the existing ones.
6. If they differ → `_delete_accounting_ledger_entries` → `_delete_gl_entries` and `_delete_pl_entries`: direct SQL deletion of GL and payment ledger rows by document number. Then new rows are written.

Consequences:
- The deletion is SQL, so no document event runs. The 2B guard `block_posted_delete` does not see it.
- Neither the comparison nor the deletion asks whether the immutable ledger is on.
- Documents that are already cancelled are skipped; their pairs of rows stay.
- The comparison is by account and cost center. A document with two rows on the same account and cost center but different amounts always counts as different, so it would be rewritten **even when nothing changed**. The proof did not reproduce this with two items on one account: ERPNext merged the rows and replaced nothing.
- **The posted document changes too.** The repost writes new rates and amounts into the document itself, without changing its time of change (`recalculate_difference_amount_from_ledger` for a Stock Reconciliation; `update_rate_on_stock_entry` and similar for others). The document then no longer matches what was approved.
- **In 2B today step 6 fails whenever GL amounts must change.** Rule D18 (in force since 2026-12-12, 10:31) refuses GL rows written by `Administrator`, and the scheduler runs reposts as `Administrator`. The deletion is rolled back, so the GL keeps the old amounts, but the stock rows stay changed and the repost ends as "Failed". Found by the proof, section 13. The case in section 11 happened one hour before D18.
- If step 6 fails for another reason (for example because the period was closed meanwhile), the stock rows of step 4 are already saved. Stock ledger and GL then disagree until the repost is repeated.

## 3. Every place that removes or changes ledger rows

| Path | Effect | Open to a 2B user today |
|---|---|---|
| Repost Item Valuation (section 2) | Deletes and rewrites GL and payment ledger rows; updates stock rows | **Yes, indirectly**: any backdated stock document or cancellation. No 2B role may create the repost itself **[data]** |
| Repost Accounting Ledger with "delete cancelled entries" | Deletes and rewrites GL rows | No **[data]** |
| Repost Accounting Ledger without that option; also started when certain accounts of a posted invoice, payment or journal are changed | Adds a reversal and new rows; no deletion. With the immutable ledger the reversal is dated today while the new rows keep the old date | The direct document no. The indirect path was not examined further |
| Landed Cost Voucher | Reverses and posts the receipt again, then starts section 2. The same difference in dates applies | No **[data]** |
| Repost Payment Ledger; payment reconciliation | Deletes and rewrites payment ledger rows, not GL rows | Direct document no **[data]**; reconciliation is covered by the A4 review |
| Deleting a document when "delete linked ledger entries" is on | Deletes GL and stock rows | No: the setting is off **[data]** and 2B refuses deletion |
| Hourly renaming of GL and stock rows | Changes the row name and time of change, not amounts | Runs by itself |

The search covered ERPNext and Frappe HR without their upgrade patches. `Transaction Deletion Record` deletes business data by design; 2B refuses it to Administrator.

## 4. Stock ledger and GL

- GL amounts of a stock document are calculated from `stock_value_difference` of its stock rows. The stock ledger decides; the GL follows.
- They are linked by document type and number and, for stock rows, by the row of the document. There is no link from a GL row to a stock row, and no version.
- A repost keeps no earlier value of either ledger. The stock row keeps its identity but loses its old value; the GL row loses both.
- Names of ledger rows are not a stable reference, because of the renaming job.

## 5. What the immutable ledger does and does not do

| Situation | Immutable ledger |
|---|---|
| Cancelling a document | First GL rows stay; reversal rows are added with **today's** date |
| Deleting a cancelled document | Refused |
| Repost of stock value | **No protection** |
| Stock ledger | **Not covered.** Rows are updated by a repost; on cancellation the reversal has the **original** date |

So after a cancellation in a later month, stock by date changes in the old month and the GL in the new one. Stock report and GL disagree for the dates between.

## 6. Which operations cause it

| Operation | When it is dangerous |
|---|---|
| Purchase Receipt, or invoice that updates stock, entered late | Changes the order of FIFO layers, so later issues get another cost |
| Delivery Note, or sales invoice that updates stock, entered late | Same |
| Stock Entry entered late: transfer, issue, Repack | Same, and passes on to products and other warehouses |
| Stock Reconciliation with an earlier date | Resets quantity and value from that date |
| **Cancelling any stock document** | Always queues a repost; later movements change if they used that layer |
| Receipt value adjusted from the purchase invoice, landed cost | Changes the value of an old receipt. The adjustment depends on a purchasing setting |
| Subcontracting Receipt, Asset Capitalization | Same mechanism; no 2B rights today |

An entry in the right order of time, with no later movement, does not start it. A late entry with the same resulting cost starts a repost but normally changes no amounts, except in the comparison case in section 2.

**Modules affected beyond C1:** purchases, sales (cost of goods sold), stock counts, transfers, later production. **C2:** its reports read the GL, so a report of a past open month can change after it was issued, without a trace. C2 itself is not changed by this document.

## 7. Requirements of accounting and audit

**What the sources say**
- Law "On Accounting" (ZRU-404), article 15: «Внесение в регистры бухгалтерского учета неподтвержденных исправлений не допускается.» Article 14 has a similar rule for primary documents. ([lex.uz](https://lex.uz/ru/docs/2931251))
- The articles read do not say **who** confirms a correction in a register.
- NSFO 2 (registration No. 3810, in force from 1 January 2027): according to [buxgalter.uz](https://buxgalter.uz/publish/doc/text214602_nsfo_2_novye_pravila_uchetnoy_politiki_i_uchetnyh_ocenok), errors of earlier periods are corrected retrospectively, and changes in estimates prospectively. This is a commentary; the standard itself was not read.

**Our reading, to be confirmed by the Chief Accountant**
- An automatic rewriting without a confirmed reason is hard to reconcile with article 15.
- **"Always correct in the current period" cannot be a general rule.** It may fit new information and changes in estimates. A material error of an earlier period may need retrospective correction from 2027.
- The accounting policy should say who confirms a correction, what is material, and which case goes to which period.

**What a correcting entry in the current period needs in ERPNext**
- Stock still on hand: a Stock Reconciliation with today's date sets the new value.
- Part already sold or used: the difference belongs to cost of goods sold or to the next product, through a Journal Entry. ERPNext refuses a manual entry on a stock account when stock and GL agree, so that part must not touch the stock account. **[code]**
- The entry names the original document, the reason, the calculation and the approver.
- The stock ledger keeps the old historical cost. Reports per run must show the correction separately.

## 8. Options

### Option 1: restrict and control standard reposting

Prevent the cause. Three official means, usable together:

| Means | Covers | Weakness **[code]** |
|---|---|---|
| Stock Settings: role allowed for backdated entries | Every stock movement earlier than the last one of the same item and warehouse | One setting for the whole site; compares minutes, not days; also refuses **cancelling** a document that is not the latest; has no effect if nobody holds the role; the role itself is unlimited |
| Frozen accounts, closed accounting period, frozen stock date | Everything dated in the closed period, also reposts that reach it | Nothing inside the open period; the closing procedure (D29) is not decided |
| 2B check when Repost Item Valuation is created (`doc_events`) | Every start of a repost; a refusal also stops the operation that caused it | Must tell harmless reposts from harmful ones. A complete ban would block **every** cancellation of a stock document |

Late documents are normal in practice, so a complete ban on backdating can stop daily work. A short allowed time is possible, but inside it the rewriting remains.

### Option 2: keep an unchangeable copy

Reposting stays. Every row is copied before it is removed or changed, and each repost gets a report: document, old and new amounts, cause, person.

| Way to copy | Assessment |
|---|---|
| Database trigger before deletion on the GL and payment ledger tables, and before update of values on the stock table | Also covers SQL deletion, whichever program does it. 2B already uses triggers for the audit trail. Not covered: a person who administers the database, and emptying a table. Speed and restore from backup must be tested **[assumption]** |
| Copy by the application when a repost starts | The affected documents are known only after the stock rows are recalculated, so it is easy to miss some |

The copy proves what stood in the books. The rows of the main register are still replaced, so the project rule is met only if the Product Owner accepts "replaced, with a complete unchangeable copy", or if reposting also needs approval.

### Option 3: manage reposting through official extensions

| Variant | Idea | Assessment |
|---|---|---|
| 3a, gate | An extension of Repost Item Valuation lets it run only after approval, with a preview of the effect | Possible in principle: the run first calls a method of that document. A refused run gets the status "Failed", so a 2B procedure for waiting and restarting is needed. Until it runs, the stock value is provisional **[assumption]** |
| 3b, correct instead of delete | Extensions of all stock documents give ERPNext the existing rows, so it finds no difference; 2B posts the difference as a separate correcting entry | Depends on internal details. The comparison in section 2 can still find a difference for documents with several rows on one account, and then deletes. High risk at every ERPNext update **[assumption]** |

### Comparison

| | Option 1: restrict | Option 2: copy | Option 3: manage |
|---|---|---|---|
| Technically possible | Yes, with standard settings and hooks | Yes, triggers are already in use | 3a probable, 3b doubtful |
| Integrity of the audit trail | Good for refused operations; nothing for those allowed | Good: old values can be proved. The register is still rewritten | 3a: confirmed, but still rewritten. 3b: best if it works |
| Risk under NAS (BHMS) | Medium: a material error of an earlier period cannot always go to the current period | Medium: the copy proves a correction but does not confirm it | 3a low to medium; 3b low |
| Effect on other modules | High: purchases, sales, counts and cancellations | Low: users see no change | Medium to high: stock value waits for approval |
| Difficulty | Low to medium | Medium | 3a medium to high, 3b very high |
| Regression risk | Medium: refusals in daily work | Low to medium: speed, restore, upgrades | 3a medium, 3b high |
| Left open | Reposts inside the allowed time and from cancellations | Unconfirmed rewriting | Delay; dependence on ERPNext internals |

These are judgements from reading the code. None was measured.

### Main candidate

**Options 2 and 1 together, with 3a added only if the Chief Accountant requires approval before each recalculation.** Accepted by the Product Owner on 2026-12-21 as the main candidate, **not finally approved**. The detailed design is in section 12.
1. Option 2 first, for the whole site: from then on no old value is lost.
2. Option 1 in a measured form: closed periods refuse; backdating beyond an agreed number of days needs a named role and a reason.
3. For C1: a repost that would change a posted ginning run does not run by itself. It is shown to the Chief Accountant, who chooses a correction in the current period or a confirmed recalculation.

Point 3 needs part of option 3a and must first be proved possible. 3b is not recommended. The final decision is the Product Owner's.

## 9. The questions of phase A

| Case | ERPNext **[code]** | Added control in C1 | Not solved |
|---|---|---|---|
| Market price changes after approval | No effect | Price and weights are stored | A wrong price is corrected only by cancelling and a new run |
| Raw cotton cost changes later | Products are recalculated, GL rewritten | The extension applies the stored weights; the chosen option applies | GL decision |
| Stock Reconciliation of a product | New value from its date | The result of the run stays visible separately | Run and stock value differ from then on |
| Cancelling the Stock Entry | Stock and GL reversal, then a repost | Approved request | Different dates of the two reversals |
| Product partly sold or used | Refused if stock would become negative; allowed if other stock of the item exists | Warning with the list of later documents | Cost of those sales may change |
| Period closed | Repost refused | Correction by the accounting policy | D29; a period closed while a repost waits |
| Restoring the result | Current values only | Every calculation version is kept | Without the C1 app a later repost would leave the difference to fiber only |

## 10. Risks that stay open

1. Late or cancelled stock documents damage the books in either case: before D18 the GL was rewritten without a trace, since D18 stock ledger and GL no longer agree and only the repost says "Failed".
2. What was rewritten before cannot be restored from the ledger. In the one case found, the old amount could be reconstructed from the approval (section 11), but not the rows themselves.
3. Stock ledger and GL can disagree after a failed repost or a cancellation in a later month.
4. A report issued for an open period can change later.
5. The extension depends on internal functions of ERPNext and must be tested at every update.
6. The requirements of NAS and NSFO 2 were not confirmed by an accountant or a lawyer.
7. A posted document can stop matching its own approval, and nothing reports it today.

## 11. Evidence: MAT-RECO-2026-00001

Collected on 2026-12-21, read-only. Times are Asia/Tashkent. The database and the audit trail were not changed.

### Timeline **[data]**

| Time | Event |
|---|---|
| 2026-12-11 09:33:04.74 to .93 | Requested, approved, finally approved and posted. Amount in request `APR-2026-00243`: **60,000**. Posting date 2026-12-10, 09:33:04 |
| 2026-12-11 09:33:04.914 | Stock row `MAT-SLE-2026-00006` created |
| 2026-12-12 09:21:09 | Other test documents entered for the same item and warehouse, dated 2026-12-10 09:21, so **before** this one. The last, `MAT-RECO-2026-00011`, leaves 3 units |
| 2026-12-12 09:25:53.379 and .382 | The GL rows that exist today created by `Administrator`: Stock In Hand −90,000, Stock Adjustment +90,000, posting date 2026-12-10 |
| 2026-12-12 09:25:53.385 | Repost `t8p78tgs2k` for this item and warehouse completed; it was started by `MAT-RECO-2026-00011` (same time and owner) |
| 2026-12-12 09:39:11 | Last change of the stock row; it now shows −90,000 |

### Proven

| Statement | Proof |
|---|---|
| **Two GL rows existed and are gone** | GL names run from 00001 to 05136 with only two missing: `ACC-GLE-2026-00149` and `00150`. They lie between the rows of 09:33:04.674 and 09:33:05.341; this document was posted between them. The cold backup of 2026-12-12 still holds both names in released pages of the GL table file, among the live entries of an old index page |
| **The approved content was 60,000, not 90,000** | The approval stores a SHA-256 of the document. The document as it stands does **not** match it. With current quantity 9 and difference −60,000 it matches exactly. Of the current quantities 0 to 30 only 9 fits |
| **The document was changed after posting, without a trace** | It now says 12 → 3, −90,000, but its time of change is still 2026-12-11 09:33:04. There is no version entry |
| **It is the only case among those checked** | 235 posted stock and invoice documents on dev were compared with their approval hash: 234 match, only this one differs |
| **ERPNext deletes GL rows on a repost** | Source code, section 2. On the same site the database log also holds two such `DELETE FROM tabGL Entry` statements for other documents (2026-12-12, 13:20 and 14:12); these had no GL rows now either, so they do not show lost amounts |

### Only a difference in times

These facts alone would not prove a deletion:
- the GL rows were created about 24 hours after the stock row;
- the stock row was changed later than it was created;
- a repost finished 2 milliseconds after the present rows were written.

### Inferred, not proven

| Statement | Basis | What is missing |
|---|---|---|
| Rows 00149 and 00150 belonged to this document | Position in the order of posting; every other posted document has its rows | The remaining index entries hold the name, not the document number |
| They held 60,000 debit and credit | GL amounts follow the stock value; the approved amount was 60,000; before the late documents the stock was 10 − 1 + 1 − 1 = 9, counted down to 3 at 10,000 | No copy of the amounts was found |
| Repost `t8p78tgs2k` did it | Time, item and warehouse | No log of the statement |

### Sources that do not help

| Source | Result |
|---|---|
| Database log (A5) | Data changes of the dev database are recorded only from 2026-12-12 13:17, about four hours **after** the event |
| Binary log | Off |
| Backups | The oldest found is of 2026-12-12 13:08, after the event |
| Redo and undo files in the cold backup | No row with the old value |
| 2B audit trail | The four entries of the document are intact and not among the 18 damaged ones, but none mentions the repost. The hash chain was introduced later the same day, so for these entries it proves integrity only from then on. The document hash does not depend on it |

**Conclusion.** Loss of two GL rows and a change of the approved amount are proven. The old amount is reconstructed with high confidence. **There is not enough evidence to restore the original rows**, and nothing should be restored: dev data stays as it is.

## 12. Design of the main candidate (options 2 and 1)

Design only. Everything here is **[assumption]** unless marked. Names are proposals. The code would live in `twob_core`; ERPNext and Frappe stay unchanged.

### 12.1 Data model

**Ledger change run**, one per repost:

| Group | Content |
|---|---|
| Cause | Source document, action (late entry, cancellation, value change), person, reason. Several causes if ERPNext merged reposts |
| Scope | Company, item, warehouse, from which date; name of the repost as text, because ERPNext may clear finished reposts after a time **[code]** |
| Result | Number of documents and rows changed, totals before and after, documents that no longer match their approval |
| State | Started, completed, completed without change, incomplete, failed |
| Control | Approval that allowed it, confirmation of the result, seal |

**Archived ledger row**, one per removed or changed row:

| Group | Content |
|---|---|
| Identity | Running number; source table; row name; document type, number and row, all as text and not as links |
| Search fields | Company, posting date, account or item and warehouse, debit, credit, quantity, value |
| Full copy | The complete old row; for a change also the new values |
| Origin | Operation, time, database user, run (empty if the change came from outside a known run) |
| Hash | SHA-256 of the stored text |

Covered tables: GL Entry, Payment Ledger Entry, Advance Payment Ledger Entry (removal and change of values) and Stock Ledger Entry (change of values). The hourly renaming changes only the name and is not archived.

**Changed source documents** are a third object. A full copy would need triggers on many document tables. Proposal for the first version: compare each affected document with its approval hash and show the approved amount beside the new one. The stock row archive already holds the old value of each document row. Section 11 used the same check on 235 documents.

### 12.2 How the copy is made

- `BEFORE DELETE` and `BEFORE UPDATE` triggers on the four tables write the archive row **in the same transaction**. If the change is rolled back, the copy goes too. If the copy fails, the change fails.
- An update is copied only if an amount, quantity, account, party, date, document or cancelled mark differs. This keeps the number of copies small.
- The run number is passed in a database session variable. Without it the row is still copied and reported as **unexplained**.
- The trigger lists columns by name, so it is generated from the real table after every migrate. The protection check reports a column that is missing.

### 12.3 Immutability and hash check

- The archive has triggers that refuse change and deletion, as the audit trail has since G55. **[code]** pattern in `audit.py`.
- A hash chain inside the trigger is not proposed: every write would wait for the last row. Instead, each row has its own hash, and at the end of a run 2B seals the ordered list of row hashes with the previous seal. The seal is written as a new entry of the existing audit trail, which is chained and shipped outside (A6). An hourly job seals rows left over.
- The daily check recalculates row hashes and seals, and checks triggers and columns. Gaps in the running number are normal after a rollback, so the seal counts rows.
- **Limit:** the database owner can remove triggers, and emptying a table does not start them. The application uses such an account today. A5 records the command and the check reports it afterwards; prevention needs separate database accounts, which is not started.

### 12.4 Before and after

- *Before* is the archive: the exact rows, not a summary.
- *After* is read when the run ends: rows and totals per document.
- Comparison is per document, not per account balance, because other postings go on during a run.
- The report shows document, approved amount, old amount, new amount, difference, account and period.
- Two checks: stock ledger and GL agree for every document in the run; the sum of differences equals the change in the ledger.
- Rows rewritten with equal amounts (section 2, comparison) are marked "no change in amounts".

### 12.5 Control of late operations

| Case | Rule proposed |
|---|---|
| In the right order | No change to today |
| Late, within the agreed number of days, open period | Allowed with a reason; the run is reported |
| Late beyond that | Named role, reason and approval **before** posting |
| Closed period | Refused; correction by the accounting policy |
| Cancellation of a stock document | Existing approved request; the approver also sees the list of later documents |
| Repost without a known source document | Refused |

- "Late" means: earlier than the last stock movement of the same item and warehouse, or older than the agreed number of days.
- The check is made by 2B on the server for form, API and import. The ERPNext setting for a role is not proposed: it is one for the whole site, compares minutes and also blocks cancellations.
- The check on Repost Item Valuation is the second line. A refusal there rolls back the operation that caused it.
- The effect in money cannot be shown before posting without a trial calculation. Only the list of later documents is certain.

### 12.6 Who may do what

| Action | Role proposed |
|---|---|
| Enter late within the limit | As today, with a reason |
| Ask for a later entry | Warehouse Manager or Accountant |
| Approve it | Chief Accountant; for a document that affects a period already reported also the CFO |
| Confirm the result of a run that changed amounts | Chief Accountant, or the CFO if the Chief Accountant asked for the operation |
| Restart a failed run | Requested by the Chief Accountant, carried out by the system after a second person agrees |
| Read runs and archive | Chief Accountant, CFO, Auditor, own companies only |
| Change or delete the archive | Nobody |

Nobody approves an own request. Administrator can neither approve nor confirm. A4 rights stay closed.

**Limit of 2 + 1:** inside the allowed days the ledger is rewritten first and confirmed afterwards. If the accounting policy requires confirmation before, 3a is needed as well.

### 12.7 Errors and unfinished runs

| Situation | ERPNext today **[code]** | Added |
|---|---|---|
| Error while GL rows are written | The current group of documents is rolled back; earlier groups and the new stock values stay. Status "Failed" | Run "incomplete", alert, list of documents where stock ledger and GL differ |
| Timeout or deadlock | Tried again every hour | Same run continues; no second approval |
| Process killed | Stays "In Progress" and continues. One group may be processed twice | A second copy may appear; the report uses the first old and the last new value |
| Connection lost | New connection | Session variable is empty: rows are linked by document and time and marked |
| Period closed while a run waits | Fails after the stock rows were changed | Closing is refused while runs are waiting or incomplete |
| Protection missing, for example after a restore | Runs without protection | Repost does not start until the triggers are back (fail closed) |
| Wrong recalculation | No way back | The archive is evidence and is **never written back**. Correction by a new entry or a new approved run |

### 12.8 Fit with accepted controls

| Control | What the design must keep |
|---|---|
| G40, G42, G53 | Archive, runs and reports limited to the company, in lists, forms, API, reports and links |
| G41, G44, G50 | No new right for standard roles; triggers and settings cannot be switched off through the application |
| G43 | Nobody sees more through the archive than through the ledger itself |
| G45, N1 | Two different persons; checks compare persons, not only roles |
| G46, G54 | No names to other companies; no live messages from a run |
| G47, G49, G51 | Active from installation on new sites and companies; no rule means refusal |
| G48 | Order by running number, not by clock |
| G52 | Hash of the stored text, after cleaning |
| G55 | Document numbers as text; a renaming does not change the archive |
| N2 | No API key is needed |
| A5, A6 | More log volume, to be measured. Whether A5 logs what a trigger writes is unknown |
| D18 | Reposts keep running as a listed technical document |

### 12.9 Conditions before use

1. Proof on `ui-run1.localhost`: the case of section 11 repeated with the archive on; every old row found again.
2. Rollback, killed process, timeout, merged reposts and document with several rows on one account.
3. Speed with a realistic number of stock rows, with and without triggers.
4. Backup and restore, including the owner of the triggers; migrate and an ERPNext update that adds a column.
5. Attack tests: change, delete, empty, drop trigger, foreign company, Administrator, API, import.
6. Full regression without weakened tests; mutation check.
7. The 44,986 existing audit entries and the 18 damaged ones stay unchanged. The archive starts on the day of installation; earlier losses stay lost.

### 12.10 Risks

| Risk | Level | Answer |
|---|---|---|
| The register is still rewritten; the project rule needs an explicit decision | High | Decision L1 in the [list](C1_PO_DECISIONS_REQUIRED.md), section 3 |
| An accountant or auditor does not accept a later confirmation | High | Chief Accountant's answers A8 to A10; 3a as addition |
| The database owner can remove the protection | High | Detected, not prevented, until database accounts are separated |
| A trigger that fails stops all reposts and some postings | Medium | Fail closed on purpose; alert and tested recovery |
| Slower postings and large archive | Medium | Copy only real changes; measure |
| Late documents are refused in daily work | Medium | Number of days set with the users; start with warnings only if the Product Owner allows it |
| ERPNext update changes tables or functions | Medium | Protection check after migrate, tests at every update |

## 13. Technical proof on ui-run1.localhost (2026-12-21)

Permission: L8. Code: separate app `twob_ledger` (in `apps/twob_core/twob_ledger`), installed on `ui-run1.localhost` only. Results and limits: [evidence/g56-proof/README.md](../../../evidence/g56-proof/README.md).

- The copy, the seal, the report, the control of late entries and the recovery work as designed in section 12.
- The proof needs an exception to D18 for ledger rows written by a recorded repost. It exists only inside the proof app. Whether D18 gets it is decision L9.
- Not proven: many thousand movements, an ERPNext update, a screen for users, real daily work with the restriction.
