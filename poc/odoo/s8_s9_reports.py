"""S8 trial balance (ОСВ) and S9 P&L by business unit vs the independent oracle (Odoo 19 CE + OCA).
Same oracle and same comparison rules as poc/erpnext/s8_s9_reports.py.
Platform mapping (documented, not hidden):
  * l10n_uz splits VAT into sub-accounts 4411 (input) and 6411 (output) -> rolled up to 4410 / 6410.
  * CLEARING accounts must close at zero: TMP0 (temporary opening) and Odoo's outstanding/suspense accounts.
  * Reversed entries and their reversals are excluded (ERPNext equivalent: GL rows with is_cancelled=1)."""
import sys, csv, json, pathlib, requests
from collections import defaultdict
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from common.dataset import expected_tb, expected_pnl_by_bu, CHART, OPENING_DATE, PERIOD
from oclient import Odoo, log, EVID
from s2_masters_opening import ctx

ROOT = {c[0]: c[4] for c in CHART}
ROLLUP = {"4411": "4410", "6411": "6410"}


def amls(o, cid, to_date, from_date=None):
    dom = [["company_id", "=", cid], ["parent_state", "=", "posted"], ["date", "<=", to_date]]
    if from_date: dom.append(["date", ">=", from_date])
    return o.search_read("account.move.line", dom, ["date", "account_id", "debit", "credit", "analytic_distribution", "move_id"])


def reversed_pairs(o, cid):
    rev = o.search_read("account.move", [["company_id", "=", cid], ["state", "=", "posted"],
                                         ["reversed_entry_id", "!=", False]], ["id", "reversed_entry_id"])
    return {r["id"] for r in rev} | {r["reversed_entry_id"][0] for r in rev}


def tb(o, cid):
    codes = {a["id"]: a["code"] for a in o.search_read("account.account", [], ["code"])}
    excl = reversed_pairs(o, cid)
    rows = defaultdict(lambda: {"opening": 0.0, "dr": 0.0, "cr": 0.0})
    raw = defaultdict(lambda: {"dr": 0.0, "cr": 0.0})
    for l in amls(o, cid, PERIOD[1]):
        c = codes[l["account_id"][0]]
        raw[c]["dr"] += l["debit"]; raw[c]["cr"] += l["credit"]
        if l["move_id"][0] in excl:
            continue
        r = rows[ROLLUP.get(c, c)]
        if l["date"] <= OPENING_DATE:
            r["opening"] += l["debit"] - l["credit"]
        else:
            r["dr"] += l["debit"]; r["cr"] += l["credit"]
    for r in rows.values():
        r["closing"] = r["opening"] + r["dr"] - r["cr"]
    return rows, excl


def compare(rows, oracle):
    known = set(oracle)
    diffs, clearing = {}, {}
    for a in sorted(set(rows) | known):
        got = rows.get(a, {"opening": 0, "dr": 0, "cr": 0, "closing": 0})
        if a not in known and a not in ROOT:  # platform-only account (outstanding, suspense, TMP0 ...)
            clearing[a] = round(got["closing"], 2)
            if abs(got["closing"]) > 0.01:
                diffs[a] = {"closing": round(got["closing"], 2), "expected": 0}
            continue
        if a in ("0001", "6011"):
            clearing[a] = round(got["closing"], 2)
            if abs(got["closing"]) > 0.01:
                diffs[a] = {"closing": round(got["closing"], 2), "expected": 0}
            continue
        exp = oracle.get(a) or {"opening": 0, "dr": 0, "cr": 0, "closing": 0}
        d = {k: round(got[k] - float(exp[k]), 2) for k in ("opening", "dr", "cr", "closing")}
        if any(abs(v) > 0.01 for v in d.values()):
            diffs[a] = d
    return diffs, clearing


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


