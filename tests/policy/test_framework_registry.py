"""A1 — accounting framework registry over HTTP: two-person activation, roles, forged fields, company
isolation, concurrent activation and rollback. Rules of the registry itself and the resolver are tested
in-bench (apps/twob_uz/twob_uz/tests/test_frameworks.py).

Activated records are history and cannot be deleted, so the tests use the two test companies and far-past
periods (1990-1999), and disable what they activated (again with two persons).
"""
import json
import threading

import pytest
from frappe_client import Frappe, FrappeError
from policy_lib import COMPANY, COMPANY2, PWD, activate, denied, uniq

FW, RSV, FWA = "TwoB Accounting Framework", "TwoB Rule Set Version", "TwoB Framework Assignment"
CONTEXT = "twob_uz.frameworks.resolver.get_accounting_context"


def refused(fn, *a, text, **kw):
	with pytest.raises(FrappeError) as e:
		fn(*a, **kw)
	assert text in str(e.value), e.value


def assignment(sess, start="1990-01-01", end="1990-12-31", framework="NAS", company=COMPANY, **kw):
	return sess.insert({"doctype": FWA, "company": company, "framework": framework, "valid_from": start, "valid_to": end,
	                    "description": uniq("A1 test"), **kw})["name"]


def version(sess, subject, start="1990-01-01", end="1990-12-31", framework="NAS", **kw):
	return sess.insert({"doctype": RSV, "title": f"A1 test {subject}", "framework": framework, "standard_code": f"TEST {subject}",
	                    "subjects": subject, "valid_from": start, "valid_to": end, "legal_act": "test only", "enabled": 1,
	                    "source_url": "https://lex.uz/test", "source_status": "Official text verified", **kw})["name"]


@pytest.fixture(autouse=True)
def clean(admin, s, setup):
	"""Free the test periods before and after each test, through dual control like any other change."""
	def sweep():
		for dt, flt in ((FWA, [["company", "in", [COMPANY, COMPANY2]]]), (RSV, [["title", "like", "A1 test %"]])):
			for r in admin.get_list(dt, [*flt, ["valid_to", "<", "2000-01-01"], ["enabled", "=", 1]], ["name"], limit=0):
				s["sysadmin"].update(dt, r["name"], {"enabled": 0})
				if admin.get(dt, r["name"]).get("active_config"):
					activate(s["sysadmin2"], dt, r["name"])
	sweep()
	yield
	sweep()


def context(sess, day="1990-06-01", company=COMPANY):
	return sess.call(CONTEXT, company=company, on_date=day)


def test_assignment_is_in_force_only_after_a_second_person_activates_it(admin, s):
	name = assignment(s["coadmin"])
	assert admin.get(FWA, name)["pending_changed_by"] == s["coadmin"].user
	assert context(s["chief"])["primary"] is None
	denied(activate, s["coadmin"], FWA, name)  # the editor
	denied(activate, admin, FWA, name)  # Administrator
	for who in ("chief", "accountant", "director", "auditor", "api"):
		denied(activate, s[who], FWA, name)  # not an activator role
	assert context(s["chief"])["primary"] is None
	activate(s["cfo"], FWA, name)
	doc = admin.get(FWA, name)
	assert doc["activation_status"] == "Active" and doc["activated_by"] == s["cfo"].user
	assert context(s["chief"])["primary"]["framework"] == "NAS"
	trail = [r["action"] for r in admin.get_list("TwoB Approval Log", [["reference_doctype", "=", FWA], ["reference_name", "=", name]],
	                                              ["action"], limit=0)]
	assert sorted(trail) == ["Config Activated", "Config Changed"]
	assert admin.call("twob_core.audit.verify_chain")["ok"]


