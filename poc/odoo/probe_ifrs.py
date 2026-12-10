"""Extra probe S8-IFRS (Odoo CE): no ledger/book concept in CE -> IFRS adjustments in a dedicated journal,
statutory TB = all journals except IFRS (OCA trial balance journal filter). Runs on the restored copy odoo2r."""
import os, sys, pathlib
os.environ["ODOO_DB"] = "odoo2r"; os.environ["POC_RUN"] = "run2-restore-odoo2r"
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from oclient import Odoo, log
from s2_masters_opening import ctx, acc, dist, ensure
from s3_s7_transactions import partner
o = Odoo(); cid = ctx(o)
j = ensure(o, "account.journal", [["code", "=", "IFRS"], ["company_id", "=", cid]],
           {"name": "IFRS adjustments", "code": "IFRS", "type": "general", "company_id": cid})
if not o.search_read("account.move", [["journal_id", "=", j]], ["id"]):
    m = o.create("account.move", {"move_type": "entry", "journal_id": j, "date": "2026-11-30",
        "ref": "IFRS 9 expected credit loss on receivables (probe)", "line_ids": [
            (0, 0, {"account_id": acc(o, "9430"), "debit": 2e6, "analytic_distribution": dist(o, "ADM")}),
            (0, 0, {"account_id": acc(o, "4010"), "credit": 2e6, "partner_id": partner(o, "Textile Trade MChJ")})]})
    o.x("account.move", "action_post", [m])
def bal(code, exclude_ifrs):
    dom = [["company_id", "=", cid], ["parent_state", "=", "posted"], ["date", "<=", "2026-11-30"], ["account_id", "=", acc(o, code)]]
    if exclude_ifrs: dom.append(["journal_id", "!=", j])
    return round(sum(l["balance"] for l in o.search_read("account.move.line", dom, ["balance"])), 2)
stat = {c: bal(c, True) for c in ("9430", "4010")}; ifrs = {c: bal(c, False) for c in ("9430", "4010")}
std = {c: bal(c, False) for c in ("9430",)}
log("PROBE", "ifrs_parallel_via_journal_filter", abs((ifrs["9430"] - stat["9430"]) - 2e6) < 0.01, {
    "statutory(excl. IFRS journal)": stat, "ifrs(all journals)": ifrs,
    "caveat": "convention only: standard CE reports (P&L, balance sheet, aged AR) include the IFRS journal unless every "
              "report is filtered; the receivable of the customer is reduced in the statutory subledger too"})
