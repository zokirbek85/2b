"""G44: does this site still have the reviewed rights? Reports differences, changes nothing.

policy_guard.py refuses changes through the application. A change made in the database, by a migrate of
another app or by an upgrade is found here. Compared with:

- rights and field limits: the files of the installed apps, plus permission_policy/shipped_rights.json,
  the reviewed list of what ERPNext and Frappe HR change in their own install code;
- 2B roles: permission_policy/policy.json;
- everything else that can open data (scripts, webhooks, shares, reports, external login, mail): the
  site should have none.

Runs after every migrate and daily; a difference goes to the audit trail ("Policy Drift") and the error
log. System Administrators and auditors read it with twob_core.policy_drift.report. Putting a
difference right is a separate, controlled step; it is never done here.

A new version of ERPNext may change rights in its install code: review the findings, then renew the
list with `bench --site <clean site> execute twob_core.policy_drift.write_baseline`.
"""

import glob
import hashlib
import json
import os

import frappe
from frappe import _
from frappe.utils import cint, cstr

from twob_core.access import accounts_outside_policy
from twob_core.policy_guard import CUSTOM_FIELD_LIMITS, DANGEROUS, RIGHTS

BASELINE = os.path.join(os.path.dirname(__file__), "permission_policy", "shipped_rights.json")
FIELD_LIMITS = ("ignore_user_permissions", "permlevel", "ignore_xss_filter")
MAX_LISTED = 200


# --------------------------------------------------------------------------- what the apps ship

def _files(kind):
	"""JSON files <app>/**/<kind>/<name>/<name>.json of the installed apps."""
	for app in frappe.get_installed_apps():
		for path in glob.glob(f"{frappe.get_app_path(app)}/**/{kind}/*/*.json", recursive=True):
			if os.path.basename(path)[:-5] == os.path.basename(os.path.dirname(path)):
				with open(path) as f:
					data = json.load(f)
				if isinstance(data, dict) and data.get("name"):
					yield data


def _key(row) -> str:
	return f"{row.get('role')}|{cint(row.get('permlevel'))}|{cint(row.get('if_owner'))}"


def shipped_rights() -> tuple[dict, dict]:
	"""doctype -> "role|level|only own" -> rights;  (doctype, field) -> limits"""
	rights, fields = {}, {}
	for d in _files("doctype"):
		if d.get("doctype") != "DocType":
			continue
		rows = rights.setdefault(d["name"], {})
		for p in d.get("permissions") or []:
			rows.setdefault(_key(p), set()).update(r for r in RIGHTS if cint(p.get(r)))
		for f in d.get("fields") or []:
			fields[(d["name"], f.get("fieldname"))] = [cint(f.get(x)) for x in FIELD_LIMITS]
	return rights, fields


def site_rights() -> dict:
	"""What Frappe applies: the custom rights of a document type if it has any, else the standard ones."""
	out = {}
	for table in ("DocPerm", "Custom DocPerm"):
		found = {}
		for r in frappe.get_all(table, ["parent", "role", "permlevel", "if_owner", *RIGHTS], limit=0):
			found.setdefault(r.parent, {}).setdefault(_key(r), set()).update(p for p in RIGHTS if r[p])
		out.update(found)
	return out


def _two_b_rights() -> dict:
	from twob_core.setup.policy import expected_rights, load_policy, role_rights

	out = {}
	for dt, per_role in role_rights(load_policy()).items():
		if frappe.db.exists("DocType", dt):
			submittable = frappe.db.get_value("DocType", dt, "is_submittable")
			out[dt] = {f"{role}|0|0": expected_rights(letters, submittable) for role, letters in per_role.items()}
	return out


def _baseline() -> dict:
	with open(BASELINE) as f:
		return json.load(f)


# --------------------------------------------------------------------------- differences

HR_ROLES = ("HR Manager", "HR User", "Employee Self Service")


def _rights_differences(baseline) -> list:
	expected, _fields = shipped_rights()
	without_hr = "hrms" not in frappe.get_installed_apps()
	for dt, rows in baseline.items():
		if dt in expected:
			# rights that only the installation of Frappe HR adds are not expected on a site without it
			expected[dt].update({k: set(v) for k, v in rows.items()
			                     if not (without_hr and k.split("|")[0] in HR_ROLES and set(v) > expected[dt].get(k, set()))})
	for dt, rows in expected.items():
		for k in [k for k in rows if k.startswith("2B ")]:
			del rows[k]
	for dt, rows in _two_b_rights().items():
		expected.setdefault(dt, {}).update(rows)
	out, actual = [], site_rights()
	for dt in sorted(set(expected) | set(actual)):
		want, have = expected.get(dt, {}), actual.get(dt, {})
		for k in sorted(set(want) | set(have)):
			more, less = have.get(k, set()) - want.get(k, set()), want.get(k, set()) - have.get(k, set())
			if more or less or (k in have and k not in want):
				role, level, own = k.split("|")
				if not frappe.db.exists("DocType", dt) or (k not in have and not frappe.db.exists("Role", role)):
					continue
				out.append({"kind": "right", "document_type": dt, "role": role, "level": cint(level), "company": "all companies",
				            "detail": f"more than reviewed: {' '.join(sorted(more)) or '-'}; less: {' '.join(sorted(less)) or '-'}"
				                      + ("; only own documents" if cint(own) else "")})
	return out


