"""G55: an entry of the audit trail never changes, also when its document is renamed, merged or restored.

Every test compares all columns of the entries that existed before with the same entries afterwards.
Paths that HTTP does not reach are in twob_core/tests/test_audit_immutability.py.
"""
import concurrent.futures
import json

import pytest

from frappe_client import FrappeError
from live import in_backend
from policy_lib import COMPANY, denied, one, purchase_invoice, request, uniq

LOG, RENAME = "TwoB Approval Log", "frappe.client.rename_doc"


def entries(doctype=None, *names):
	"""name -> all columns, straight from the table"""
	where = f"where reference_doctype = '{doctype}' and reference_name in ({', '.join(repr(n) for n in names)})" if doctype else ""
	return json.loads(in_backend(f"""
print(json.dumps({{r["name"]: r for r in frappe.db.sql({f"select * from `tab{LOG}` {where}"!r}, as_dict=True)}}, default=str))
""").splitlines()[-1])


def chain():
	return json.loads(in_backend("from twob_core.audit import verify_chain\nprint(json.dumps(verify_chain()))").splitlines()[-1])


def party(admin, doctype, n=1):
	"""A supplier or customer with n + 1 entries: every write of Administrator is recorded."""
	doc = {"doctype": doctype, f"{doctype.lower()}_name": uniq("G55")}
	if doctype == "Customer":
		doc.update(customer_group=one(admin, "Customer Group", [["is_group", "=", 0]]), territory=one(admin, "Territory", [["is_group", "=", 0]]))
	else:
		doc["supplier_group"] = one(admin, "Supplier Group", [["is_group", "=", 0]])
	name = admin.insert(doc)["name"]
	for i in range(n):
		admin.update(doctype, name, {"website": f"https://{i}.test"})
	assert len(entries(doctype, name)) == n + 1
	return name


@pytest.fixture
def unchanged():
	"""The whole trail before and after the test: nothing changed, nothing gone, chain intact."""
	before, ok = entries(), chain()
	yield before
	after = entries()
	assert {k: after.get(k) for k in before} == before
	assert chain()["ok"] == ok["ok"], chain()


@pytest.mark.parametrize(("who", "doctype"), [("chief", "Supplier"), ("chief", "Customer"), ("admin", "Supplier")])
def test_renaming_keeps_the_old_entries(admin, s, unchanged, who, doctype):
	"""Several entries of one document, three renamings, also through the function of the form."""
	sess = admin if who == "admin" else s[who]
	first = party(admin, doctype, 3)
	before = entries(doctype, first)
	a, b, c = uniq("G55-A"), uniq("G55-B"), uniq("G55-C")
	sess.call(RENAME, doctype=doctype, old_name=first, new_name=a)
	sess.call("frappe.model.rename_doc.update_document_title", doctype=doctype, docname=a, name=b)
	sess.call(RENAME, doctype=doctype, old_name=b, new_name=c)
	assert admin.exists(doctype, [["name", "=", c]]) and not admin.exists(doctype, [["name", "=", first]])
	assert entries(doctype, first) == before
	for old, new in ((first, a), (a, b), (b, c)):
		events = [e for e in entries(doctype, new).values() if e["action"] == "Renamed"]
		assert [(e["comment"], e["user"]) for e in events] == [(old, sess.user)]


def test_a_change_after_renaming_is_a_new_entry_under_the_new_name(admin, unchanged):
	old, new = party(admin, "Supplier"), uniq("G55-N")
	before = entries("Supplier", old)
	admin.call(RENAME, doctype="Supplier", old_name=old, new_name=new)
	known = set(entries("Supplier", new))
	admin.update("Supplier", new, {"website": "https://new.test"})
	added = [e for k, e in entries("Supplier", new).items() if k not in known]
	assert [e["action"] for e in added] == ["Administrator Action"] and entries("Supplier", old) == before


def test_merge_and_restore_keep_the_old_entries(admin, unchanged):
	gone, stays = party(admin, "Supplier", 2), party(admin, "Supplier")
	before = entries("Supplier", gone, stays)
	admin.call(RENAME, doctype="Supplier", old_name=gone, new_name=stays, merge=True)  # a merge deletes: no business role may
	assert not admin.exists("Supplier", [["name", "=", gone]])
	now = entries("Supplier", gone, stays)
	assert {k: now[k] for k in before} == before
	assert [(e["action"], e["comment"]) for k, e in now.items() if k not in before and e["reference_name"] == stays] == [("Merged", gone)]
	deleted = one(admin, "Deleted Document", [["deleted_doctype", "=", "Supplier"], ["deleted_name", "=", gone]])
	admin.call("frappe.core.doctype.deleted_document.deleted_document.restore", name=deleted)
	assert admin.exists("Supplier", [["name", "=", gone]])
	now = entries("Supplier", gone, stays)
	assert {k: now[k] for k in before} == before


