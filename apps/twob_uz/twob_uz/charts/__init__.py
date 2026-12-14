"""Statutory chart of accounts (task A2).

template.py       a version of the chart as data: validation and dual-control snapshot
company_chart.py  which version a company uses; activation creates the accounts
guard.py          keeps the accounts of such a company consistent with its chart
seed.py           the chart of NSBU 21 as a draft (data/*.csv)

Nothing is assigned automatically. A chart can be installed only when the framework assigned to the
company (A1, decision D4) resolves to that chart on its start date.
"""

TEMPLATE = "TwoB Chart Template"
COMPANY_CHART = "TwoB Company Chart"
SUBJECT = "chart-of-accounts"