def _add(out, kind, doctype, detail, role=None):
	out.append({"kind": kind, "document_type": doctype, "role": role, "level": None, "company": "all companies", "detail": detail})


def _limits() -> tuple[set, set]:
	"""Property setters and custom fields on this site that lift a limit."""
	setters = {"|".join(cstr(x) for x in (r.doc_type, r.field_name, r.property, r.value)) for r in frappe.get_all(
		"Property Setter", {"property": ["in", DANGEROUS]}, ["doc_type", "field_name", "property", "value"], limit=0)}
	fields = set()
	for r in frappe.get_all("Custom Field", fields=["dt", "fieldname", *CUSTOM_FIELD_LIMITS], limit=0):
		fields |= {f"{r.dt}|{r.fieldname}|{f}|{r[f]}" for f in CUSTOM_FIELD_LIMITS if cstr(r[f]) not in ("", "0")}
	return setters, fields


def _limit_differences(baseline) -> list:
	out, (setters, fields) = [], _limits()
	for label, found, reviewed in (("property setter", setters, baseline["property_setters"]), ("custom field", fields, baseline["custom_fields"])):
		for x in sorted(found - set(reviewed)):
			dt, field, prop, value = x.split("|", 3)
			_add(out, label, dt, f"{field or 'document'}: {prop} = {value}")
	if "Account||track_changes|1" not in setters:
		_add(out, "property setter", "Account", "the change history of accounts is switched off")
	_rights, shipped = shipped_rights()
	for r in frappe.get_all("DocField", {"parenttype": "DocType"}, ["parent", "fieldname", *FIELD_LIMITS], limit=0):
		want = shipped.get((r.parent, r.fieldname))
		if want is not None and want != [cint(r[x]) for x in FIELD_LIMITS]:
			_add(out, "field", r.parent, f"{r.fieldname}: " + ", ".join(
				f"{x} = {cint(r[x])}" for x, w in zip(FIELD_LIMITS, want, strict=True) if w != cint(r[x])))
	return out


# objects that a site of 2B does not have: document type -> filter for the ones that count
NONE_OF = {
	"Client Script": {}, "Server Script": {}, "Webhook": {}, "Auto Email Report": {}, "Automation Flow": {}, "Flow Trigger": {}, "Custom Role": {},
	"Custom HTML Block": {"private": 0}, "Web Page": {"published": 1}, "Web Form": {"is_standard": 0}, "Document Share Key": {}, "OAuth Client": {},
	"OAuth Bearer Token": {"status": "Active"}, "Social Login Key": {"enable_social_login": 1}, "Notification": {"is_standard": 0, "enabled": 1},
	"DocType": {"custom": 1}, "Report": {"is_standard": "No", "report_type": ["not in", ["Report Builder", "Custom Report"]]},
}


def _object_differences() -> list:
	out = []
	for dt, filters in NONE_OF.items():
		if not frappe.db.exists("DocType", dt):
			continue
		filters = {k: v for k, v in filters.items() if frappe.get_meta(dt).has_field(k)}
		for name in frappe.get_all(dt, filters, pluck="name", limit=0):
			_add(out, "object", dt, f"{name}: not part of the reviewed code")
	for s in frappe.get_all("DocShare", ["share_doctype", "share_name", "user", "everyone"], limit=0):
		if s.everyone or s.share_doctype != "User" or s.share_name != s.user:
			from twob_core.policy_guard import company_of

			_add(out, "share", s.share_doctype, f"{s.share_name} with {'everyone' if s.everyone else s.user}")
			out[-1]["company"] = company_of(s.share_doctype, s.share_name)
	shipped = {d["name"]: {r["role"] for r in d.get("roles") or []} for d in _files("report")}
	have = {}
	for r in frappe.get_all("Has Role", {"parenttype": "Report"}, ["parent", "role"], limit=0):
		have.setdefault(r.parent, set()).add(r.role)
	for name, roles in shipped.items():
		if frappe.db.exists("Report", name) and have.get(name, set()) != roles:
			_add(out, "report roles", "Report", f"{name}: {', '.join(sorted(have.get(name, set()))) or 'open to every role'}; reviewed: {', '.join(sorted(roles)) or '-'}")
	if frappe.db.get_single_value("LDAP Settings", "enabled"):
		_add(out, "external login", "LDAP Settings", "LDAP login is switched on")
	return out


