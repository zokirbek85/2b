"""Fixed test accounts for the rule "a person sees the people who share a company" (G46)."""
from frappe_client import Frappe
from policy_lib import COMPANY, COMPANY2, COMPANY3, DOMAIN, PWD, access_change, own_password

# key -> (surname, roles, companies). The names occur nowhere else, so a search of an answer for a
# name cannot hit by accident. "off" is disabled after it received its company; "new" and "free" never get one.
PEOPLE = {
	"a": ("Gaxalpha", ["2B Accountant"], [COMPANY]),
	"a2": ("Gaxatwo", ["2B Sales Manager"], [COMPANY]),
	"b": ("Gaxbravo", ["2B Accountant"], [COMPANY2]),
	"c": ("Gaxcharlie", ["2B Accountant"], [COMPANY3]),
	"ab": ("Gaxabboth", ["2B Accountant"], [COMPANY, COMPANY2]),
	"bc": ("Gaxbcboth", ["2B Sales Manager"], [COMPANY2, COMPANY3]),
	"off": ("Gaxoff", ["2B Accountant"], [COMPANY]),
	"free": ("Gaxfree", ["2B Auditor"], []),
	"new": ("Gaxnew", [], []),
	"admin_a": ("Gaxadmina", ["2B Company Administrator"], [COMPANY]),
	"hr_a": ("Gaxhra", ["2B HR Manager"], [COMPANY]),
}


def email(key):
	return f"g46.{key}@{DOMAIN}"


def full_name(key):
	return f"Person {PEOPLE[key][0]}"


def phone(key):
	return f"+99890460{list(PEOPLE).index(key):04d}"


def create(admin, s):
	"""Creates what is missing; returns key -> session (no session for the disabled account)."""
	out = {}
	for key, (surname, roles, companies) in PEOPLE.items():
		mail = email(key)
		if not admin.exists("User", [["name", "=", mail]]):
			s["sysadmin"].insert({"doctype": "User", "email": mail, "first_name": "Person", "last_name": surname, "phone": phone(key),
			                      "send_welcome_email": 0, "new_password": PWD, "user_type": "System User"})
			if roles or companies:
				access_change(s["sysadmin"], s["sysadmin2"], mail, add_roles=roles,
				              add_permissions=[{"allow": "Company", "for_value": c} for c in companies])
			own_password(mail)
			if key == "off":
				s["sysadmin"].call("twob_core.lifecycle.disable_account", user=mail, reason="test person: a disabled account")  # N1
		if key != "off":
			out[key] = Frappe(user=mail, pwd=PWD)
	return out
