"""History rows for the G43 tests (bench execute; dev/test sites only).

The contents of a row are written directly: the test is about who may read it, and some of these
settings are changed only by reviewed code or by two persons."""

import json

import frappe


def create(rows, data=None):
	"""rows: [(doctype, name or None)]; returns the names of the new rows in the same order."""
	out = []
	for doctype, name in rows:
		name = name or (doctype if frappe.get_meta(doctype).issingle else frappe.get_all(doctype, pluck="name", limit=1)[0])
		v = frappe.get_doc({"doctype": "Version", "ref_doctype": doctype, "docname": name,
		                    "data": json.dumps(data or {"changed": [["g43_marker", "before", "after"]]})})
		out.append(v.insert(ignore_permissions=True).name)
	frappe.db.commit()
	print(json.dumps(out))
	return out
