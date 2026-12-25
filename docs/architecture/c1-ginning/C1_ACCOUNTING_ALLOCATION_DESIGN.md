# C1 accounting allocation design

Date: 2026-12-21. Status: design. The method waits for confirmation by the Chief Accountant. Marks **[code]**, **[data]**, **[calc]**, **[assumption]** are explained in the [discovery report](C1_DISCOVERY_REPORT.md), section 2.

> **Relative market value is approved by the Product Owner as the basis of the design. It is not an approved accounting policy.** Until the Chief Accountant confirms it, C1 results are marked as pending accounting validation and are not presented as NAS (BHMS) figures.

## 1. What is split

**Joint cost = cost of the raw cotton consumed + processing cost of the run.** Both parts are split by the same shares. ERPNext takes the cost of the raw cotton from the stock ledger; nobody types it.

Costs after the split-off point (for example baling of fiber only) are not joint cost and must not be entered here.

## 2. Algorithm

For each product *i* with quantity *q* and price at the split-off point *p*:

1. Weight: `w = q × p`. Total weight: `W = sum of w`.
2. For every product except the main one: `cost = joint cost × w / W`, rounded half up to 0.01 UZS.
3. Main product (first proposal: fiber): `cost = joint cost − sum of the other costs`.

Rules:
- Shares are never rounded, stored as rounded percentages or used rounded. They are shown on the screen only for information.
- The calculation uses decimal numbers, not floating point.
- The sum of the products always equals the joint cost exactly. The rounding difference is at most 0.005 UZS per other product and stays in the main product.
- If `W` is zero, the calculation is refused.
- The result depends only on the stored inputs, so repeating it gives the same amounts.

Why rounded percentages are not used: with 2 decimals the error in the reference case is up to 6,947 UZS, with 4 decimals 34 UZS. **[calc]**

## 3. Reference case

Raw cotton 10,000 kg = 80,000,000; processing 4,000,000; joint cost 84,000,000 UZS (PoC oracle, [dataset.py](../../../poc/common/dataset.py)).

| Product | Quantity, kg | Price | Weight | Cost, UZS |
|---|---|---|---|---|
| Fiber | 3,400 | 18,000 | 61,200,000 | 64,421,052.64 |
| Seed | 5,800 | 3,000 | 17,400,000 | 18,315,789.47 |
| Linter | 300 | 4,000 | 1,200,000 | 1,263,157.89 |
| Waste | 500 | 0 | 0 | 0.00 |
| **Total** | 10,000 | | 79,800,000 | **84,000,000.00** |

Quantities and prices are test data, not real market prices.

ERPNext's own calculation gives exactly these amounts when seed, linter and waste are secondary rows with the values above and fiber is the finished item. **[calc]**

## 4. When the cost of the raw cotton changes later

The same run, raw cotton 90,000,000 instead of 80,000,000 (joint cost 94,000,000): **[calc]**

| Product | Standard ERPNext, without the extension | Correct split |
|---|---|---|
| Fiber | 74,421,052.64 | 72,090,225.57 |
| Seed | 18,315,789.47 | 20,496,240.60 |
| Linter | 1,263,157.89 | 1,413,533.83 |

The C1 extension recalculates the values of the secondary rows from the **stored** weights before ERPNext's own calculation. Whether the ledger may then be rewritten depends on the GL solution, which is decided separately and before C1 (gap G56), see the [risk document](C1_REVALUATION_CANCELLATION_RISK.md).

## 5. Prices at the split-off point

| Subject | Proposal |
|---|---|
| Source | A separate price document with source type (exchange quotation, contract, own sale, other), reference and attached file. ERPNext's Item Price has a validity period but no approval **[code]** and no company field **[data]** |
| Date | The price valid on the posting date of the run |
| Validity | From and to dates; two approved prices of one product and company may not overlap |
| Entry and approval | One person enters, another approves. Which role enters is **not decided** |
| Unit | Per kilogram of the stock unit, without VAT. The VAT treatment is to be confirmed by the Chief Accountant |
| Later price change | Does not affect runs already approved: price and weights are stored in the run |

**No approved price:** the calculation stops. Possible alternatives, only if the Chief Accountant allows them:
1. net realisable value: final selling price minus further processing cost;
2. the last approved price, with a visible note;
3. splitting by weight for this product.

A silent default is not allowed.

## 6. Special cases

| Case | Treatment |
|---|---|
| Waste with quantity and price 0 | Received in stock with value 0; takes no share |
| Product with quantity 0 | Not written to the Stock Entry, because ERPNext refuses it; the run shows it as 0 |
| Only one product has value | It takes the whole joint cost |
| Main product has quantity 0 | Refused; the main product must be chosen again and the choice approved |
| Processing cost 0 | Allowed; only raw cotton is split |
| Later sale of waste | Ordinary sale. The accounting treatment is to be confirmed |

ERPNext may later look for another rate when stock with value 0 is issued (`get_fallback_rate`). The zero-rate mark must be set and tested. **[assumption]**

## 7. Composition of processing cost

Candidates: electricity, wages of the ginning shift, depreciation of the equipment, auxiliary materials, services of others. The final list and the accounts belong to the accounting policy.

**Open point:** electricity and wages are often known only at month end, while fiber may be sold earlier. Options:
- a planned rate during the month and the difference booked at month end;
- posting the runs only after the costs are known;
- a landed cost voucher later. 2B roles have no right to it, and it writes extra ledger rows ([risk document](C1_REVALUATION_CANCELLATION_RISK.md), section 3).

## 8. Accounts

ERPNext posts: debit stock of each product; credit stock of the raw cotton; credit the account chosen for the additional cost. It does not pass the cost through a production account. **[code]** `StockController.get_gl_entries`, `StockEntry.get_gl_entries`.

If NAS requires the entries to pass through a production account (for example 2010) before finished goods (2810), an additional design is needed. If raw cotton and products share one stock account, the trial balance shows only the processing cost as movement; ERPNext has a company setting for stock accounts per item. The Chief Accountant decides the account scheme.

## 9. History

A run stores: prices and their source, weights, joint cost, result per product, rounding difference, version of the algorithm, who and when. A later recalculation adds a new version. Earlier versions are not changed.

## 10. For confirmation by the Chief Accountant

1. Relative market value as the method, and that raw cotton and processing are split by the same shares.
2. Sources of prices, VAT treatment, and what to do without a price.
3. List of processing costs and their accounts.
4. Treatment of costs known only at month end.
5. Rounding difference to fiber.
6. Value of waste and treatment of losses above the norm.
7. Account scheme and the period of a correction.
