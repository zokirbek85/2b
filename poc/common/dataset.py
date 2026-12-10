"""
2B PoC — common data set ("Demo Tekstil MChJ") used identically by the ERPNext and Odoo PoCs.

All amounts in UZS unless stated. Fictitious data only (no pilot / production data).
The EXPECTED ledger below is computed independently of either ERP and is the
acceptance oracle for S8 (trial balance) and S9 (P&L by business unit).
"""
from collections import defaultdict
from decimal import Decimal as D, ROUND_HALF_UP

COMPANY = {"name": "Demo Tekstil MChJ", "abbr": "DT", "currency": "UZS",
           "country": "Uzbekistan", "stir": "300000000", "vat_rate": D("12")}
OPENING_DATE = "2026-10-31"
PERIOD = ("2026-11-01", "2026-11-30")
RATES = {"2026-10-31": D("12000"), "2026-11-20": D("12100"),
         "2026-11-25": D("12150"), "2026-11-30": D("12120")}
BUSINESS_UNITS = ["GIN", "SPN", "AGR", "ADM"]  # ginning, spinning, agriculture, admin

# Reduced NAS (BHMS) No.21 chart. (code, name, parent_code, is_group, root, erp_type_hint, currency)
CHART = [
    ("0000", "Temporary accounts", None, 1, "Asset", "", None),
    ("0001", "Temporary opening", "0000", 0, "Asset", "Temporary", None),
    ("0100", "Fixed assets", None, 1, "Asset", "", None),
    ("0130", "Machinery and equipment", "0100", 0, "Asset", "Fixed Asset", None),
    ("0230", "Accumulated depreciation of machinery", "0100", 0, "Asset", "Accumulated Depreciation", None),
    ("1000", "Inventories", None, 1, "Asset", "Stock", None),
    ("1010", "Raw materials", "1000", 0, "Asset", "Stock", None),
    ("1050", "Fuel", "1000", 0, "Asset", "Stock", None),
    ("2000", "Production", None, 1, "Asset", "", None),
    ("2010", "Main production", "2000", 0, "Asset", "Expenses Included In Valuation", None),
    ("2800", "Finished goods", None, 1, "Asset", "Stock", None),
    ("2810", "Finished goods in warehouse", "2800", 0, "Asset", "Stock", None),
    ("4000", "Receivables", None, 1, "Asset", "", None),
    ("4010", "Receivables from customers (UZS)", "4000", 0, "Asset", "Receivable", None),
    ("4011", "Receivables from customers (USD)", "4000", 0, "Asset", "Receivable", "USD"),
    ("4410", "VAT on purchases (input VAT)", "4000", 0, "Asset", "Tax", None),
    ("5000", "Cash", None, 1, "Asset", "Cash", None),
    ("5010", "Cash in national currency", "5000", 0, "Asset", "Cash", None),
    ("5100", "Bank accounts", None, 1, "Asset", "Bank", None),
    ("5110", "Settlement account (UZS)", "5100", 0, "Asset", "Bank", None),
    ("5210", "Foreign currency account (USD)", "5100", 0, "Asset", "Bank", "USD"),
    ("6000", "Current liabilities", None, 1, "Liability", "", None),
    ("6010", "Payables to suppliers", "6000", 0, "Liability", "Payable", None),
    ("6011", "Goods received not invoiced", "6000", 0, "Liability", "Stock Received But Not Billed", None),
    ("6410", "VAT payable to budget", "6000", 0, "Liability", "Tax", None),
    ("8300", "Charter capital", None, 1, "Equity", "", None),
    ("8330", "Shares/contributions (charter capital)", "8300", 0, "Equity", "Equity", None),
    ("8700", "Retained earnings", None, 1, "Equity", "", None),
    ("8710", "Retained earnings (uncovered loss)", "8700", 0, "Equity", "Equity", None),
    ("9000", "Revenue", None, 1, "Income", "", None),
    ("9010", "Revenue from sale of finished goods", "9000", 0, "Income", "Income Account", None),
    ("9500", "Financial income", None, 1, "Income", "", None),
    ("9540", "Foreign exchange gains", "9500", 0, "Income", "", None),
    ("9100", "Cost of sales", None, 1, "Expense", "", None),
    ("9110", "Cost of finished goods sold", "9100", 0, "Expense", "Cost of Goods Sold", None),
    ("9400", "Period expenses", None, 1, "Expense", "", None),
    ("9430", "Other operating expenses", "9400", 0, "Expense", "Stock Adjustment", None),
    ("9435", "Rounding differences", "9400", 0, "Expense", "Round Off", None),
    ("9436", "Depreciation expense", "9400", 0, "Expense", "Depreciation", None),
    ("9600", "Financial expenses", None, 1, "Expense", "", None),
    ("9620", "Foreign exchange losses", "9600", 0, "Expense", "", None),
]

