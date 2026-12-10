"""S5 bank: CSV statement import, payment matching, USD revaluation (ERPNext)."""
import sys, time, json, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from client import Frappe, log
from s1_setup import acc, C, ABBR
from s2_masters_opening import cc, ensure
from s3_s7_transactions import once, submit_new, state

STATEMENTS = {
    "Main UZS": ("5110", "UZS", [("2026-11-05", 0, 106000000, "Payment to Fermer Olim", "PP-0001"),
                                 ("2026-11-22", 184400000, 0, "Textile Trade MChJ payment", "BR-1122")]),
    "Main USD": ("5210", "USD", [("2026-11-25", 5500, 0, "Global Yarn LLC SWIFT", "SW-1125")]),
}


def bank_accounts(f):
    ensure(f, "Bank", [["name", "=", "Asakabank"]], {"bank_name": "Asakabank"})
    for name, (a, cur, _) in STATEMENTS.items():
        ensure(f, "Bank Account", [["account_name", "=", name]], {"account_name": name, "bank": "Asakabank",
               "account": acc(a), "is_company_account": 1, "company": C, "account_type": None})
    return {n: f.get_list("Bank Account", [["account_name", "=", n]])[0]["name"] for n in STATEMENTS}


def import_statement(f, ba_name, rows, cur="UZS"):
    if f.exists("Bank Transaction", [["bank_account", "=", ba_name]]):
        return "already imported"
    csv = "Date,Deposit,Withdrawal,Description,Reference Number,Bank Account,Currency\n" + "".join(
        f"{d},{dep},{wd},{desc},{ref},{ba_name},{cur}\n" for d, dep, wd, desc, ref in rows)
    url = f.upload(f"stmt-{ba_name}.csv".replace(" ", "_"), csv)["file_url"]
    bsi = f.insert({"doctype": "Bank Statement Import", "company": C, "bank_account": ba_name, "bank": "Asakabank",
                    "reference_doctype": "Bank Transaction", "import_type": "Insert New Records",
                    "import_file": url, "submit_after_import": 1,
                    # Finding: without template_options the background job crashes (TypeError) and the
                    # document stays "Pending" - the UI sets this mapping during preview.
                    "template_options": json.dumps({"column_to_field_map": {}})})["name"]
    f.call("erpnext.accounts.doctype.bank_statement_import.bank_statement_import.form_start_import", data_import=bsi)
    for _ in range(60):
        st = f.get("Bank Statement Import", bsi)["status"]
        if st not in ("Pending", "", None):
            break
        time.sleep(2)
    return {"bsi": bsi, "status": st}


