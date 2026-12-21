"""ОСВ: opening, turnover and closing by account. Algorithm: twob_uz/ledger."""

from twob_uz.ledger.reports import trial_balance_report


def execute(filters=None):
	return trial_balance_report(filters)