WAREHOUSES = {  # name -> stock account
    "Raw cotton yard": "1010", "Gin floor": "1010", "Materials store": "1050",
    "Fiber store": "2810", "Seed store": "2810", "Yarn store": "2810",
}
ITEMS = [  # code, name, uom, is_stock, batch, default warehouse
    ("RAW-COTTON", "Raw cotton", "Kg", 1, 1, "Raw cotton yard"),
    ("FIBER", "Cotton fiber (lint)", "Kg", 1, 0, "Fiber store"),
    ("SEED", "Cotton seed", "Kg", 1, 0, "Seed store"),
    ("LINTER", "Cotton linter", "Kg", 1, 0, "Fiber store"),
    ("GIN-WASTE", "Ginning waste (ulyuk)", "Kg", 1, 0, "Fiber store"),
    ("YARN-30-1", "Yarn Ne 30/1", "Kg", 1, 0, "Yarn store"),
    ("DIESEL", "Diesel fuel", "Litre", 1, 0, "Materials store"),
    ("TRANSPORT", "Transport service", "Nos", 0, 0, None),
    ("ELECTRICITY", "Electricity (production)", "Nos", 0, 0, None),
]
SUPPLIERS = ["Fermer Olim", "Agro Supply MChJ", "Hududiy Elektr Tarmoqlari"]
CUSTOMERS = [("Textile Trade MChJ", "UZS"), ("Global Yarn LLC", "USD")]

# ---------------------------------------------------------------- opening (S2)
OPENING = {
    "assets": [  # name, bu, cost, accumulated depreciation
        ("Gin stand GS-1", "GIN", D("300000000"), D("60000000")),
        ("Ring spinning frame RS-1", "SPN", D("600000000"), D("120000000")),
    ],
    "stock": [  # item, warehouse, qty, rate, batch
        ("RAW-COTTON", "Raw cotton yard", D("20000"), D("8000"), "RC-OB-I"),
        ("YARN-30-1", "Yarn store", D("5000"), D("45000"), None),
    ],
    "ar": [("Textile Trade MChJ", "OB-INV-001", D("50000000"))],
    "ap": [("Fermer Olim", "OB-BILL-001", D("30000000"))],
    "cash": {"5110": D("200000000"), "5010": D("5000000")},
    "usd_bank": D("10000"),  # USD at 12,000
    "capital": D("1000000000"), "retained": D("450000000"),
}

# ------------------------------------------------------------- ginning (S7)
GINNING = {
    "date": "2026-11-15", "input_qty": D("10000"), "input_rate": D("8000"),
    "processing_cost": D("4000000"),
    "outputs": [  # item, qty, market price used as joint-cost allocation key
        ("FIBER", D("3400"), D("18000")), ("SEED", D("5800"), D("3000")),
        ("LINTER", D("300"), D("4000")), ("GIN-WASTE", D("500"), D("0")),
    ],
}


def q2(x):
    return x.quantize(D("0.01"), rounding=ROUND_HALF_UP)


def ginning_allocation():
    total_cost = GINNING["input_qty"] * GINNING["input_rate"] + GINNING["processing_cost"]
    mv = {i: q * p for i, q, p in GINNING["outputs"]}
    total_mv = sum(mv.values())
    alloc = {i: q2(total_cost * v / total_mv) for i, v in mv.items()}
    # put rounding residue on the main product
    alloc["FIBER"] += total_cost - sum(alloc.values())
    return total_cost, alloc