def test_the_history_stays_readable_after_renaming(admin, s):
	"""Whoever may read the document sees its entries under the old name; others see none of them."""
	old, new = party(admin, "Supplier", 2), uniq("G55-R")
	seen = {k: set(r["name"] for r in s[k].get_list(LOG, [["reference_name", "=", old]])) for k in ("auditor", "chief") if _reads_log(s[k])}
	assert seen and all(len(v) == 3 for v in seen.values()), seen
	s["chief"].call(RENAME, doctype="Supplier", old_name=old, new_name=new)
	for k, before in seen.items():
		assert {r["name"] for r in s[k].get_list(LOG, [["reference_name", "=", old]])} == before
		assert all(s[k].get(LOG, n)["reference_name"] == old for n in before)
		assert len(s[k].get_list(LOG, [["reference_name", "=", new], ["action", "=", "Renamed"]])) == 1


def _reads_log(sess):
	try:
		return bool(sess.get_list(LOG, limit=1) is not None)
	except FrappeError:
		return False


def test_nobody_edits_or_deletes_an_entry_over_the_api(admin, s, unchanged):
	"""Administrator, Chief Accountant, System Administrator and auditor through every usual way in."""
	pi = purchase_invoice(s["accountant"], 50_000_000, company=COMPANY)
	request(s["accountant"], "Purchase Invoice", pi)
	name, entry = next(iter(entries("Purchase Invoice", pi).items()))
	for sess in (admin, s["chief"], s["sysadmin"], s["auditor"]):
		changed = {**entry, "doctype": LOG, "comment": "edited"}
		denied(sess.update, LOG, name, {"comment": "edited"})
		denied(sess.call, "frappe.client.set_value", doctype=LOG, name=name, fieldname="reference_name", value="x")
		denied(sess.call, "frappe.client.save", doc=changed)
		denied(sess.call, "frappe.desk.form.save.savedocs", doc=json.dumps(changed), action="Save")
		denied(sess.call, "frappe.client.delete", doctype=LOG, name=name)
		denied(sess.call, RENAME, doctype=LOG, old_name=name, new_name="APL-2020-000001")
		assert sess.s.delete(f"{sess.base}/api/resource/{LOG}/{name}").status_code >= 400
		for method, args in (("frappe.desk.reportview.delete_items", {"doctype": LOG, "items": json.dumps([name])}),
		                     ("frappe.desk.doctype.bulk_update.bulk_update.submit_cancel_or_update_docs",
		                      {"doctype": LOG, "docnames": json.dumps([name]), "action": "update", "data": json.dumps({"comment": "edited"})}),
		                     ("frappe.desk.like.toggle_like", {"doctype": LOG, "name": name, "add": "Yes"}),
		                     ("frappe.desk.doctype.tag.tag.add_tag", {"tag": "g55", "dt": LOG, "dn": name})):
			sess.s.post(f"{sess.base}/api/method/{method}", data=args)  # some answer 200 with a list of failures
		assert entries("Purchase Invoice", pi)[name] == entry, sess.user


def test_a_document_with_history_is_still_not_deleted(admin, s, unchanged):
	old, new = party(admin, "Supplier"), uniq("G55-D")
	denied(admin.call, "frappe.client.delete", doctype="Supplier", name=old, exc="LinkExistsError")
	s["chief"].call(RENAME, doctype="Supplier", old_name=old, new_name=new)
	denied(admin.call, "frappe.client.delete", doctype="Supplier", name=new, exc="LinkExistsError")


def test_parallel_renaming_and_audit_events(admin, s, unchanged):
	"""Renamings while approvals write entries at the same time. The renamings follow each other: two renamings
	of the same document type at once can block each other inside Frappe, without the trail
	(evidence/sprint-1.3/g55-parallel-renaming-deadlock.txt)."""
	names = [party(admin, "Supplier") for _ in range(6)]
	before = entries("Supplier", *names)

	def renamings():
		for n in names:
			s["chief"].call(RENAME, doctype="Supplier", old_name=n, new_name=f"{n}-P")

	def invoice(_i):
		request(s["accountant"], "Purchase Invoice", purchase_invoice(s["accountant"], 50_000_000, company=COMPANY))

	with concurrent.futures.ThreadPoolExecutor(6) as pool:
		done = [pool.submit(renamings)] + [pool.submit(invoice, i) for i in range(10)]
		failed = [str(d.exception()) for d in done if d.exception()]
	assert not failed, failed
	assert entries("Supplier", *names) == before
	assert len([e for e in entries("Supplier", *[f"{n}-P" for n in names]).values() if e["action"] == "Renamed"]) == 6
