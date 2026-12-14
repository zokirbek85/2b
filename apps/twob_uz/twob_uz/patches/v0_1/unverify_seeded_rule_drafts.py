"""D24: seeded rule versions wait for an independent check of the official text. Earlier seeds marked the
drafts as verified; only drafts that no person has edited or activated are changed."""

import frappe

from twob_uz.frameworks import RULE_VERSION
from twob_uz.frameworks.seed import RULE_VERSIONS


def execute():
	for spec in RULE_VERSIONS:
		for name in frappe.get_all(RULE_VERSION, {"framework": spec["framework"], "standard_code": spec["standard_code"]}, pluck="name"):
			doc = frappe.get_doc(RULE_VERSION, name)
			if doc.active_config or doc.pending_changed_by != "Administrator" or doc.source_status == "Not verified":
				continue
			doc.source_status = "Not verified"
			doc.save(ignore_permissions=True)