def expected_ledger():
    """Return list of (date, account, debit, credit, bu, ref) — independent oracle."""
    L = []

    def je(date, ref, bu, *lines):
        dr = sum(l[1] for l in lines); cr = sum(l[2] for l in lines)
        assert dr == cr, (ref, dr, cr)
        for acc, d, c in lines:
            L.append((date, acc, d, c, bu, ref))

    O = OPENING
    z = D(0)
    # S2 opening (net of temporary account, which must end at zero)
    je(OPENING_DATE, "S2-opening", "ADM",
       ("0130", D("900000000"), z), ("0230", z, D("180000000")),
       ("1010", D("160000000"), z), ("2810", D("225000000"), z),
       ("4010", D("50000000"), z), ("6010", z, D("30000000")),
       ("5110", D("200000000"), z), ("5010", D("5000000"), z),
       ("5210", D("120000000"), z),
       ("8330", z, O["capital"]), ("8710", z, O["retained"]))
    # S3 procurement
    je("2026-11-03", "S3-raw-cotton", "GIN", ("1010", D("76000000"), z), ("6010", z, D("76000000")))
    je("2026-11-04", "S3-diesel", "AGR", ("1050", D("24000000"), z), ("4410", D("2880000"), z),
       ("6010", z, D("26880000")))
    je("2026-11-05", "S3-payment", "GIN", ("6010", D("106000000"), z), ("5110", z, D("106000000")))
    # S7 electricity charged to main production, then ginning
    je("2026-11-14", "S7-electricity", "GIN", ("2010", D("4000000"), z), ("6010", z, D("4000000")))
    total, alloc = ginning_allocation()
    je(GINNING["date"], "S7-ginning", "GIN", ("2810", total, z), ("1010", z, D("80000000")),
       ("2010", z, D("4000000")))
    # S4 sales
    je("2026-11-20", "S4-sale-uzs", "SPN", ("4010", D("134400000"), z), ("9010", z, D("120000000")),
       ("6410", z, D("14400000")), ("9110", D("90000000"), z), ("2810", z, D("90000000")))
    je("2026-11-20", "S4-sale-usd", "SPN", ("4011", D("66550000"), z), ("9010", z, D("66550000")),
       ("9110", D("45000000"), z), ("2810", z, D("45000000")))
    # S5 bank
    je("2026-11-22", "S5-receipt-uzs", "SPN", ("5110", D("184400000"), z), ("4010", z, D("184400000")))
    je("2026-11-25", "S5-receipt-usd", "SPN", ("5210", D("66825000"), z), ("4011", z, D("66550000")),
       ("9540", z, D("275000")))
    je("2026-11-30", "S5-revaluation", "ADM", ("5210", D("1035000"), z), ("9540", z, D("1035000")))
    # S6 stock count shortage
    je("2026-11-28", "S6-count", "SPN", ("9430", D("450000"), z), ("2810", z, D("450000")))
    # S10 API-created supplier invoice (approved)
    je("2026-11-26", "S10-api-invoice", "AGR", ("9430", D("5000000"), z), ("4410", D("600000"), z),
       ("6010", z, D("5600000")))
    # S11 erroneous JE posted then reversed — net zero, deliberately not in oracle
    return L


def expected_tb():
    """Closing balances (debit positive) per leaf account at 2026-11-30, plus period turnover."""
    opening = defaultdict(D); turn_dr = defaultdict(D); turn_cr = defaultdict(D)
    for date, acc, d, c, bu, ref in expected_ledger():
        if date <= OPENING_DATE:
            opening[acc] += d - c
        else:
            turn_dr[acc] += d; turn_cr[acc] += c
    accs = sorted(set(opening) | set(turn_dr) | set(turn_cr))
    return {a: {"opening": opening[a], "dr": turn_dr[a], "cr": turn_cr[a],
                "closing": opening[a] + turn_dr[a] - turn_cr[a]} for a in accs}


def expected_pnl_by_bu():
    roots = {c[0]: c[4] for c in CHART}
    out = defaultdict(D)
    for date, acc, d, c, bu, ref in expected_ledger():
        if roots[acc] in ("Income", "Expense") and date > OPENING_DATE:
            out[bu] += c - d  # profit positive
    return dict(out)


if __name__ == "__main__":
    tb = expected_tb()
    print(f"{'acc':6}{'opening':>18}{'dr':>18}{'cr':>18}{'closing':>18}")
    for a, r in tb.items():
        print(f"{a:6}{r['opening']:>18,.2f}{r['dr']:>18,.2f}{r['cr']:>18,.2f}{r['closing']:>18,.2f}")
    print("sum closing:", sum(r["closing"] for r in tb.values()))
    print("ginning allocation:", ginning_allocation())
    pnl = expected_pnl_by_bu()
    print("P&L by BU:", pnl, "total:", sum(pnl.values()))
