"""Capture the same set of UI screens on both PoC platforms (run inside the Playwright container).
Usage: python screenshots.py <out_dir>   — needs the container attached to both PoC networks."""
import sys, pathlib
from playwright.sync_api import sync_playwright

OUT = pathlib.Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
E = "http://poc2.localhost:8080"     # ERPNext frontend (resolved to the frontend container)
O = "http://odoo2.localhost:8069"    # Odoo (resolved to the odoo container)
RULES = "MAP poc2.localhost twob-erpnext-frontend-1, MAP odoo2.localhost twob-odoo-odoo-1"

ERP = [("01-login", f"{E}/login", False),
       ("02-trial-balance", f"{E}/app/query-report/Trial Balance?company=Demo%20Tekstil%20MChJ&from_date=2026-11-01&to_date=2026-11-30&fiscal_year=2026", True),
       ("03-purchase-invoice-approved", f"{E}/app/purchase-invoice/ACC-PINV-2026-00005", True),
       ("04-manufacture-stock-entry", f"{E}/app/stock-entry/MAT-STE-2026-00002", True),
       ("05-bank-reconciliation", f"{E}/app/bank-transaction", True),
       ("06-profit-and-loss", f"{E}/app/query-report/Profit and Loss Statement?company=Demo%20Tekstil%20MChJ&filter_based_on=Date%20Range&period_start_date=2026-11-01&period_end_date=2026-11-30&periodicity=Monthly", True),
       ("07-sales-invoice-usd", f"{E}/app/sales-invoice/ACC-SINV-2026-00003", True)]
ODO = [("01-login", f"{O}/web/login", False),
       ("02-chart-of-accounts", f"{O}/odoo/action-account.action_account_form", True),
       ("03-vendor-bill-approved", f"{O}/odoo/action-account.action_move_in_invoice_type/21", True),
       ("04-manufacturing-order", f"{O}/odoo/action-mrp.mrp_production_action/1", True),
       ("05-bank-reconciliation", f"{O}/odoo/action-account_reconcile_oca.action_bank_statement_line_reconcile", True),
       ("06-trial-balance-wizard", f"{O}/odoo/action-account_financial_report.action_trial_balance_wizard", True),
       ("07-customer-invoice-usd", f"{O}/odoo/action-account.action_move_out_invoice_type/13", True)]

with sync_playwright() as p:
    b = p.chromium.launch(args=[f"--host-resolver-rules={RULES}"])
    for name, shots, login in [x for x in (("erpnext", ERP, "erp"), ("odoo", ODO, "odoo")) if x[0] in sys.argv[2:] or len(sys.argv) == 2]:
        ctx = b.new_context(viewport={"width": 1440, "height": 900}, locale="en-US")
        pg = ctx.new_page()
        if login == "erp":
            pg.goto(f"{E}/login"); pg.screenshot(path=OUT / f"{name}-01-login.png")
            st = pg.evaluate("""() => fetch('/api/method/login', {method: 'POST',
                body: new URLSearchParams({usr: 'Administrator', pwd: 'admin'})}).then(r => r.status)""")
            assert st == 200, st
        else:
            pg.goto(f"{O}/web/login"); pg.screenshot(path=OUT / f"{name}-01-login.png")
            ok = pg.evaluate("""() => fetch('/web/session/authenticate', {method: 'POST',
                headers: {'Content-Type': 'application/json'}, body: JSON.stringify({params: {db: 'odoo2',
                login: 'admin', password: 'admin'}})}).then(r => r.json()).then(j => !!j.result)""")
            assert ok
            # show company 2 (Demo Tekstil) only
            pg.goto(f"{O}/odoo?cids=2")
        for shot, url, needs_login in shots[1:]:
            try:
                pg.goto(url if login == "erp" else url + ("&" if "?" in url else "?") + "cids=2", timeout=60000)
                if login == "erp":
                    pg.wait_for_load_state("networkidle", timeout=30000)
                else:  # Odoo keeps a live bus connection open -> wait for the view instead of network idle
                    pg.wait_for_selector(".o_content, .o_form_view, .o_list_view", timeout=30000)
                pg.wait_for_timeout(2500)
                t = pg.evaluate("() => { const n = performance.getEntriesByType('navigation')[0]; return n ? Math.round(n.loadEventEnd) : null }")
                print("timing", name, shot, t, "ms")
                pg.screenshot(path=OUT / f"{name}-{shot}.png", full_page=False)
                print("ok", name, shot)
            except Exception as e:
                print("FAIL", name, shot, str(e)[:200])
        ctx.close()
    b.close()
