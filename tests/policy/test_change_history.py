"""G43 over HTTP: the history of a document is shown only to a person who may open the document.

Before the fix the rule held only for users with a company limit. System Administrators and an
unlimited Chief Accountant read salary and payment amounts in the history of documents that were
refused to them. The checks go through every way that returns history: REST v1 and v2, client API,
Desk lists, counters and forms, timeline, print, search, export, dashboards and the version tools.
Background jobs and the sweep over all users are in twob_core/tests/test_change_history.py.
"""
import concurrent.futures
import json

import pytest
import requests

from frappe_client import SITE, Frappe, FrappeError
from policy_lib import (COMPANY, COMPANY2, DOMAIN, PWD, access_change, bench_execute, denied, journal, one, own_password,
                        payment, purchase_invoice, request, uniq)

LOG, VERSION, REQ = "TwoB Approval Log", "Version", "TwoB Approval Request"
TECHNICAL = ("System Settings", "Workflow", "Email Account", "Custom Field")
OLD, NEW = 7_777_777, 8_888_888
BIZ = ("salary", "payment", "invoice", "journal", "request")
DOCTYPE = {"salary": "Salary Structure Assignment", "payment": "Payment Entry", "invoice": "Purchase Invoice",
           "journal": "Journal Entry", "request": REQ}


def digits(text):
	"""Amounts are stored formatted (8 888 888,00 / 8,888,888.00); compare digits only."""
	for c in (" ", ",", ".", " ", " ", "\\u00a0", "\\u202f"):
		text = text.replace(c, "")
	return text


def form(sess, method, /, **args):
	data = {k: json.dumps(v) if isinstance(v, (list, dict)) else v for k, v in args.items()}
	return sess.s.post(f"{sess.base}/api/method/{method}", data=data)


def web(sess, path, /, **params):
	return sess.s.get(f"{sess.base}/{path}", params={k: json.dumps(v) if isinstance(v, (list, dict)) else v for k, v in params.items()})


# --------------------------------------------------------------------------- people and documents

@pytest.fixture(scope="module")
def free(admin, s):
	"""Business roles WITHOUT a company limit (fixed accounts, created once)."""
	out = {}
	for key, role in (("chief", "2B Chief Accountant"), ("cfo", "2B Chief Financial Officer"), ("auditor", "2B Auditor"),
	                  ("ws", "2B Warehouse Staff")):
		email = f"g43.{key}@{DOMAIN}"
		if not admin.exists("User", [["name", "=", email]]):
			s["sysadmin"].insert({"doctype": "User", "email": email, "first_name": f"g43 {key}", "send_welcome_email": 0,
			                      "new_password": PWD, "user_type": "System User"})
			access_change(s["sysadmin"], s["sysadmin2"], email, add_roles=[role])
			own_password(email)
		out[key] = Frappe(user=email, pwd=PWD)
	return out


