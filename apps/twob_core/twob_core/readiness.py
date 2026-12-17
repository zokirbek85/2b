"""Is this site ready to work? The last step of an installation (docs/deployment/installation-runbook.md).

	bench --site <site> execute twob_core.readiness.report

Reads only. Each line of `problems` is something that has to be done before people work on the site.
A company without posting rules is safe but closed (G51), so it is listed as well.
"""

import frappe

from twob_core import audit, hooks, live, policy_drift
from twob_core.access import accounts_outside_policy, admin_web_access
from twob_core.approvals.engine import SUBMIT_GOVERNED, has_posting_rule
from twob_core.company_scope import PEOPLE, REFERENCE, user_companies
from twob_core.guards import WAREHOUSE_BOUND_ROLES


def closed_documents(companies=None) -> dict[str, list]:
	"""company -> document types it cannot post yet, because no active rule exists"""
	out = {}
	types = sorted(dt for dt in SUBMIT_GOVERNED if frappe.db.exists("DocType", dt))
	for c in frappe.get_all("Company", pluck="name", order_by="name", limit=0):
		if companies is not None and c not in companies:
			continue
		if missing := [dt for dt in types if not has_posting_rule(c, dt)]:
			out[c] = missing
	return out


def problems(companies=None) -> list[str]:
	from twob_core.credentials import other_system_administrators
	from twob_core.twob_core.doctype.twob_security_settings.twob_security_settings import active_settings

	out = []
	if not frappe.is_setup_complete():
		out.append("the Setup Wizard is not finished")
	if admin_web_access():
		out.append("Administrator may sign in over the web: set twob_admin_web_access to deny (production)")
	if (n := other_system_administrators("")) < 2:
		out.append(f"{n} System Administrators; at least 2 are needed for every change of access")
	for user, roles in accounts_outside_policy().items():
		out.append(f"account with roles outside the 2B policy: {user} ({len(roles)} roles)")
	listed = {r for r, _t in active_settings().get("stock_operations") or []}
	for role in sorted(WAREHOUSE_BOUND_ROLES - listed):
		out.append(f"no active list of stock operations for {role}: the role cannot enter stock documents")
	for company, types in closed_documents(companies).items():
		out.append(f"company {company} cannot post, no active approval rule: {', '.join(types)}")
	for doctype in (*REFERENCE, *PEOPLE):  # Frappe keeps the list of hooks in its cache until migrate or clear-cache (G43, G46)
		for hook, function in (("permission_query_conditions", "query_condition"), ("has_permission", "has_permission")):
			if f"twob_core.company_scope.{function}" not in frappe.get_hooks(hook).get(doctype, []):
				out.append(f"{doctype} is not limited to what the reader may see ({hook}): run migrate or clear-cache")
	overrides = frappe.get_hooks("override_whitelisted_methods")
	if missing := [m for m, f in hooks.override_whitelisted_methods.items() if f not in overrides.get(m, [])]:
		out.append(f"{len(missing)} functions of the framework are not limited ({missing[0]}, ...): run migrate or clear-cache")
	out += live.problems()  # G54
	out += audit.protection_gaps()  # G55
	if not frappe.db.exists("Email Account", {"enable_outgoing": 1, "default_outgoing": 1}):
		out.append("no outgoing mail: accounts cannot be recovered")
	if found := policy_drift.findings():
		out.append(f"{len(found)} differences from the reviewed permission policy, see twob_core.policy_drift.report")
	return out


@frappe.whitelist()
def report() -> dict:
	frappe.only_for(("2B System Administrator", "Administrator"))
	found = problems(user_companies(frappe.session.user))
	return {"ready": not found, "problems": found}