def _mail_differences() -> list:
	"""Outgoing accounts must hold exactly the values that two persons approved."""
	from twob_core.mail_control import CHANGE, CHECKS, CLEARED, TEXTS

	out = []
	for a in frappe.get_all("Email Account", {"enable_outgoing": 1}, "*", limit=0):
		last = frappe.get_all(CHANGE, {"email_account": a.name, "status": "Applied"}, ["account_values"], order_by="decided_on desc", limit=1)
		if not last:
			_add(out, "outgoing mail", "Email Account", f"{a.name}: not approved by two persons (server {a.smtp_server}:{a.smtp_port})")
			continue
		want = {**{k: v for k, v in CLEARED.items() if k in a}, **json.loads(last[0].account_values)}
		other = [f for f in want if f in (*CHECKS, *TEXTS, *CLEARED) and (cstr(a.get(f)) or "0") != (cstr(want[f]) or "0")]
		if other:
			_add(out, "outgoing mail", "Email Account", f"{a.name}: differs from the approved values: {', '.join(sorted(other))}")
	return out


def findings() -> list:
	baseline = _baseline()
	return (_rights_differences(baseline["rights"]) + _limit_differences(baseline) + _object_differences() + _mail_differences())


def notes() -> list:
	"""Facts an administrator should know, which are decisions of the site and not differences."""
	out = []
	if frappe.conf.get("twob_admin_web_access") == "allow":
		out.append("Administrator may sign in over the web (twob_admin_web_access = allow): for development and test sites only")
	return out + account_lines()


def account_lines() -> list:
	"""G47: enabled accounts outside the 2B policy."""
	return [f"account with roles outside the 2B policy: {user}: {', '.join(roles[:5])}{', ...' if len(roles) > 5 else ''} ({len(roles)})"
	        for user, roles in accounts_outside_policy().items()]


@frappe.whitelist()
def report() -> dict:
	frappe.only_for(("2B System Administrator", "2B Auditor", "Administrator"))
	found = findings()
	return {"ok": not found, "count": len(found), "findings": found, "notes": notes()}


def _line(f) -> str:
	return f"{f['kind']}: {f['document_type']}{', role ' + f['role'] if f['role'] else ''}: {f['detail']}"


def check() -> list:
	"""Compare and record. The same set of differences is recorded once, not every day."""
	found = findings()
	_record("differences from the reviewed policy", [_line(f) for f in found])
	_record("accounts outside the 2B policy", account_lines())
	return found


def _record(what: str, lines: list):
	from twob_core.approvals.engine import LOG, log_event

	if not lines:
		return
	mark = hashlib.sha256(json.dumps(lines, sort_keys=True).encode()).hexdigest()[:12]
	last = frappe.get_all(LOG, {"action": "Policy Drift", "comment": ["like", f"%{what}%"]}, pluck="comment", order_by="creation desc", limit=1)
	if not last or f"[{mark}]" not in last[0]:
		log_event("Policy Drift", ("User", "Administrator"), user="Administrator", comment=(
			f"[{mark}] {len(lines)} {what}; company: all companies; " + " | ".join(lines[:5]))[:1000])
		frappe.log_error(title="2B permission policy drift", message="\n".join(lines[:MAX_LISTED]))
		frappe.db.commit()
	print(f"twob_core policy drift: {len(lines)} {what}, see twob_core.policy_drift.report")


def scheduled_check():
	check()


def write_baseline():
	"""Development only, on a clean site: renew the reviewed list. The difference is reviewed in git."""
	if getattr(frappe.local, "request", None) or not frappe.conf.allow_tests:
		frappe.throw(_("Only from the server console of a test site."), frappe.PermissionError)
	shipped, _fields = shipped_rights()
	rights = {}
	for dt, rows in site_rights().items():
		for k, have in rows.items():
			if not k.startswith("2B ") and have != shipped.get(dt, {}).get(k):
				rights.setdefault(dt, {})[k] = sorted(have)
	setters, fields = _limits()
	data = {"about": "Rights and field limits that the install code of ERPNext and Frappe HR sets on top of their own files. Reviewed; see policy_drift.py.",
	        "apps": {a: frappe.get_attr(f"{a}.__version__") for a in ("frappe", "erpnext", "hrms") if a in frappe.get_installed_apps()},
	        "rights": rights, "property_setters": sorted(setters), "custom_fields": sorted(fields)}
	with open(BASELINE, "w") as f:
		json.dump(data, f, indent=1, sort_keys=True)
		f.write("\n")