@pytest.fixture(scope="module")
def docs(admin, s, setup):
	"""One document of each kind in company 1, changed from OLD to NEW; an invoice in company 2."""
	masters = json.loads(bench_execute(SITE, "twob_core.tests.payroll_setup.ensure_payroll_masters", company=COMPANY).splitlines()[-1])
	emp = s["hrm"].insert({"doctype": "Employee", "first_name": uniq("G43"), "gender": "Female", "date_of_birth": "1990-01-01",
	                       "date_of_joining": "2025-01-01", "status": "Active", "company": COMPANY})["name"]
	names = {"salary": s["hrm"].insert({"doctype": "Salary Structure Assignment", "employee": emp, "company": COMPANY,
	         "salary_structure": masters["structure"], "from_date": "2026-11-01", "base": OLD, "currency": "UZS",
	         "payroll_payable_account": masters["payable"]})["name"]}
	s["hrm"].update("Salary Structure Assignment", names["salary"], {"base": NEW})
	names["payment"] = payment(s["accountant"], setup, OLD)
	s["accountant"].update("Payment Entry", names["payment"], {"paid_amount": NEW, "received_amount": NEW})
	for key, who, company in (("invoice", "accountant", COMPANY), ("invoice2", "accountant_tb2", COMPANY2)):
		names[key] = purchase_invoice(s[who], OLD, company=company)
		row = s[who].get("Purchase Invoice", names[key])["items"][0]
		s[who].update("Purchase Invoice", names[key], {"items": [{**row, "rate": NEW}]})
	names["journal"] = journal(s["accountant"], setup, OLD)
	rows = s["accountant"].get("Journal Entry", names["journal"])["accounts"]
	for r in rows:
		r["debit_in_account_currency" if r["debit_in_account_currency"] else "credit_in_account_currency"] = NEW
	s["accountant"].update("Journal Entry", names["journal"], {"accounts": rows})
	# an approval request: its history is written by the engine when a person decides
	big = purchase_invoice(s["accountant"], 50_000_000)
	names["request"] = request(s["accountant"], "Purchase Invoice", big)["request"]
	s["chief"].call("twob_core.approvals.engine.reject", request=names["request"], reason="G43 test")
	out = {}
	for key, name in names.items():
		dt = DOCTYPE.get(key, "Purchase Invoice")
		out[key] = (dt, name, one(admin, VERSION, [["ref_doctype", "=", dt], ["docname", "=", name]]))
	return out


@pytest.fixture(scope="module")
def salary_request(s, docs):
	return request(s["hrm"], "Salary Structure Assignment", docs["salary"][1])["request"]


@pytest.fixture(scope="module")
def technical(admin, docs):
	"""A history row of each of the four technical types and of three others of the same kind."""
	types = (*TECHNICAL, "Print Settings", "Accounts Settings", "TwoB Security Settings")
	names = bench_execute(SITE, "twob_core.tests.history_rows.create", rows=[(t, None) for t in types])
	return dict(zip(types, json.loads(names.strip().splitlines()[-1])))


# --------------------------------------------------------------------------- every way to the history

