"""S5 bank (Odoo 19 CE + OCA): CSV statement import (OCA sheet mapping), reconciliation, USD revaluation."""
import sys, base64, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from oclient import Odoo, OdooError, log
from s2_masters_opening import ctx, acc, dist, ensure, once, state
from s3_s7_transactions import partner, journal

# identical statement content to the ERPNext run (amount >0 = deposit)
STATEMENTS = {
    "AUZS": ("UZS", [("2026-11-05", -106000000, "Payment to Fermer Olim", "PP-0001", "Fermer Olim"),
                     ("2026-11-22", 184400000, "Textile Trade MChJ payment", "BR-1122", "Textile Trade MChJ")]),
    "AUSD": ("USD", [("2026-11-25", 5500, "Global Yarn LLC SWIFT", "SW-1125", "Global Yarn LLC")]),
}


def mapping(o):
    return ensure(o, "account.statement.import.sheet.mapping", [["name", "=", "2B PoC CSV"]], {
        "name": "2B PoC CSV", "delimiter": "comma", "float_decimal_sep": "dot", "float_thousands_sep": "none",
        "file_encoding": "utf-8", "quotechar": '"', "timestamp_format": "%Y-%m-%d", "timestamp_column": "Date",
        "amount_type": "simple_value", "amount_column": "Amount", "description_column": "Description",
        "reference_column": "Reference", "partner_name_column": "Partner"})


def import_statement(o, code, rows):
    jid = journal(o, code)
    if o.search_read("account.bank.statement.line", [["journal_id", "=", jid]], ["id"]):
        return "already imported"
    csv = "Date,Amount,Description,Reference,Partner\n" + "".join(f"{d},{a},{ds},{r},{p}\n" for d, a, ds, r, p in rows)
    w = o.create("account.statement.import", {"statement_file": base64.b64encode(csv.encode()).decode(),
                 "statement_filename": f"stmt-{code}.csv", "sheet_mapping_id": mapping(o)})
    o.x("account.statement.import", "import_file_button", [w], context={"journal_id": jid})
    return "imported"


def reconcile(o, st_line, aml_ids):
    if o.search_read("account.bank.statement.line", [["id", "=", st_line]], ["is_reconciled"])[0]["is_reconciled"]:
        return "already"
    o.x("account.bank.statement.line", "add_multiple_lines", [st_line], [["id", "in", aml_ids]])
    o.x("account.bank.statement.line", "reconcile_bank_line", [st_line])
    return "reconciled"


def open_lines(o, move_ids, acc_type):
    return [l["id"] for l in o.search_read("account.move.line", [["move_id", "in", move_ids],
            ["account_id.account_type", "=", acc_type], ["reconciled", "=", False]], ["id"])]


def s5(o):
    cid = ctx(o)
    for code, (cur, rows) in STATEMENTS.items():
        res = import_statement(o, code, rows)
        lines = o.search_read("account.bank.statement.line", [["journal_id", "=", journal(o, code)]],
                              ["id", "date", "amount", "payment_ref", "partner_id"])
        log("S5", f"statement_import_{cur}", len(lines) == len(rows), {"import": res, "lines": lines})
    sl = {l["payment_ref"]: l["id"] for l in o.search_read("account.bank.statement.line", [["company_id", "=", cid]], ["payment_ref"])}
    # 1) farmer payment: match the statement line with the outstanding-payment line of the registered payment
    pay_move = o.search_read("account.payment", [["id", "=", state["s3_payment_farmer"]]], ["move_id"])[0]["move_id"][0]
    out = [l["id"] for l in o.search_read("account.move.line", [["move_id", "=", pay_move], ["credit", ">", 0]], ["id"])]
    r1 = reconcile(o, sl["Payment to Fermer Olim"], out)
    # 2) customer receipt UZS: directly against the opening invoice + the November invoice (no payment document needed)
    r2 = reconcile(o, sl["Textile Trade MChJ payment"],
                   open_lines(o, [state["s2_OB-INV-001"], state["s4_inv_uzs"]], "asset_receivable"))
    # 3) USD receipt at 12,150 against invoice booked at 12,100 -> Odoo books realized FX automatically
    r3 = reconcile(o, sl["Global Yarn LLC SWIFT"], open_lines(o, [state["s4_inv_usd"]], "asset_receivable"))
    st = o.search_read("account.bank.statement.line", [["company_id", "=", cid]], ["payment_ref", "is_reconciled"])
    log("S5", "bank_reconciliation", all(s["is_reconciled"] for s in st), {"actions": [r1, r2, r3], "lines": st})
    inv = o.search_read("account.move", [["id", "in", [state["s2_OB-INV-001"], state["s4_inv_uzs"], state["s4_inv_usd"]]]],
                        ["name", "payment_state"])
    fx = o.search_read("account.move.line", [["company_id", "=", cid], ["account_id", "=", acc(o, "9540")]],
                       ["move_id", "date", "debit", "credit"])
    log("S5", "receipts_and_realized_fx", abs(sum(l["credit"] - l["debit"] for l in fx) - 275000) < 0.01
        and all(i["payment_state"] in ("paid", "in_payment") for i in inv), {"invoices": inv, "fx_lines": fx})
    # 4) month-end revaluation of USD bank 5210 at 12,120.
    # Gap: Odoo CE has no unrealized-FX revaluation; OCA account_multicurrency_revaluation is not ported to 19.0.
    def reval():
        aml = o.search_read("account.move.line", [["account_id", "=", acc(o, "5210")], ["parent_state", "=", "posted"],
                            ["date", "<=", "2026-11-30"]], ["balance", "amount_currency"])
        bal, usd = sum(a["balance"] for a in aml), sum(a["amount_currency"] for a in aml)
        diff = round(usd * 12120 - bal, 2)
        gain, loss = acc(o, "9540"), acc(o, "9620")
        m = o.create("account.move", {"move_type": "entry", "journal_id": journal(o, "MISC"), "date": "2026-11-30",
             "ref": "Manual USD revaluation 5210 @12120 (no CE tool)", "line_ids": [
                (0, 0, {"account_id": acc(o, "5210"), "debit": max(diff, 0), "credit": max(-diff, 0), "amount_currency": 0,
                        "currency_id": o.ref("base.USD"), "name": "Revaluation"}),
                (0, 0, {"account_id": gain if diff > 0 else loss, "debit": max(-diff, 0), "credit": max(diff, 0),
                        "name": "Unrealized FX", "analytic_distribution": dist(o, "ADM")})]})
        o.x("account.move", "action_post", [m])
        return {"move": m, "usd": usd, "book_before": bal, "diff": diff}
    rv = once("s5_revaluation_manual", reval)
    bal = sum(a["balance"] for a in o.search_read("account.move.line", [["account_id", "=", acc(o, "5210")],
              ["parent_state", "=", "posted"], ["date", "<=", "2026-11-30"]], ["balance"]))
    log("S5", "usd_revaluation", abs(bal - 187_860_000) < 0.01,
        {"method": "MANUAL journal entry (CE gap)", "reval": rv, "5210_balance": bal, "expected": 187_860_000})


if __name__ == "__main__":
    s5(Odoo())
