"""A2: the chart of accounts of NSBU 21 as drafts. No company is changed."""

from twob_uz.charts.seed import seed as seed_chart
from twob_uz.frameworks.seed import seed


def execute():
	seed()
	seed_chart()