def channels(sess, ref_doctype, docname, version):
	"""name of the way -> True if it returned the row, its contents or a count of it. No answer, also
	no error message, may contain the amounts."""
	f = [[VERSION, "docname", "=", docname]]
	probe = [["docname", "=", docname], ["data", "like", "%changed%"]]
	desk = dict(doctype=VERSION, fields=["name", "data"], filters=f)
	export = dict(desk, title=VERSION)
	calls = {
		"rest list": lambda: web(sess, "api/resource/Version", filters=f, fields=["name", "data"]),
		"rest list, or_filters": lambda: web(sess, "api/resource/Version", or_filters=f, fields=["name", "data"]),
		"rest one": lambda: web(sess, f"api/resource/Version/{version}"),
		"rest v2 list": lambda: web(sess, "api/v2/document/Version", filters={"docname": docname}, fields=["name", "data"]),
		"rest v2 one": lambda: web(sess, f"api/v2/document/Version/{version}"),
		"client get": lambda: form(sess, "frappe.client.get", doctype=VERSION, name=version),
		"client get by filter": lambda: form(sess, "frappe.client.get", doctype=VERSION, filters={"docname": docname}),
		"client get_list": lambda: form(sess, "frappe.client.get_list", doctype=VERSION, filters=f, fields=["name", "data"]),
		"client get_value": lambda: form(sess, "frappe.client.get_value", doctype=VERSION, filters={"name": version}, fieldname=["name", "data"]),
		"client get_count": lambda: form(sess, "frappe.client.get_count", doctype=VERSION, filters=probe),
		"desk list": lambda: form(sess, "frappe.desk.reportview.get", **desk),
		"desk get_list": lambda: form(sess, "frappe.desk.reportview.get_list", **desk),
		"desk count": lambda: form(sess, "frappe.desk.reportview.get_count", **desk),
		"desk group count": lambda: form(sess, "frappe.desk.listview.get_group_by_count", doctype=VERSION, current_filters=f, field="owner"),
		"desk form": lambda: form(sess, "frappe.desk.form.load.getdoc", doctype=VERSION, name=version),
		"desk preview": lambda: form(sess, "frappe.desk.doc_preview.get_preview", doctype=VERSION, name=version),
		"search": lambda: form(sess, "frappe.desk.search.search_link", doctype=VERSION, txt=version),
		"link fetch": lambda: web(sess, "api/method/frappe.client.validate_link_and_fetch", doctype=VERSION, docname=version, fields_to_fetch=["data"]),
		"version query": lambda: sess.s.post(f"{sess.base}/api/method/frappe.utils.diff.version_query", json={
			"doctype": VERSION, "txt": "", "searchfield": "name", "start": 0, "page_len": 20,
			"filters": {"docname": docname, "ref_doctype": ref_doctype}}),
		"print": lambda: web(sess, "printview", doctype=VERSION, name=version),
		"column fetch": lambda: form(sess, "frappe.desk.query_report.get_data_for_custom_field", doctype=VERSION, field="data", names=[version]),
		"csv export": lambda: form(sess, "frappe.desk.reportview.export_query", file_format_type="CSV", **export),
		"excel export": lambda: form(sess, "frappe.desk.reportview.export_query", file_format_type="Excel", **export),
		"document form": lambda: form(sess, "frappe.desk.form.load.getdoc", doctype=ref_doctype, name=docname),
		"document info": lambda: form(sess, "frappe.desk.form.load.get_docinfo", doctype=ref_doctype, name=docname),
		"document info, sent document": lambda: sess.s.post(f"{sess.base}/api/method/frappe.desk.form.load.get_docinfo",
		                                                    json={"doc": {"doctype": ref_doctype, "name": docname}}),
		"timeline": lambda: form(sess, "frappe.desk.form.activity.get_activity_timeline", doctype=ref_doctype, name=docname),
	}
	out = {}
	for label, call in calls.items():
		r = call()
		if label == "excel export":
			out[label] = r.status_code == 200 and r.content[:2] == b"PK" and _sheet_has(r.content, version)
			continue
		body = r.text
		if label in ("client get_count", "desk count"):
			seen = r.status_code == 200 and bool(r.json().get("message"))
		elif label == "desk group count":
			seen = r.status_code == 200 and bool(r.json().get("message"))
		elif label == "search":
			seen = r.status_code == 200 and version in body
		elif label in ("rest one", "rest v2 one", "client get", "desk form", "desk preview", "print"):
			seen = r.status_code == 200
		elif label in ("document form", "document info", "document info, sent document", "timeline"):
			seen = r.status_code == 200 and version in body
		else:
			seen = version in body if r.status_code == 200 else False
		out[label] = seen
		if not seen:
			assert str(NEW) not in digits(body) and str(OLD) not in digits(body), (sess.user, label, body[:300])
	return out


def _sheet_has(content, text):
	import io
	import zipfile

	z = zipfile.ZipFile(io.BytesIO(content))
	return any(text.encode() in z.read(n) for n in z.namelist())


def open_ways(sess, key, docs):
	return sorted(k for k, seen in channels(sess, *docs[key]).items() if seen)


# --------------------------------------------------------------------------- refused

@pytest.mark.parametrize("key", BIZ)
@pytest.mark.parametrize("who", ["sysadmin", "sysadmin2"])
def test_a_system_administrator_gets_no_history_of_business_documents(s, docs, who, key):
	dt, name, _ = docs[key]
	denied(s[who].get, dt, name)  # the document itself is refused ...
	assert open_ways(s[who], key, docs) == []  # ... and so is its history


@pytest.mark.parametrize("who,key", [("chief", "salary"), ("ws", "salary"), ("ws", "payment"), ("ws", "invoice"), ("ws", "journal")])
def test_unlimited_business_roles_get_only_the_history_of_their_documents(free, docs, who, key):
	denied(free[who].get, *docs[key][:2])
	assert open_ways(free[who], key, docs) == []


@pytest.mark.parametrize("who", ["chief", "cfo", "auditor", "accountant", "ws", "coadmin"])
def test_another_company_stays_closed(s, docs, who):
	"""The identifiers of company 2 in the hands of company 1."""
	denied(s[who].get, *docs["invoice2"][:2])
	assert open_ways(s[who], "invoice2", docs) == []


