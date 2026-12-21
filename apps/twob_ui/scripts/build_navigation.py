"""Writes the 2B navigation files of twob_ui: one Frappe module per 2B module, each with its Sidebar
and Workspace, and the 2B Dock that lists them. Run after changing NAV, then migrate:

    python3 apps/twob_ui/scripts/build_navigation.py

Only existing doctypes and reports are linked. Frappe drops every link the reader may not open, on
the server, so the navigation follows the 2B rights; it grants none. What is not built yet is said on
each module page by twob_ui.js (STATUS there), never shown as a working button.
"""
import datetime
import json
import pathlib

APP = pathlib.Path(__file__).resolve().parents[1] / "twob_ui"
# Frappe loads a file again only when `modified` is newer than the stored record
STAMP = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S.000000")

# key, module, label, dock icon, sidebar icon, documents, reports
NAV = [
	("home", "TwoB UI", "Home", "system-monitor-soft", "house",
	 ["Purchase Invoice", "Sales Invoice", "Payment Entry", "Journal Entry"],
	 ["TwoB Ledger", "TwoB Pending Approvals"]),
	("buying", "TwoB Buying", "Buying", "shopping-cart-soft", "shopping-cart",
	 ["Purchase Invoice", "Supplier", "Purchase Order", "Purchase Receipt", "Item"],
	 ["TwoB Ledger"]),
	("selling", "TwoB Selling", "Selling", "storefront-soft", "store",
	 ["Sales Invoice", "Customer", "Sales Order", "Delivery Note"],
	 ["TwoB Ledger"]),
	("bank", "TwoB Bank", "Bank and Cash", "twob-wallet-soft", "wallet",
	 ["Payment Entry"],
	 ["TwoB Ledger"]),
	("stock", "TwoB Stock", "Stock", "shelf-rack-soft", "package",
	 ["Item", "Warehouse", "Stock Entry", "Purchase Receipt", "Delivery Note", "Stock Reconciliation"],
	 []),
	("manufacturing", "TwoB Manufacturing", "Manufacturing", "factory-soft", "factory",
	 [], []),
	("accounting", "TwoB Accounting", "Accounting", "calculator-soft", "calculator",
	 ["Journal Entry", "Account", "Cost Center"],
	 ["TwoB Trial Balance", "TwoB Account Card", "TwoB Correspondence Sheet", "TwoB Correspondence Entries", "TwoB Ledger"]),
	("assets", "TwoB Assets", "Fixed Assets", "asset-hand-soft", "landmark",
	 ["Asset", "Asset Category", "Asset Movement", "Asset Value Adjustment"],
	 []),
	("payroll", "TwoB Payroll", "Payroll", "twob-briefcase-soft", "briefcase",
	 ["Employee", "Salary Structure", "Salary Structure Assignment", "Payroll Entry", "Salary Slip"],
	 []),
	("taxes", "TwoB Taxes", "Taxes", "twob-percent-soft", "percent",
	 ["TwoB VAT Setup"],
	 []),
	("reports", "TwoB Reports", "Reports", "data-table-soft", "chart-column",
	 [],
	 ["TwoB Trial Balance", "TwoB Account Card", "TwoB Correspondence Sheet", "TwoB Ledger", "TwoB Pending Approvals"]),
	("approvals", "TwoB Approvals", "Approvals", "workflow-builder-soft", "circle-check",
	 ["TwoB Approval Request", "TwoB Approval Log", "TwoB Approval Rule"],
	 ["TwoB Pending Approvals"]),
	("company", "TwoB Company", "Company and Users", "users-soft", "users",
	 ["Company", "User", "User Permission", "TwoB Access Change"],
	 []),
	("settings", "TwoB Settings", "Settings", "sliders-soft", "settings",
	 ["TwoB Security Settings", "TwoB Accounting Framework", "TwoB Rule Set Version", "TwoB Framework Assignment",
	  "TwoB Chart Template", "TwoB Company Chart", "TwoB Mail Change"],
	 []),
]


def scrub(s):
	return s.lower().replace(" ", "_").replace("-", "_")


