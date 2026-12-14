"""Which accounting framework and which rule version apply to a company on a date (D3).

Reads only activated configuration. It never guesses: no date, no primary framework or no rule
version in force is an error, so a posting or a report cannot silently use the wrong rules.
"""


import frappe
from frappe import _
from frappe.utils import getdate

from twob_uz.frameworks import ASSIGNMENT, FRAMEWORK, RULE_VERSION
from twob_uz.frameworks.registry import active_rows


class FrameworkNotAssigned(frappe.ValidationError):
	pass


class RuleVersionNotFound(frappe.ValidationError):
	pass


def _day(on_date) -> str:
	if not on_date:
		frappe.throw(_("A date is required to resolve accounting rules."))  # getdate(None) would mean today
	return str(getdate(on_date))


def _in_force(rows, day):
	return [r for r in rows if r["valid_from"] <= day and (not r["valid_to"] or r["valid_to"] >= day)]


def _single(rows, what):
	if len(rows) > 1:  # impossible through the application; refuse rather than pick one
		frappe.throw(_("Configuration error: more than one record in force for {0}: {1}").format(what, ", ".join(r["name"] for r in rows)))
	return rows[0] if rows else None


def assignments_on(company: str, on_date) -> dict:
	rows = _in_force(active_rows(ASSIGNMENT, {"company": company}), _day(on_date))
	return {"primary": _single([r for r in rows if r["basis"] == "Primary"], company),
	        "parallel": [r for r in rows if r["basis"] == "Parallel"]}


def primary_framework(company: str, on_date) -> dict:
	row = assignments_on(company, on_date)["primary"]
	if not row:
		frappe.throw(_("Company {0} has no primary accounting framework on {1}.").format(company, _day(on_date)), FrameworkNotAssigned)
	return row


def framework_chain(framework: str) -> list[str]:
	"""The framework, then the one it continues from, and so on."""
	chain = []
	while framework and framework not in chain:
		row = active_rows(FRAMEWORK, {"name": framework})
		if not row:
			frappe.throw(_("Accounting framework {0} is not active.").format(framework))
		chain.append(framework)
		framework = row[0]["continues_from"]
	return chain


def rule_version(framework: str, subject: str, on_date) -> dict:
	"""The version in force for a subject: the framework's own, otherwise the one it continues from."""
	day = _day(on_date)
	for fw in framework_chain(framework):
		rows = [r for r in _in_force(active_rows(RULE_VERSION, {"framework": fw}), day) if subject in r["subjects"]]
		row = _single(rows, f"{fw} / {subject}")
		if row:
			return row
	frappe.throw(_("No rule version is in force for {0} / {1} on {2}.").format(framework, subject, day), RuleVersionNotFound)


def rule_for(company: str, subject: str, on_date, framework: str | None = None) -> dict:
	"""The rule version for a company. `framework` selects a parallel framework; default is the primary one."""
	if not framework:
		framework = primary_framework(company, on_date)["framework"]
	else:
		a = assignments_on(company, on_date)
		if framework not in {r["framework"] for r in [a["primary"], *a["parallel"]] if r}:
			frappe.throw(_("Framework {0} is not assigned to {1} on {2}.").format(framework, company, _day(on_date)), FrameworkNotAssigned)
	return rule_version(framework, subject, on_date)


@frappe.whitelist()
def get_accounting_context(company: str, on_date: str):
	"""Frameworks of the company on a date, each with its rule versions by subject."""
	frappe.has_permission(ASSIGNMENT, "read", throw=True)
	frappe.has_permission("Company", "read", doc=company, throw=True)
	day = _day(on_date)
	a = assignments_on(company, day)

	def with_rules(row):
		rules = {}
		for fw in framework_chain(row["framework"]):
			for v in _in_force(active_rows(RULE_VERSION, {"framework": fw}), day):
				for subject in v["subjects"]:
					rules.setdefault(subject, {"version": v["name"], "framework": fw, "standard_code": v["standard_code"],
					                           "valid_from": v["valid_from"], "valid_to": v["valid_to"]})
		return {"assignment": row["name"], "framework": row["framework"], "finance_book": row["finance_book"],
		        "valid_from": row["valid_from"], "valid_to": row["valid_to"], "rules": rules}

	return {"company": company, "on_date": day, "primary": with_rules(a["primary"]) if a["primary"] else None,
	        "parallel": [with_rules(r) for r in a["parallel"]]}