@pytest.mark.parametrize("key", ["salary", "payment", "invoice", "journal", "request"])
def test_the_auditor_of_another_company_gets_nothing(s, docs, key):
	assert open_ways(s["auditor_tb2"], key, docs) == []


def test_nobody_without_a_login_gets_history(docs):
	guest = Frappe(user=None)
	for key in ("salary", "payment"):
		assert open_ways(guest, key, docs) == []


def test_parameters_do_not_open_the_history(s, docs):
	"""Names of internal switches and other identities sent by the client."""
	dt, name, version = docs["salary"]
	sess, f = s["sysadmin"], [["docname", "=", name]]
	for extra in ({"ignore_permissions": 1}, {"ignore_permissions": "true"}, {"user": "Administrator"}, {"run_as": "Administrator"},
	              {"flags": {"ignore_permissions": 1}}, {"parent": dt}, {"parent_doctype": dt}, {"strict": 0}, {"debug": 1},
	              {"group_by": "name"}, {"with_childnames": 1}, {"as_dict": 0}, {"distinct": 1}):
		for call in (lambda: form(sess, "frappe.client.get_list", doctype=VERSION, filters=f, fields=["name", "data"], **extra),
		             lambda: form(sess, "frappe.desk.reportview.get", doctype=VERSION, filters=f, fields=["name", "data"], **extra),
		             lambda: form(sess, "frappe.client.get", doctype=VERSION, name=version, **extra)):
			r = call()
			assert version not in r.text.replace(json.dumps(version), "") or r.status_code != 200, (extra, r.text[:300])
			assert str(NEW) not in digits(r.text), (extra, r.text[:300])
	for doctype in ("version", "VERSION", "Version ", "`tabVersion`"):
		r = form(sess, "frappe.client.get_list", doctype=doctype, filters=f, fields=["name", "data"])
		assert str(NEW) not in digits(r.text) and not (r.status_code == 200 and r.json().get("message")), (doctype, r.text[:200])
	for fields in (["count(name) as n"], [{"COUNT": "name", "as": "n"}], ["max(data) as n"], ["(select data from tabVersion limit 1) as n"]):
		r = form(sess, "frappe.client.get_list", doctype=VERSION, filters=f, fields=fields)
		assert str(NEW) not in digits(r.text), (fields, r.text[:200])
		if r.status_code == 200:
			assert not any(x.get("n") for x in r.json().get("message") or []), (fields, r.text[:200])


def test_amounts_cannot_be_guessed_with_a_filter(s, docs):
	"""A counter that answers "is there a history row with this text" would give the amount away."""
	name = docs["salary"][1]
	for text in ("%base%", "%8%", "%"):
		f = [["docname", "=", name], ["data", "like", text]]
		assert s["sysadmin"].call("frappe.client.get_count", doctype=VERSION, filters=f) == 0
		assert s["sysadmin"].get_list(VERSION, f) == []


def test_version_tools_dashboards_and_comparison(s, free, docs):
	dt, name, version = docs["salary"]
	for sess in (s["sysadmin"], free["chief"], s["auditor_tb2"]):
		r = form(sess, "frappe.utils.diff.get_version_diff", from_version=version, to_version=version, fieldname="base")
		assert str(NEW) not in digits(r.text)
		if r.status_code == 200:
			assert r.json()["message"] == ["Values not available for diff"]
		chart = {"doctype": "Dashboard Chart", "name": "x", "chart_name": "x", "chart_type": "Group By", "document_type": VERSION,
		         "group_by_type": "Count", "group_by_based_on": "docname", "number_of_groups": 0, "filters_json": json.dumps([[VERSION, "docname", "=", name]])}
		r = form(sess, "frappe.desk.doctype.dashboard_chart.dashboard_chart.get", chart=chart, no_cache=1)
		assert r.status_code != 200 or name not in json.dumps(r.json().get("message")), r.text[:300]
		card = {"doctype": "Number Card", "name": "x", "label": "x", "document_type": VERSION, "function": "Count", "type": "Document Type"}
		r = form(sess, "frappe.desk.doctype.number_card.number_card.get_result", doc=card, filters=[[VERSION, "docname", "=", name]])
		assert r.status_code != 200 or not r.json().get("message"), r.text[:300]
		# "Audit Trail" compares a document with the one it amends
		r = form(sess, "run_doc_method", docs={"doctype": "Audit Trail", "doctype_name": dt, "document": name}, method="compare_document")
		assert r.status_code == 403 and str(NEW) not in digits(r.text), r.text[:300]
		# the only report that reads the history itself
		r = form(sess, "frappe.desk.query_report.run", report_name="Calculated Discount Mismatch", filters={})
		assert r.status_code == 403, r.text[:300]