def test_rule_version_flow_and_parallel_ifrs_through_the_api(admin, s):
	subject = uniq("tsubj").lower()
	v = version(s["coadmin"], subject, rules='{"rate": 12}')
	a = assignment(s["coadmin"])
	p = assignment(s["coadmin"], framework="IFRS", basis="Parallel", finance_book="IFRS")
	for dt, n in ((FWA, a), (FWA, p)):
		activate(s["cfo"], dt, n)
	assert subject not in context(s["accountant"])["primary"]["rules"]
	activate(s["cfo"], RSV, v)
	ctx = context(s["accountant"])
	assert ctx["primary"]["rules"][subject]["version"] == v
	assert [(x["framework"], x["finance_book"]) for x in ctx["parallel"]] == [("IFRS", "IFRS")]
	assert subject not in ctx["parallel"][0]["rules"]
	assert context(s["accountant"], "1989-12-31")["primary"] is None and context(s["accountant"], "1991-01-01")["primary"] is None


@pytest.mark.parametrize("who", ["director", "cfo", "accountant", "procurement", "sales", "wm", "ws", "hrm", "auditor", "api"])
def test_other_roles_cannot_prepare_configuration(s, who):
	denied(assignment, s[who])
	denied(version, s[who], uniq("tsubj").lower())
	denied(s[who].insert, {"doctype": FW, "framework_code": uniq("TFW"), "title": "x"})


@pytest.mark.parametrize("who", ["sales", "ws", "hrm", "api"])
def test_roles_without_read_right_get_no_context(s, who):
	denied(context, s[who])


# --------------------------------------------------------------------------- D24: the Chief Accountant prepares, never activates


def _drafts(sess):
	"""One draft of each registry document."""
	code = uniq("TFW")
	sess.insert({"doctype": FW, "framework_code": code, "title": "A1 test framework"})
	return [(FW, code), (RSV, version(sess, uniq("tsubj").lower())), (FWA, assignment(sess))]


def test_chief_accountant_prepares_and_another_person_activates(admin, s):
	for (dt, name), activator in zip(_drafts(s["chief"]), ("cfo", "coadmin", "sysadmin")):
		s["chief"].update(dt, name, {"title": "A1 test edited"} if dt != FWA else {"description": "edited by the chief"})
		doc = admin.get(dt, name)  # a saved draft waits for approval; there is no separate send step
		assert doc["activation_status"] == "Pending activation" and doc["pending_changed_by"] == s["chief"].user
		denied(activate, s["chief"], dt, name)  # own draft
		denied(activate, s["chief2"], dt, name)  # another Chief Accountant is not an activator either
		denied(activate, admin, dt, name)
		assert admin.get(dt, name)["activation_status"] == "Pending activation"
		activate(s[activator], dt, name)
		doc = admin.get(dt, name)
		assert doc["activation_status"] == "Active" and doc["activated_by"] == s[activator].user
		log = admin.get_list("TwoB Approval Log", [["reference_doctype", "=", dt], ["reference_name", "=", name]], ["action", "user"], limit=0)
		assert {(r["action"], r["user"]) for r in log} == {("Config Changed", s["chief"].user), ("Config Activated", s[activator].user)}
		if dt == FW:  # leave no enabled test framework behind
			s["chief"].update(FW, name, {"enabled": 0})
			activate(s["cfo"], FW, name)
	assert admin.call("twob_core.audit.verify_chain")["ok"]


def test_chief_accountant_who_is_also_cfo_cannot_activate_own_draft(admin, s):
	name = assignment(s["chiefcfo"])
	denied(activate, s["chiefcfo"], FWA, name)
	s["chief"].update(FWA, name, {"valid_to": "1990-11-30"})
	denied(activate, s["chiefcfo"], FWA, name)  # still one of the editors
	activate(s["cfo"], FWA, name)
	assert context(s["chief"])["primary"]["assignment"] == name


def test_chief_accountant_is_limited_to_own_company_and_cannot_delete(admin, s):
	denied(assignment, s["chief"], company=COMPANY2)
	other = assignment(s["sysadmin"], company=COMPANY2)
	denied(s["chief"].update, FWA, other, {"valid_to": "1990-06-30"})
	own = assignment(s["chief"])
	denied(s["chief"].update, FWA, own, {"company": COMPANY2})
	denied(s["chief"].call, "frappe.client.delete", doctype=FWA, name=own)
	assert admin.get(FWA, own)["company"] == COMPANY


