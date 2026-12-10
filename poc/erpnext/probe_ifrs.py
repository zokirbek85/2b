"""Extra probe S8-IFRS (ERPNext): parallel IFRS adjustments via Finance Book, on the restored copy poc2r."""
import os, sys, pathlib
os.environ["POC_SITE"] = "poc2r.localhost"; os.environ["POC_RUN"] = "run2-restore-poc2r.localhost"
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from client import Frappe, log
from s1_setup import acc, C
from s2_masters_opening import cc, ensure
f = Frappe()
ensure(f, "Finance Book", [["name", "=", "IFRS"]], {"finance_book_name": "IFRS"})
if not f.exists("Journal Entry", [["finance_book", "=", "IFRS"]]):
    f.insert({"doctype": "Journal Entry", "company": C, "posting_date": "2026-11-30", "finance_book": "IFRS",
              "user_remark": "IFRS 9 expected credit loss on receivables (probe)", "docstatus": 1,
              "accounts": [{"account": acc("9430"), "debit_in_account_currency": 2e6, "cost_center": cc("ADM")},
                           {"account": acc("4010"), "credit_in_account_currency": 2e6, "party_type": "Customer",
                            "party": "Textile Trade MChJ", "cost_center": cc("ADM")}]})
def tb(book, include_default):
    flt = {"company": C, "fiscal_year": "2026", "from_date": "2026-11-01", "to_date": "2026-11-30",
           "show_zero_values": 0, "include_default_book_entries": include_default, "presentation_currency": "UZS"}
    if book: flt["finance_book"] = book
    rows = f.report("Trial Balance", flt)["result"]
    return {r["account"].split(" - ")[0]: round(r.get("closing_debit", 0) - r.get("closing_credit", 0), 2)
            for r in rows if isinstance(r, dict) and r.get("account") and r["account"].split(" - ")[0] in ("9430", "4010")}
stat, ifrs = tb(None, 1), tb("IFRS", 1)
log("PROBE", "ifrs_finance_book_parallel_tb", stat != ifrs and abs((ifrs.get("9430", 0) - stat.get("9430", 0)) - 2e6) < 0.01,
    {"statutory_tb(no book)": stat, "ifrs_tb(IFRS + default entries)": ifrs})
