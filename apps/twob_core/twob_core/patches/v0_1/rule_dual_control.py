"""Rules in force before dual control existed become the active configuration (logged bootstrap)."""

import frappe

from twob_core.dual_control import bootstrap_activate


def execute():
	for name in frappe.get_all("TwoB Approval Rule", filters={"active_config": ["is", "not set"]}, pluck="name"):
		bootstrap_activate("TwoB Approval Rule", name, "rule in force before dual control (migration)")