def test_chief_accountant_cannot_bypass_activation_on_any_path(admin, s):
	chief = s["chief"]
	name = assignment(chief)
	config = json.dumps({"company": COMPANY, "framework": "NAS", "basis": "Primary", "finance_book": None, "enabled": 1,
	                     "valid_from": "1990-01-01", "valid_to": None})
	forged = {"activation_status": "Active", "active_config": config, "activated_by": s["cfo"].user, "pending_changed_by": s["cfo"].user,
	          "flags": {"twob_activate": 1, "ignore_permissions": 1}}

	def attempt(fn, *a, **kw):
		try:
			fn(*a, **kw)
		except FrappeError:
			pass
		doc = admin.get(FWA, name)
		assert doc["activation_status"] == "Pending activation" and not doc.get("active_config") and not doc.get("activated_by")
		assert chief.user in doc["pending_changed_by"].split()
		assert context(chief)["primary"] is None

	attempt(chief.update, FWA, name, forged)  # REST
	attempt(chief.call, "frappe.client.set_value", doctype=FWA, name=name, fieldname=forged)
	attempt(chief.call, "frappe.client.save", doc=json.dumps({**admin.get(FWA, name), **forged}))
	for action in ("Save", "Submit", "Update"):  # the request the Desk form sends
		attempt(chief.call, "frappe.desk.form.save.savedocs", doc=json.dumps({**admin.get(FWA, name), **forged}), action=action)
	attempt(chief.call, "frappe.client.bulk_update", docs=json.dumps([{"doctype": FWA, "docname": name, **forged}]))
	for method in ("twob_core.dual_control._activate", "twob_core.dual_control.bootstrap_activate", "twob_uz.frameworks.seed.seed"):
		denied(chief.call, method, doctype=FWA, name=name, doc=name, user=s["cfo"].user, comment="x")  # not callable from the web
	attempt(chief.call, "run_doc_method", dt=FWA, dn=name, method="on_update")
	# a forged new document
	new = assignment(chief, "1991-01-01", "1991-12-31", **forged)
	assert admin.get(FWA, new)["activation_status"] == "Pending activation" and not admin.get(FWA, new).get("active_config")


def test_activation_fields_cannot_be_forged(admin, s):
	forged = {"activation_status": "Active", "activated_by": s["cfo"].user,
	          "active_config": json.dumps({"company": COMPANY, "framework": "NAS", "basis": "Primary", "finance_book": None, "enabled": 1,
	                                       "valid_from": "1990-01-01", "valid_to": None})}
	name = assignment(s["coadmin"], **forged)
	s["coadmin"].update(FWA, name, forged)
	s["coadmin"].call("frappe.client.set_value", doctype=FWA, name=name, fieldname=forged)
	doc = admin.get(FWA, name)
	assert doc["activation_status"] == "Pending activation" and not doc.get("active_config") and not doc.get("activated_by")
	assert context(s["chief"])["primary"] is None


def test_activated_record_cannot_be_rewritten_renamed_or_deleted(admin, s):
	name = assignment(s["coadmin"])
	activate(s["cfo"], FWA, name)
	before = admin.get(FWA, name)["active_config"]
	for sess in (s["coadmin"], s["sysadmin"], admin):
		refused(sess.update, FWA, name, {"valid_from": "1989-01-01"}, text="can no longer change")
		refused(sess.update, FWA, name, {"framework": "NFRS"}, text="can no longer change")
	for sess in (s["sysadmin"], admin):
		denied(sess.call, "frappe.client.delete", doctype=FWA, name=name)
		with pytest.raises(FrappeError):
			sess.call("frappe.client.rename_doc", doctype=FWA, old_name=name, new_name=name + "-x")
	assert admin.get(FWA, name)["active_config"] == before


def test_end_date_change_is_a_new_draft_and_keeps_the_active_state(admin, s):
	name = assignment(s["coadmin"])
	activate(s["cfo"], FWA, name)
	s["coadmin"].update(FWA, name, {"valid_to": "1990-03-31"})
	assert context(s["chief"])["primary"]["framework"] == "NAS"
	activate(s["cfo"], FWA, name)
	assert context(s["chief"])["primary"] is None and context(s["chief"], "1990-03-31")["primary"]