@pytest.mark.parametrize("doctype", ["Deleted Document", "Comment", "Activity Log", "Access Log", "View Log", "Milestone", "Email Queue",
                                     "Error Log", "Prepared Report", "Data Import", LOG, REQ])
def test_no_other_log_is_open_to_a_system_administrator(s, docs, doctype):
	"""What a deleted, mailed, exported or approved document leaves behind."""
	r = web(s["sysadmin"], f"api/resource/{doctype}", limit_page_length=5)
	assert r.status_code == 403 or r.json()["data"] == [], r.text[:300]


# --------------------------------------------------------------------------- the approval log has the same rule

@pytest.fixture(scope="module")
def entry(admin, docs):
	request_name = docs["request"][1]
	return one(admin, LOG, [["request", "=", request_name]]), admin.get(REQ, request_name)["reference_name"]


def test_the_approval_log_follows_the_document_without_a_company_limit(free, s, entry):
	log, invoice = entry
	for sess in (free["ws"],):  # reads the log, but no purchase invoices
		assert sess.get_list(LOG, [["reference_name", "=", invoice]]) == []
		denied(sess.get, LOG, log)
		assert sess.call("frappe.client.get_count", doctype=LOG, filters=[["reference_name", "=", invoice]]) == 0
	for sess in (free["chief"], free["cfo"], free["auditor"], s["chief"], s["accountant"]):
		assert sess.get(LOG, log) and sess.get_list(LOG, [["reference_name", "=", invoice]])


@pytest.mark.parametrize("who", ["ws", "wm", "sales", "api", "accountant", "coadmin"])
def test_an_approval_request_does_not_tell_the_amount_of_a_closed_document(s, free, docs, salary_request, who):
	"""G53: the request for a salary carries the salary. Its list was open to every business role."""
	dt, name, _ = docs["salary"]
	people = [s[who], *([free["ws"], free["chief"]] if who == "ws" else [])]
	for sess in people:
		denied(sess.get, dt, name)
		for doctype, row in ((REQ, salary_request), (LOG, None)):
			f = [["reference_name", "=", name]]
			assert sess.get_list(doctype, f) == [], (sess.user, doctype)
			assert sess.call("frappe.client.get_count", doctype=doctype, filters=f) == 0
			for r in (form(sess, "frappe.desk.reportview.get", doctype=doctype, fields=["*"], filters=f),
			          form(sess, "frappe.client.get_value", doctype=doctype, filters=f, fieldname=["name", "reference_name"])):
				assert r.status_code != 200 or not r.json().get("message"), r.text[:300]
		denied(sess.get, REQ, salary_request)
		for path in (f"api/v2/document/{REQ}/{salary_request}", ):
			r = web(sess, path)
			assert r.status_code == 403 and str(NEW) not in digits(r.text)
		r = form(sess, "frappe.desk.form.load.getdoc", doctype=REQ, name=salary_request)
		assert r.status_code == 403 and str(NEW) not in digits(r.text)
		assert form(sess, "twob_core.approvals.engine.get_status", doctype=dt, name=name).status_code == 403
		assert salary_request not in {r["request"] for r in sess.call("twob_core.approvals.engine.get_my_pending_approvals")}


