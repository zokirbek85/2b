# A6 production vault: cost estimate for the D8 request

Date: 2026-12-14. Status: **estimate only.** Nothing was ordered, no account was opened and no data left the development machine.
The purchase request (D8) follows once the pilot hosting is chosen. No production data goes to an external environment before that approval.

## 1. Result

| Scenario | Vault server | Signer server | Write-once copy (S3) | **Total per month** | Per year |
|---|---|---|---|---|---|
| **A. Start:** 1 medium site, first year | 300,000 | 120,000 | ≈ 5,000 | **≈ 425,000 UZS** | ≈ 5.1 million UZS |
| **B. Full:** 3 medium sites, 5 years stored | 435,000 | 120,000 | ≈ 40,000 | **≈ 595,000 UZS** | ≈ 7.1 million UZS |

- The server provider states that it is not a VAT payer, so no VAT is added to its prices. For the object storage, check the VAT treatment in the offer.
- **Both scenarios assume that compressed storage has been built (§3).** With the current code, scenario B would need about 1.8 TB, and the vault server alone would cost about 2.9 million UZS per month.
- The signer server can be avoided if the key is kept on a machine of the security officer. That machine must then be online for the hourly signature.

## 2. How it is calculated

List prices read on 2026-12-14. They must be confirmed by a written offer.

| Item | Price | Source |
|---|---|---|
| vCPU / 1 GB RAM / 1 GB SSD / IP address | 1,000 / 1,000 / 50 / 1,000 UZS per day | [MyCloud, Tashkent](https://mycloud.uz/en/vps-servers) |
| Object storage, 1 GB | 324–421 UZS per month (421 used) | [Servercore](https://servercore.com/services/object-storage/) |
| Outbound traffic from object storage, 1 GB | 297–311 UZS | same |
| Comparison: 2 cores, 4 GB RAM, 50 GB SSD | 200,000 UZS per month | [Airnet, Tashkent](https://airnet.uz/custom-vds) |

- **Vault A:** 2 vCPU, 4 GB RAM, 60 GB SSD, 1 IP = 10,000 UZS per day.
- **Vault B:** the same with 150 GB SSD (80 GB of data plus headroom) = 14,500 UZS per day.
- **Signer:** 1 vCPU, 1 GB RAM, 20 GB SSD, 1 IP = 4,000 UZS per day.
- **Month** = 30 days; year = 12 such months.
- **Traffic:** a medium site produces about 41 GB of raw audit log per year, about 110 MB per day. The server plans include internet and TAS-IX, so no separate traffic cost is expected.
- **Volumes** come from the A5 measurements (design document §6), not from a real pilot.

## 3. Finding: the local vault uses much more space than the design assumed

Measured on the dev vault on 2026-12-14:

| | Size |
|---|---|
| Raw audit log received | 52.6 MB |
| Vault database | 153.6 MB (**about 2.9 × the raw log**) |
| Design assumption | about 1/8 of the raw log |
| Measured gzip ratio per 32 KB segment | 7.6 × and 10.7 × on the two dev files |

The design assumption about compression is sound, but the local code does not compress. It stores one row per line, with hashes and indexes. Compressing only the text would not be enough, because the per-line rows and indexes are more than half of the database. **Before production,** sealed segments must be stored as compressed blocks, and the tamper, restore and purge tests must be repeated on that format.

## 4. Conditions for the choice of provider

1. **The vault, the signer and the pilot DB must not share one administrator account.** The write-once copy should be at a different provider from the vault.
2. **Object Lock in Compliance mode.** Servercore [documents Object Lock](https://docs.servercore.com/s3/buckets/object-lock/) (write once, read many) with a Compliance mode. **Not confirmed:** that it is available in the Tashkent location. Ask in writing and test before paying for a longer period.
3. **Object Lock and retention.** A lock cannot be used carelessly: the 12-month technical category and the 5-year categories need separate buckets or lock periods, and a legal hold needs its own indefinite lock.
4. **Location.** Audit lines contain written values, including personal data. Since 27 March 2026, [law ZRU-1125](https://lex.uz/ru/docs/8104580) requires storage in Uzbekistan for biometric data, genetic data and data of telecom subscribers, and allows other personal data abroad under conditions. Recommendation: keep the vault in Uzbekistan anyway. The lawyer should confirm this.

## 5. Not included

- Hosting of the ERP and its database
- Legal and accounting review of the retention table
- The security officer's time
- A paid notification channel, if one is chosen
- Engineering work before production: compressed storage, TLS to the DB, notifications, a separate trust domain for the signer
