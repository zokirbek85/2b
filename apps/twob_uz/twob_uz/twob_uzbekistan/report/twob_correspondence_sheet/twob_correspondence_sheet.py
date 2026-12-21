"""Шахматка: debit accounts against credit accounts. Algorithm: twob_uz/ledger."""

from twob_uz.ledger.reports import correspondence_sheet_report


def execute(filters=None):
	return correspondence_sheet_report(filters)