def s5(f):
    ba = bank_accounts(f)
    for name, (_, cur, rows) in STATEMENTS.items():
        res = import_statement(f, ba[name], rows, cur)
        bts = f.get_list("Bank Transaction", [["bank_account", "=", ba[name]], ["docstatus", "=", 1]],
                         ["name", "date", "deposit", "withdrawal", "reference_number"])
        log("S5", f"statement_import_{cur}", len(bts) == len(rows), {"import": res, "transactions": bts})
    ob_si = f.get_list("Sales Invoice", [["po_no", "=", "OB-INV-001"], ["docstatus", "=", 1]])[0]["name"]
    pe_uzs = once("s5_pe_uzs", lambda: submit_new(f, {"doctype": "Payment Entry", "company": C, "payment_type": "Receive",
        "posting_date": "2026-11-22", "party_type": "Customer", "party": "Textile Trade MChJ",
        "paid_from": acc("4010"), "paid_to": acc("5110"), "paid_amount": 184.4e6, "received_amount": 184.4e6,
        "source_exchange_rate": 1, "target_exchange_rate": 1, "reference_no": "BR-1122", "reference_date": "2026-11-22",
        "cost_center": cc("SPN"),
        "references": [{"reference_doctype": "Sales Invoice", "reference_name": ob_si, "allocated_amount": 50e6},
                       {"reference_doctype": "Sales Invoice", "reference_name": state["s4_si_uzs"], "allocated_amount": 134.4e6}]}))
    pe_usd = once("s5_pe_usd", lambda: submit_new(f, {"doctype": "Payment Entry", "company": C, "payment_type": "Receive",
        "posting_date": "2026-11-25", "party_type": "Customer", "party": "Global Yarn LLC",
        "paid_from": acc("4011"), "paid_to": acc("5210"), "paid_from_account_currency": "USD",
        "paid_to_account_currency": "USD", "paid_amount": 5500, "received_amount": 5500,
        "source_exchange_rate": 12150, "target_exchange_rate": 12150, "reference_no": "SW-1125",
        "reference_date": "2026-11-25", "cost_center": cc("SPN"),
        "references": [{"reference_doctype": "Sales Invoice", "reference_name": state["s4_si_usd"], "allocated_amount": 5500,
                        "exchange_rate": 12100}]}))
    fx = [g for g in f.gl(C, extra=[["account", "=", acc("9540")]])]
    log("S5", "receipts_and_realized_fx", abs(sum(g["credit"] - g["debit"] for g in fx) - 275000) < 0.01,
        {"pe_uzs": pe_uzs, "pe_usd": pe_usd, "fx_gl": [(g["voucher_type"], g["voucher_no"], g["credit"] - g["debit"]) for g in fx]})
    # reconcile each bank transaction with its payment
    match = {"PP-0001": state["s3_payment_farmer"], "BR-1122": pe_uzs, "SW-1125": pe_usd}
    done = []
    for bt in f.get_list("Bank Transaction", [["company", "=", C], ["docstatus", "=", 1]],
                         ["name", "reference_number", "unallocated_amount", "deposit", "withdrawal"]):
        if bt["unallocated_amount"] and bt["reference_number"] in match:
            f.call("erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool.reconcile_vouchers",
                   bank_transaction_name=bt["name"], vouchers=json.dumps([{"payment_doctype": "Payment Entry",
                   "payment_name": match[bt["reference_number"]], "amount": bt["deposit"] or bt["withdrawal"]}]))
        done.append(f.get("Bank Transaction", bt["name"]))
    log("S5", "bank_reconciliation", all(d["status"] == "Reconciled" for d in done),
        [(d["name"], d["reference_number"], d["status"], d["unallocated_amount"]) for d in done])
    # month-end revaluation of the USD account
    def reval():
        ex = f.get_list("Exchange Rate Revaluation", [["company", "=", C], ["docstatus", "=", 1]])
        if ex:
            if not f.exists("Journal Entry", [["voucher_type", "=", "Exchange Rate Revaluation"]]):
                f.doc_method("Exchange Rate Revaluation", ex[0]["name"], "make_jv_entries")
            return ex[0]["name"]
        row = f.call("erpnext.accounts.doctype.exchange_rate_revaluation.exchange_rate_revaluation.get_account_details",
                     company=C, posting_date="2026-11-30", account=acc("5210"), rounding_loss_allowance=0.05)
        row.update({"account": acc("5210")})
        err = f.insert({"doctype": "Exchange Rate Revaluation", "company": C, "posting_date": "2026-11-30",
                        "rounding_loss_allowance": 0.05, "accounts": [row], "docstatus": 1})["name"]
        log("S5", "revaluation_row", True, row)
        f.doc_method("Exchange Rate Revaluation", err, "make_jv_entries")
        return err
    err = once("s5_revaluation", reval)
    jes = f.get_list("Journal Entry", [["voucher_type", "=", "Exchange Rate Revaluation"]], ["name", "docstatus", "total_debit"])
    for je in jes:
        if je["docstatus"] == 0:
            f.submit("Journal Entry", je["name"])
    bal = f.balance(C, acc("5210"), "2026-11-30")
    log("S5", "usd_revaluation", abs(bal - 187_860_000) < 0.01, {"err": err, "journals": jes, "5210_balance": bal,
                                                                 "expected": 187_860_000})


if __name__ == "__main__":
    s5(Frappe())
