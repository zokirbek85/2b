"""Documents behind one cell of the correspondence sheet. Algorithm: twob_uz/ledger."""

from twob_uz.ledger.reports import correspondence_entries_report


def execute(filters=None):
	return correspondence_entries_report(filters)