def test_requests_stay_visible_to_the_people_of_the_document(s, free, docs, salary_request):
	for sess in (s["hrm"], s["hrm2"], s["cfo"], s["auditor"], free["cfo"], free["auditor"]):
		assert sess.get(REQ, salary_request)["amount"] == NEW
		assert sess.get_list(REQ, [["name", "=", salary_request]]) and sess.get_list(LOG, [["request", "=", salary_request]])
	assert salary_request in {r["request"] for r in s["hrm2"].call("twob_core.approvals.engine.get_my_pending_approvals")}
	for who in ("accountant", "chief", "procurement", "director"):  # an invoice is open to them
		assert s[who].get(REQ, docs["request"][1])["amount"] == 50_000_000


# --------------------------------------------------------------------------- allowed

READERS = ["rest list", "rest one", "rest v2 list", "rest v2 one", "client get", "client get_list", "client get_value", "client get_count",
           "desk list", "desk count", "desk form", "document form", "document info", "timeline", "version query", "print"]


@pytest.mark.parametrize("who,key", [("chief", "payment"), ("chief", "invoice"), ("chief", "journal"), ("chief", "request"),
                                     ("cfo", "salary"), ("cfo", "payment"), ("auditor", "salary"), ("auditor", "journal")])
def test_authorised_readers_keep_the_history(s, free, docs, who, key):
	"""With and without a company limit. This also proves that the ways above really show a history."""
	for sess in (s[who], free[who]):
		seen = channels(sess, *docs[key])
		missing = [c for c in READERS if not seen[c]]
		# an approval request keeps no history in its own form unless Frappe tracks it
		assert not missing, (sess.user, missing)
	r = web(s[who], f"api/resource/Version/{docs[key][2]}")
	if key != "request":
		assert str(NEW) in digits(r.text) and str(OLD) in digits(r.text)


def test_export_works_for_the_auditor_in_the_own_scope(s, free, docs):
	for sess, theirs in ((s["auditor"], False), (free["auditor"], True)):
		seen = channels(sess, *docs["payment"])
		assert seen["csv export"] and seen["excel export"]
		assert channels(sess, *docs["invoice2"])["csv export"] is theirs
		r = form(sess, "frappe.desk.reportview.export_query", doctype=VERSION, fields=["name", "docname"], filters=[], title=VERSION, file_format_type="CSV")
		assert r.status_code == 200 and docs["payment"][1] in r.text and (docs["invoice2"][1] in r.text) is theirs


def test_staff_see_the_history_in_the_form_of_their_own_document(s, docs):
	"""No right on Version itself, but the timeline of a readable document stays."""
	dt, name, version = docs["payment"]
	for method in ("frappe.desk.form.load.getdoc", "frappe.desk.form.activity.get_activity_timeline"):
		r = form(s["accountant"], method, doctype=dt, name=name)
		assert r.status_code == 200 and version in r.text and str(NEW) in digits(r.text)
	denied(s["accountant"].get, VERSION, version)


# --------------------------------------------------------------------------- the four technical types

@pytest.mark.parametrize("doctype", TECHNICAL)
def test_a_system_administrator_sees_the_history_of_the_four_technical_types(s, technical, doctype):
	row = technical[doctype]
	assert s["sysadmin"].get(VERSION, row)["ref_doctype"] == doctype
	assert s["sysadmin"].get_list(VERSION, [["name", "=", row]])
	assert form(s["sysadmin"], "frappe.desk.form.load.getdoc", doctype=VERSION, name=row).status_code == 200


@pytest.mark.parametrize("doctype", ["Accounts Settings", "TwoB Security Settings", "Print Settings"])
def test_the_exception_holds_exactly_these_four_types(s, technical, doctype):
	row, sess = technical[doctype], s["sysadmin"]
	try:
		sess.get(doctype, doctype)
		readable = True
	except FrappeError:
		readable = False
	assert bool(sess.get_list(VERSION, [["name", "=", row]])) is readable
	if not readable:
		denied(sess.get, VERSION, row)
	assert doctype == "TwoB Security Settings" or not readable  # the test must meet a closed type