def test_company_isolation(s):
	denied(assignment, s["coadmin"], company=COMPANY2)
	other = assignment(s["sysadmin"], company=COMPANY2)
	denied(activate, s["cfo"], FWA, other)  # the CFO of company 1
	activate(s["sysadmin2"], FWA, other)
	denied(context, s["chief"], company=COMPANY2)
	denied(s["chief"].get, FWA, other)
	assert other not in {r["name"] for r in s["chief"].get_list(FWA, [], ["name"])}
	assert context(s["accountant_tb2"], company=COMPANY2)["primary"]["framework"] == "NAS"
	assert context(s["chief"])["primary"] is None


def test_unverified_source_is_refused_at_activation(admin, s):
	v = version(s["coadmin"], uniq("tsubj").lower(), source_status="Not verified")
	refused(activate, s["cfo"], RSV, v, text="must be verified")
	assert admin.get(RSV, v)["activation_status"] == "Pending activation"  # the request was rolled back


@pytest.mark.parametrize("kind", ["assignment", "version"])
def test_concurrent_activation_of_overlapping_drafts_leaves_one_active(admin, s, users, kind):
	"""Three rounds of two simultaneous activations: the parent row lock lets exactly one through."""
	sessions = [Frappe(user=users["cfo"], pwd=PWD), Frappe(user=users["sysadmin"], pwd=PWD)]
	for i in range(3):
		start, end = f"199{i + 1}-01-01", f"199{i + 1}-12-31"
		if kind == "assignment":
			dt, names = FWA, [assignment(s["coadmin"], start, end, fw) for fw in ("NAS", "NFRS")]
		else:
			subject = uniq("tsubj").lower()
			dt, names = RSV, [version(s["coadmin"], subject, start, end, standard_code=f"{subject} {n}") for n in "ab"]
		barrier, errors = threading.Barrier(2), []

		def run(sess, name, dt=dt, barrier=barrier, errors=errors):
			barrier.wait()
			try:
				activate(sess, dt, name)
			except FrappeError as e:
				errors.append(e)

		threads = [threading.Thread(target=run, args=a) for a in zip(sessions, names)]
		[t.start() for t in threads]
		[t.join() for t in threads]
		active = [n for n in names if admin.get(dt, n)["activation_status"] == "Active"]
		assert len(active) == 1 and len(errors) == 1, (i, active, errors)
	assert admin.call("twob_core.audit.verify_chain")["ok"]


def test_company_default_finance_book_cannot_be_the_parallel_book(admin, s):
	p = assignment(s["coadmin"], framework="IFRS", basis="Parallel", finance_book="IFRS")
	activate(s["cfo"], FWA, p)
	before = admin.get("Company", COMPANY).get("default_finance_book")
	refused(s["sysadmin"].update, "Company", COMPANY, {"default_finance_book": "IFRS"}, text="cannot be the default book")
	assert admin.get("Company", COMPANY).get("default_finance_book") == before


def test_context_requires_a_date(s):
	for bad in ("", None):
		with pytest.raises(FrappeError):
			s["chief"].call(CONTEXT, company=COMPANY, on_date=bad)


def test_second_person_activates_in_the_browser(admin, s):
	"""The editor and Administrator see no button; the CFO activates from the form."""
	ui = pytest.importorskip("test_ui_approval_panel")
	name = assignment(s["coadmin"])
	with ui.sync_api.sync_playwright() as p:
		b = p.chromium.launch()
		try:
			button = lambda d: d.page.get_by_role("button", name="Activate (second person)")  # noqa: E731
			editor = ui.Desk(b, s["coadmin"].user)
			editor.open(FWA, name)
			assert editor.page.evaluate("cur_frm.doc.activation_status") == "Pending activation"
			assert button(editor).count() == 0
			cfo = ui.Desk(b, s["cfo"].user)
			cfo.open(FWA, name)
			button(cfo).first.click()
			cfo.prompt("checked")
			cfo.page.wait_for_function("cur_frm.doc.activation_status === 'Active'", timeout=15000)
			assert button(cfo).count() == 0
			ui.SHOTS.mkdir(parents=True, exist_ok=True)
			cfo.page.screenshot(path=str(ui.SHOTS / "a1-assignment-activated.png"))
		finally:
			b.close()
	assert admin.get(FWA, name)["activated_by"] == s["cfo"].user
