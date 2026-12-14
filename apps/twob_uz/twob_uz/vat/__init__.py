"""VAT of Uzbekistan (A3): effective-dated rate, accounts and templates per company, invoice checks.

rules.py   the rate by date, from activated rule versions of the A1 registry
setup.py   the company's VAT accounts (dual-controlled) and the ERPNext tax templates made from them
guard.py   sales and purchase invoices may use only the rate in force on their VAT date
"""

SETUP = "TwoB VAT Setup"