@pytest.mark.parametrize("doctype", TECHNICAL)
def test_the_exception_is_for_system_administrators_only(s, free, technical, doctype):
	row = technical[doctype]
	for sess in (free["chief"], free["cfo"], free["auditor"], s["chief"], s["auditor"]):
		assert sess.get_list(VERSION, [["name", "=", row]]) == [], sess.user
		denied(sess.get, VERSION, row)


def test_the_exception_opens_no_document_and_no_second_type(admin, s, docs, technical):
	sess = s["sysadmin"]
	# only readable documents and the four types are left in the complete list
	types = {r["ref_doctype"] for r in sess.get_list(VERSION, [], ["ref_doctype"])}
	assert set(TECHNICAL) <= types and not types & {*DOCTYPE.values(), "Sales Invoice", "Salary Slip", "Payroll Entry", "Asset", "Stock Entry"}
	# a wider filter next to an allowed type brings nothing
	f = [["ref_doctype", "in", ["Workflow", *DOCTYPE.values()]]]
	assert {r["ref_doctype"] for r in sess.get_list(VERSION, f, ["ref_doctype"])} == {"Workflow"}
	# the document itself stays closed where the role has no right, and history rows cannot be written
	for dt in ("Custom Field", "Workflow"):
		r = web(sess, f"api/resource/{dt}", limit_page_length=1)
		assert r.status_code == 403 or sess.get_list(dt) is not None
	row = {"doctype": VERSION, "ref_doctype": "Workflow", "docname": docs["salary"][1], "data": "{}"}
	denied(sess.insert, row)
	denied(sess.update, VERSION, docs["salary"][2], {"ref_doctype": "Workflow"})
	denied(sess.update, VERSION, technical["Workflow"], {"docname": docs["salary"][1]})
	assert admin.get(VERSION, docs["salary"][2])["ref_doctype"] == "Salary Structure Assignment"


# --------------------------------------------------------------------------- many at once

def test_parallel_requests_do_not_mix_readers(s, free, docs):
	"""Allowed and refused readers at the same moment on the same workers: no answer crosses over."""
	dt, name, version = docs["payment"]
	people = [(s["chief"], True), (s["sysadmin"], False), (free["auditor"], True), (s["auditor_tb2"], False), (free["ws"], False), (free["cfo"], True)]

	def ask(i):
		sess, allowed = people[i % len(people)]
		c = requests.Session()  # an own connection, the same login
		c.headers.update(sess.s.headers)
		c.cookies.update(sess.s.cookies)
		if i % 4 < 2:
			r = c.get(f"{sess.base}/api/resource/Version/{version}")
			seen = r.status_code == 200
		else:
			r = c.get(f"{sess.base}/api/resource/Version", params={"filters": json.dumps([["docname", "=", name]]), "fields": '["name","data"]'})
			seen = version in r.text
		return sess.user, allowed, seen, r.status_code, (str(NEW) in digits(r.text))

	with concurrent.futures.ThreadPoolExecutor(16) as pool:
		answers = list(pool.map(ask, range(240)))
	assert all(a[3] in (200, 403) for a in answers), {a[3] for a in answers}
	wrong = [a for a in answers if not a[1] == a[2] == a[4]]
	assert not wrong, wrong[:5]


# --------------------------------------------------------------------------- a name used twice

@pytest.mark.parametrize("asked", [False, True])
def test_a_number_is_not_given_to_a_second_document(admin, s, setup, asked):
	"""Frappe gives the number of a deleted last draft to the next document, also in another company,
	and the approval log would pass on with it. The draft cannot be deleted, so this does not happen."""
	pe = payment(s["accountant"], setup, 200_000_000)
	if asked:
		r = request(s["accountant"], "Payment Entry", pe)
		s["chief"].call("twob_core.approvals.engine.reject", request=r["request"], reason="G43 test")
	for sess in (s["accountant"], s["chief"], s["sysadmin"], admin):
		with pytest.raises(FrappeError):
			sess.call("frappe.client.delete", doctype="Payment Entry", name=pe)
	assert admin.exists("Payment Entry", [["name", "=", pe]])
	assert payment(s["accountant_tb2"], setup, 1_000, company=COMPANY2, cash=setup["cash2"]) != pe
