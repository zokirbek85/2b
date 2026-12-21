"""Account card: every movement of one account with the running balance. Algorithm: twob_uz/ledger."""

from twob_uz.ledger.reports import account_card_report


def execute(filters=None):
	return account_card_report(filters)