def oca_trial_balance_xlsx(o, cid):
    """Export the OCA standard Trial Balance (account_financial_report) as XLSX through a web session."""
    s = requests.Session(); s.headers["Host"] = f"{o.db}.localhost"
    base = "http://127.0.0.1:8091"
    s.post(f"{base}/web/session/authenticate", json={"params": {"db": o.db, "login": o.login, "password": o.pwd}})
    def kw(model, method, args, kwargs=None):
        j = s.post(f"{base}/web/dataset/call_kw", json={"params": {"model": model, "method": method, "args": args,
                   "kwargs": {"context": {"allowed_company_ids": [cid], "lang": "en_US"}, **(kwargs or {})}}}).json()
        if "error" in j: raise RuntimeError(j["error"]["data"]["message"])
        return j["result"]
    w = kw("trial.balance.report.wizard", "create", [{"company_id": cid, "date_from": PERIOD[0], "date_to": PERIOD[1],
           "fy_start_date": "2026-01-01", "target_move": "posted", "hide_account_at_0": True}])
    act = kw("trial.balance.report.wizard", "button_export_xlsx", [[w]])
    # first report of a new company is wrapped in the "Configure your document layout" dialog
    act = act.get("context", {}).get("report_action", act)
    url = f"/report/xlsx/{act['report_name']}?options=" + requests.utils.quote(json.dumps(act.get("data", {}))) + \
          "&context=" + requests.utils.quote(json.dumps({"allowed_company_ids": [cid], "lang": "en_US"}))
    r = s.post(f"{base}/report/download", data={"data": json.dumps([url, "xlsx"]), "context": json.dumps({}),
               "csrf_token": ""})
    if r.status_code != 200 or not r.content.startswith(b"PK"):
        r = s.get(f"{base}{url}")
    ok = r.status_code == 200 and r.content.startswith(b"PK")
    if ok:
        (EVID / "S8-oca-trial-balance.xlsx").write_bytes(r.content)
    return ok, r.status_code, len(r.content)


def run(o):
    cid = ctx(o)
    oracle = expected_tb()
    rows, excl = tb(o, cid)
    diffs, clearing = compare(rows, oracle)
    tot = write_osv(rows, EVID / "S8-osv-trial-balance.csv")
    balanced = abs(tot[0] - tot[1]) < 0.01 and abs(tot[2] - tot[3]) < 0.01 and abs(tot[4] - tot[5]) < 0.01
    closing_only = {a: d for a, d in diffs.items() if abs(d.get("closing", 0)) > 0.01}
    log("S8", "osv_from_gl_matches_oracle", not diffs and balanced,
        {"accounts": len(rows), "totals(opDt,opKt,tDt,tKt,clDt,clKt)": [round(t, 2) for t in tot],
         "diffs": diffs, "clearing_accounts_closing": clearing, "excluded_reversed_moves": sorted(excl)})
    log("S8", "closing_balances_match_oracle", not closing_only, {"closing_diffs": closing_only})
    try:
        ok, code, size = oca_trial_balance_xlsx(o, cid)
        log("S8", "oca_standard_trial_balance_xlsx_exported", ok, {"http": code, "bytes": size,
            "file": "S8-oca-trial-balance.xlsx" if ok else None})
    except Exception as e:  # report the failure as evidence, do not hide it
        log("S8", "oca_standard_trial_balance_xlsx_exported", False, {"error": str(e)[:300]})

    # S9 P&L by business unit (analytic plan "Business Unit")
    an = {str(a["id"]): a["code"] or a["name"] for a in o.search_read("account.analytic.account", [], ["code", "name"])}
    codes = {a["id"]: a["code"] for a in o.search_read("account.account", [], ["code"])}
    pnl = defaultdict(float)
    for l in amls(o, cid, PERIOD[1], PERIOD[0]):
        if l["move_id"][0] in excl:
            continue
        c = ROLLUP.get(codes[l["account_id"][0]], codes[l["account_id"][0]])
        if ROOT.get(c) not in ("Income", "Expense"):
            continue
        amt = l["credit"] - l["debit"]
        dist = l["analytic_distribution"] or {}
        if not dist:
            pnl["(none)"] += amt
        for k, pct in dist.items():
            for aid in k.split(","):
                pnl[an.get(aid, aid)] += amt * pct / 100
    exp = {k: float(v) for k, v in expected_pnl_by_bu().items()}
    total_ok = abs(sum(pnl.values()) - sum(exp.values())) < 0.01
    bu_diff = {b: round(pnl.get(b, 0) - exp.get(b, 0), 2) for b in set(pnl) | set(exp)
               if abs(pnl.get(b, 0) - exp.get(b, 0)) > 0.01}
    log("S9", "pnl_total_matches_oracle", total_ok, {"odoo_total": round(sum(pnl.values()), 2),
                                                    "oracle_total": sum(exp.values())})
    log("S9", "pnl_by_business_unit_matches_oracle", not bu_diff,
        {"odoo": {k: round(v, 2) for k, v in pnl.items()}, "oracle": exp, "diffs": bu_diff})


if __name__ == "__main__":
    run(Odoo())
