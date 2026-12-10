"""S8 trial balance (ОСВ format) and S9 P&L by business unit vs the independent oracle (ERPNext)."""
import sys, csv, json, pathlib
from collections import defaultdict
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from common.dataset import expected_tb, expected_pnl_by_bu, CHART, OPENING_DATE, PERIOD
from client import Frappe, log, EVID
from s1_setup import C

ROOT = {c[0]: c[4] for c in CHART}
CLEARING = {"0001", "6011"}  # temporary opening and GRNI: must close at zero; turnover is platform-specific


def code(account):
    return account.split(" - ")[0]


def tb_from_gl(f):
    rows = defaultdict(lambda: {"opening": 0.0, "dr": 0.0, "cr": 0.0})
    for g in f.gl(C, to_date=PERIOD[1]):
        r = rows[code(g["account"])]
        if str(g["posting_date"]) <= OPENING_DATE:
            r["opening"] += g["debit"] - g["credit"]
        else:
            r["dr"] += g["debit"]; r["cr"] += g["credit"]
    for r in rows.values():
        r["closing"] = r["opening"] + r["dr"] - r["cr"]
    return rows


def compare(rows, oracle):
    diffs = {}
    for a in sorted(set(rows) | set(oracle)):
        got = rows.get(a, {"opening": 0, "dr": 0, "cr": 0, "closing": 0})
        exp = oracle.get(a)
        if a in CLEARING:
            if abs(got["closing"]) > 0.01:
                diffs[a] = {"closing": got["closing"], "expected": 0}
            continue
        exp = exp or {"opening": 0, "dr": 0, "cr": 0, "closing": 0}
        d = {k: round(got[k] - float(exp[k]), 2) for k in ("opening", "dr", "cr", "closing")}
        if any(abs(v) > 0.01 for v in d.values()):
            diffs[a] = d
    return diffs


def write_osv(rows, path):
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["Account", "Opening Dt", "Opening Kt", "Turnover Dt", "Turnover Kt", "Closing Dt", "Closing Kt"])
        tot = [0.0] * 6
        for a in sorted(rows):
            r = rows[a]
            vals = [max(r["opening"], 0), max(-r["opening"], 0), r["dr"], r["cr"], max(r["closing"], 0), max(-r["closing"], 0)]
            tot = [t + v for t, v in zip(tot, vals)]
            w.writerow([a] + [f"{v:.2f}" for v in vals])
        w.writerow(["TOTAL"] + [f"{v:.2f}" for v in tot])
    return tot


def run(f):
    oracle = expected_tb()
    rows = tb_from_gl(f)
    diffs = compare(rows, oracle)
    tot = write_osv(rows, EVID / "S8-osv-trial-balance.csv")
    balanced = abs(tot[0] - tot[1]) < 0.01 and abs(tot[2] - tot[3]) < 0.01 and abs(tot[4] - tot[5]) < 0.01
    log("S8", "osv_from_gl_matches_oracle", not diffs and balanced,
        {"accounts": len(rows), "totals(opDt,opKt,tDt,tKt,clDt,clKt)": [round(t, 2) for t in tot], "diffs": diffs})
    # standard ERPNext Trial Balance report
    rep = f.report("Trial Balance", {"company": C, "fiscal_year": "2026", "from_date": PERIOD[0], "to_date": PERIOD[1],
                                     "show_zero_values": 0, "with_period_closing_entry_for_opening": 0,
                                     "with_period_closing_entry_for_current_period": 0, "include_default_book_entries": 1,
                                     "presentation_currency": "UZS"})
    rep_rows = {code(r["account"]): r for r in rep["result"] if isinstance(r, dict) and r.get("account")
                and code(r["account"]) in oracle and not r.get("is_group")}
    rdiff = {a: round((r.get("closing_debit", 0) - r.get("closing_credit", 0)) - float(oracle[a]["closing"]), 2)
             for a, r in rep_rows.items()}
    rdiff = {a: d for a, d in rdiff.items() if abs(d) > 0.01}
    json.dump(rep["result"], open(EVID / "S8-standard-trial-balance-report.json", "w"), default=str, indent=1)
    log("S8", "standard_trial_balance_report_matches", not rdiff and len(rep_rows) == len(oracle),
        {"accounts_compared": len(rep_rows), "diffs": rdiff})

    # S9 P&L by business unit (cost centre) from GL
    pnl = defaultdict(float)
    for g in f.gl(C, from_date=PERIOD[0], to_date=PERIOD[1]):
        if ROOT.get(code(g["account"])) in ("Income", "Expense"):
            pnl[g["cost_center"].split(" - ")[0]] += g["credit"] - g["debit"]
    exp = {k: float(v) for k, v in expected_pnl_by_bu().items()}
    total_ok = abs(sum(pnl.values()) - sum(exp.values())) < 0.01
    bu_diff = {bu: round(pnl.get(bu, 0) - exp.get(bu, 0), 2) for bu in set(pnl) | set(exp)
               if abs(pnl.get(bu, 0) - exp.get(bu, 0)) > 0.01}
    log("S9", "pnl_total_matches_oracle", total_ok, {"erpnext_total": round(sum(pnl.values()), 2),
                                                    "oracle_total": sum(exp.values())})
    log("S9", "pnl_by_business_unit_matches_oracle", not bu_diff,
        {"erpnext": {k: round(v, 2) for k, v in pnl.items()}, "oracle": exp, "diffs": bu_diff})
    for bu in ("GIN", "SPN", "AGR", "ADM"):
        r = f.report("Profit and Loss Statement", {"company": C, "filter_based_on": "Date Range",
            "period_start_date": PERIOD[0], "period_end_date": PERIOD[1], "periodicity": "Monthly",
            "cost_center": [f"{bu} - DT"], "presentation_currency": "UZS", "accumulated_values": 0})
        json.dump(r["result"], open(EVID / f"S9-standard-pnl-{bu}.json", "w"), default=str, indent=1)
    log("S9", "standard_pnl_report_per_cost_center_exported", True, "evidence/S9-standard-pnl-*.json")


if __name__ == "__main__":
    run(Frappe())
