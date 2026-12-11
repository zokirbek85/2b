"""Chain audit entries written before hashing existed."""

from twob_core.audit import rebuild_chain_for_legacy_rows


def execute():
	rebuild_chain_for_legacy_rows()
