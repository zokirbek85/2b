# Uzbekistan accounting framework: verified status (as of 2026-12-09)

Source quality: **[O]** official (lex.uz, gov.uz) read directly. **[S]** secondary (buxgalter.uz, legalise.uz, tax-legal.uz), not yet confirmed on lex.uz.

## 1. NFRS (НСФО / MHXS): registrations found

| Standard | MoEF order | MoJ registration | Effective | Cancels | Scope | Source |
|---|---|---|---|---|---|---|
| NSFO 1 "Представление и раскрытие информации в финансовой отчетности" | No. 392, 23.07.2026 | **No. 3923, 13.08.2026** | **01.01.2027** | **NSBU No. 1** (order 130 of 14.06.2024, reg. 3544 of 06.08.2024) | Legal entities **except public-interest entities (ОЗО) and budget organizations** | [O] https://www.lex.uz/uz/docs/-8405084 · https://www.lex.uz/ru/docs/7050608 |
| NSFO 2 "Основы подготовки финансовой отчетности: учетная политика и учетные оценки" | No. 345, 12.03.2026 | **No. 3810, 11.04.2026** | **01.01.2027** | None stated in the order | Same as NSFO 1 | [O] https://lex.uz/ru/docs/-8130039 |
| Conceptual framework for financial reporting | No. 362, 06.05.2026 | No. 3854, 10.06.2026 | 01.01.2027 | Replaces the 2024 concept (reg. 3530) | — | [S] buxgalter.uz |
| NSFO 77 (simplified, non-governmental non-profits) | No. 386, 07.07.2026 | No. 3917, 04.08.2026 | 01.01.2028 | — | NNOs | [S] buxgalter.uz |

**Confirmed:** only **NSBU No. 1** is cancelled on 01.01.2027. Which other NSBU remain in force is **not determined from official text**. Secondary sources list NSBU 2, 4, 5, 6, 7, 11, 17, 19 and 21 as "to be replaced" by planned NFRS, with no dates. About 33 NFRS are planned for 2026–2027. The legal basis is PP-282 of 15.09.2025 ([O] https://www.lex.uz/ru/docs/7728927).

**This confirms the PO's direction:** the transition is phased, standard by standard, and not a single switch on 01.01.2027. The NAS No. 21 chart of accounts stays in force until a replacement is registered.

**NAS No. 21, read on lex.uz on 2026-12-14 [O]:** the version in force is order No. 191 of 14.11.2024, reg. **3593** of 27.12.2024, effective 01.01.2025 (https://lex.uz/uz/docs/7282737), amended by reg. 3593-1 (in force 24.09.2025, adds account 0870) and reg. 3593-2 (2026, instruction only). The 2002 standard (reg. 1181) is repealed. The ministry has published a chart for NFRS, but only as a recommendation [S] (buxgalter.uz, 04.11.2026); its numbers have other meanings. See [chart-of-accounts.md](../architecture/chart-of-accounts.md).

## 2. Who must apply IFRS (as of the acts read)
- PP-282 (in force 17.12.2025) ties mandatory IFRS to **public-interest-entity (ОЗО) status**. ОЗО are listed in a registry, updated annually by 1 July (electronic from 01.01.2026), and apply IFRS from 1 January of the year after inclusion. [O]
- PP-4611 (24.02.2020) para 1, the earlier IFRS transition for large taxpayers and JSCs, **lost force on 17.12.2025** per the lex.uz note. [O] https://www.lex.uz/ru/docs/4746049
- PP-282 para 5(г) keeps exceptions where other acts set earlier IFRS deadlines. These have not been searched yet.

**Implication:** for these two MChJs, the decisive question is ОЗО status, not large-taxpayer status alone. My original report (§0.3) said large taxpayers "must already report under IFRS". That is **superseded** by this finding and is corrected here.

## 3. Large-taxpayer status
- The current criteria are in **PF-95 of 19.05.2026**, Appendix 2, in force from 01.07.2026 [O] https://lex.uz/uz/docs/-8210422. Category (a) covers listed sectors regardless of tax paid. Category (b) requires ≥240,000 BRV of payments in 12 months **and** ≥100 employees, **but excludes cotton-textile clusters, textile producers and wholesale/retail trade enterprises**. My reading (not a legal conclusion): on sector criteria, neither Hazorasp-Textil (textile) nor ASPTEX (trading) would qualify under (b). Category (a) and the transitional rules still need checking.
- The official list page ([O] https://gov.uz/oz/soliq/sections/view/67144) shows lists only up to **2025 Q4** (dated 15.01.2026, 891 entries). PF-95 required a re-formed list by 01.07.2026, and **I did not find one published**.
- I searched the text of the 2025 Q4 list for "Hazorasp/Xazorasp/Хазорасп" and "ASPTEX/АСПТЕКС/ASP TEX". **No match.** This list appears to be one quarter's register, not necessarily the full list, so **absence is not proof**.

## 4. What is needed to close D4
1. The STIR (ИНН) of each company.
2. Confirmation from each company's **my.soliq.uz** cabinet (taxpayer category shows there), or a written reply from the tax inspectorate on large-taxpayer status.
3. Confirmation that neither company is on the **ОЗО (public-interest entity) registry** for 2026/2027.

Until all three are confirmed, the design keeps IFRS **available but not assumed mandatory** for either pilot.

## 5. Architecture requirements derived (PO direction D3)

Implemented as the [accounting framework registry](../architecture/accounting-framework-registry.md) (A1, 2026-12-14). Re-read on lex.uz that day: NSBU 1 is in force from 01.01.2025 and is repealed from 01.01.2027; NSFO 1 and NSFO 2 take effect on 01.01.2027.

- `Accounting Framework` per company with **effective-dated assignments** (e.g. NAS until 2026-12-31, NFRS from 2027-01-01, plus IFRS as a parallel book where required or chosen).
- **Versioned rule sets**, one per standard, each with `valid_from` and `valid_to`, so a standard can be switched individually as each NFRS is registered.
- Posting rules, report layouts and chart mappings resolve by **(company, framework, posting date)**. A historical period always reports under the rules in force for that period.
- Comparatives: on transition, prior-period figures are re-mapped through an explicit mapping table and never by changing posted entries.
- Regulatory watch: track lex.uz registrations monthly. Each new NFRS gets an ADR and a rule-set version.