def base(doctype, name):
	return {"creation": STAMP, "docstatus": 0, "doctype": doctype, "idx": 0, "modified": STAMP,
	        "modified_by": "Administrator", "name": name, "owner": "Administrator"}


# Reports of twob_uz that open under Accounting; without the claim Frappe shows the technical menu of their module.
OWNED = {"accounting": {"TwoB Trial Balance", "TwoB Account Card", "TwoB Correspondence Sheet", "TwoB Correspondence Entries"}}


def item(label, link_type, link_to, icon="", typ="Link", child=0, owned=0):
	return {"added": 0, "child": child, "collapsible": 1, "hidden": 0, "icon": icon, "indent": 0, "is_default_module": owned,
	        "keep_closed": 0, "label": label, "link_to": link_to, "link_type": link_type, "open_in_new_tab": 0,
	        "show_arrow": 0, "type": typ}


def write(path, data):
	path.parent.mkdir(parents=True, exist_ok=True)
	(path.parent / "__init__.py").touch()
	path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")


def main():
	modules = []
	dock = []
	for key, module, label, dock_icon, icon, docs, reports in NAV:
		modules.append(module)
		mod_dir = APP / scrub(module)
		mod_dir.mkdir(exist_ok=True)
		(mod_dir / "__init__.py").touch()
		name = f"TwoB {label}" if key != "home" else "TwoB Home"
		ws_name = name

		items = []
		if key == "home":
			items.append(item("Home", "Page", "twob-home", "house"))
		else:
			items.append(item("Home", "Workspace", ws_name, "house"))
		items += [item(d, "DocType", d) for d in docs]
		if reports:
			items.append(item("Reports", "DocType", None, typ="Section Break"))
			items += [item(r, "Report", r, child=1, owned=int(r in OWNED.get(key, ()))) for r in reports]
		sidebar = {**base("Sidebar", name), "app": "twob_ui", "header_icon": icon, "module": module, "sequence_id": 0.0,
		           "standard": 1, "title": label, "items": items}
		write(mod_dir / "sidebar" / scrub(name) / f"{scrub(name)}.json", sidebar)

		if key != "home":
			content = [{"id": f"{key}hdr0001", "type": "header", "data": {"text": f'<span class="h4"><b>{label}</b></span>', "col": 12}}]
			shortcuts = []
			for i, d in enumerate(docs):
				shortcuts.append({"color": "Grey", "doc_view": "List", "label": d, "link_to": d, "type": "DocType"})
				content.append({"id": f"{key}sc{i:05d}", "type": "shortcut", "data": {"shortcut_name": d, "col": 3}})
			for i, r in enumerate(reports):
				shortcuts.append({"color": "Blue", "label": r, "link_to": r, "type": "Report", "doc_view": ""})
				content.append({"id": f"{key}rp{i:05d}", "type": "shortcut", "data": {"shortcut_name": r, "col": 3}})
			ws = {**base("Workspace", ws_name), "app": "twob_ui", "charts": [], "content": json.dumps(content),
			      "custom_blocks": [], "for_user": "", "hide_custom": 1, "icon": icon, "is_hidden": 0, "label": ws_name,
			      "links": [], "module": module, "number_cards": [], "parent_page": "", "public": 1, "quick_lists": [],
			      "restrict_to_domain": "", "roles": [], "sequence_id": float(len(dock)), "shortcuts": shortcuts,
			      "standard": 1, "title": label, "type": "Workspace"}
			write(mod_dir / "workspace" / scrub(ws_name) / f"{scrub(ws_name)}.json", ws)
		dock.append({"added": 0, "hidden": 0, "icon": dock_icon, "link_to": name, "link_type": "Sidebar", "title": label})

	(APP / "modules.txt").write_text("\n".join(modules) + "\n")
	write(APP / "dock" / "twob_ui" / "twob_ui.json", {**base("Dock", "twob_ui"), "app": "twob_ui", "items": dock,
	                                                   "standard": 1, "user": ""})
	print("modules", len(modules))


if __name__ == "__main__":
	main()
