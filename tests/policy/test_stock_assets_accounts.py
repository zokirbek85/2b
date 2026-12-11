"""Policy sections 1 (chart of accounts), 3 (stock staff) and 4 (fixed assets)."""
from policy_lib import (ABBR, COMPANY, approve, denied, docstatus, gl, journal, logs, request, status, uniq)

APPROVAL = "ApprovalRequiredError"


# --------------------------------------------------------------------------- stock

def receipt(sess, setup, qty=10, wh=None):
	return sess.insert({"doctype": "Purchase Receipt", "company": COMPANY, "supplier": "C3 Supplier",
	                    "posting_date": "2026-12-10", "set_posting_time": 1, "set_warehouse": wh or setup["stores"],
	                    "items": [{"item_code": "P-STOCK", "qty": qty, "rate": 10000, "warehouse": wh or setup["stores"]}]})["name"]


def stock_entry(sess, purpose, setup, s_wh=None, t_wh=None, qty=1):
	row = {"item_code": "P-STOCK", "qty": qty, "basic_rate": 10000}
	if s_wh:
		row["s_warehouse"] = s_wh
	if t_wh:
		row["t_warehouse"] = t_wh
	return sess.insert({"doctype": "Stock Entry", "stock_entry_type": purpose, "company": COMPANY,
	                    "posting_date": "2026-12-10", "set_posting_time": 1, "items": [row]})["name"]


def test_warehouse_staff_posts_normal_receipt_and_perpetual_gl_is_created(admin, s, setup):
	pr = receipt(s["ws"], setup)
	s["ws"].submit("Purchase Receipt", pr)
	assert docstatus(admin, "Purchase Receipt", pr) == 1
	assert gl(admin, pr)  # perpetual inventory entries are made by the system, not the user
	denied(s["ws"].get_list, "GL Entry", [["voucher_no", "=", pr]])  # staff cannot read the ledger


def test_warehouse_staff_transfer_within_assigned_warehouses(admin, s, setup):
	se = stock_entry(s["ws"], "Material Transfer", setup, s_wh=setup["stores"], t_wh=setup["wip"])
	s["ws"].submit("Stock Entry", se)
	assert docstatus(admin, "Stock Entry", se) == 1


def test_warehouse_staff_blocked_outside_assigned_warehouses(admin, s, setup):
	denied(stock_entry, s["ws"], "Material Transfer", setup, s_wh=setup["stores"], t_wh=setup["fg"])
	denied(receipt, s["ws"], setup, wh=setup["fg"])
	denied(receipt, s["ws_nowh"], setup)  # no warehouse assigned at all


def test_warehouse_staff_blocked_from_write_off_operation(admin, s, setup):
	denied(stock_entry, s["ws"], "Material Issue", setup, s_wh=setup["stores"])


def test_warehouse_staff_has_no_gl_rights_and_cannot_cancel(admin, s, setup):
	denied(journal, s["ws"], setup)
	pr = receipt(s["ws"], setup, qty=1)
	s["ws"].submit("Purchase Receipt", pr)
	denied(s["ws"].call, "frappe.client.cancel", doctype="Purchase Receipt", name=pr)


def test_stock_write_off_requires_another_managers_approval(admin, s, setup):
	se = stock_entry(s["wm"], "Material Issue", setup, s_wh=setup["stores"])
	denied(s["wm"].submit, "Stock Entry", se, exc=APPROVAL)
	r = request(s["wm"], "Stock Entry", se)
	denied(approve, s["wm"], r["request"])  # own request
	approve(s["wm2"], r["request"])
	assert docstatus(admin, "Stock Entry", se) == 1 and gl(admin, se)


def test_inventory_difference_requires_warehouse_manager_then_chief(admin, s, setup):
	adj = admin.get_list("Account", [["company", "=", COMPANY], ["account_type", "=", "Stock Adjustment"], ["is_group", "=", 0]], limit=1)[0]["name"]
	sr = s["wm"].insert({"doctype": "Stock Reconciliation", "company": COMPANY, "purpose": "Stock Reconciliation",
	                     "posting_date": "2026-12-10", "set_posting_time": 1, "expense_account": adj, "cost_center": setup["cc"],
	                     "items": [{"item_code": "P-STOCK", "warehouse": setup["stores"], "qty": 3, "valuation_rate": 10000}]})["name"]
	denied(s["wm"].submit, "Stock Reconciliation", sr, exc=APPROVAL)
	r = request(s["wm"], "Stock Reconciliation", sr)
	assert r["levels"] == 2
	approve(s["wm2"], r["request"])
	denied(s["wm"].submit, "Stock Reconciliation", sr, exc=APPROVAL)
	approve(s["chief"], r["request"])
	assert docstatus(admin, "Stock Reconciliation", sr) == 1


# --------------------------------------------------------------------------- fixed assets

def new_asset(sess, setup, amount=30_000_000):
	return sess.insert({"doctype": "Asset", "company": COMPANY, "item_code": "P-ASSET", "asset_name": uniq("Lathe"),
	                    "asset_category": "P Equipment", "location": "HQ", "is_existing_asset": 1,
	                    "purchase_date": "2026-06-01", "available_for_use_date": "2026-06-01",
	                    "net_purchase_amount": amount,
	                    "calculate_depreciation": 0, "cost_center": setup["cc"]})["name"]


def test_asset_acquisition_requires_director_approval(admin, s, setup):
	a = new_asset(s["accountant"], setup)
	denied(s["chief"].submit, "Asset", a, exc=APPROVAL)
	r = request(s["accountant"], "Asset", a)
	denied(approve, s["chief"], r["request"])  # level is Director
	approve(s["director"], r["request"])
	assert docstatus(admin, "Asset", a) == 1


def test_manager_can_initiate_but_not_touch_ledger(admin, s, setup):
	a = new_asset(s["director"], setup)  # managers initiate asset decisions
	denied(journal, s["director"], setup)
	denied(s["director"].update, "Asset", a, {"net_purchase_amount": 1})  # but do not maintain records
	g = admin.get_list("GL Entry", [["company", "=", COMPANY]], ["name"], limit=1)[0]["name"]
	denied(s["director"].update, "GL Entry", g, {"debit": 1})


def test_asset_disposal_requires_approval_at_every_entry_point(admin, s, setup):
	a = new_asset(s["accountant"], setup)
	approve(s["director"], request(s["accountant"], "Asset", a)["request"])
	scrap = "erpnext.assets.doctype.asset.depreciation.scrap_asset"
	for who in (s["chief"], admin):  # chief has Asset write + JE submit, the ERPNext checks for scrapping
		denied(who.call, scrap, asset_name=a, exc=APPROVAL)
	assert admin.get("Asset", a)["status"] != "Scrapped"
	r = request(s["accountant"], "Asset", a, purpose="Dispose")
	assert r["levels"] == 2
	approve(s["chief"], r["request"])
	denied(s["chief"].call, scrap, asset_name=a, exc=APPROVAL)  # pending
	res = approve(s["director"], r["request"])
	assert res["posted"] is True
	asset = admin.get("Asset", a)
	assert asset["status"] == "Scrapped" and asset["journal_entry_for_scrap"]
	assert docstatus(admin, "Journal Entry", asset["journal_entry_for_scrap"]) == 1
	assert "System Posting" in logs(admin, "Journal Entry", asset["journal_entry_for_scrap"])
	assert logs(admin, "Asset", a)[-1] == "Posted"
	# the approval is single-use
	assert status(s["auditor"], "Asset", a)["requests"][0]["posted_on"]


# --------------------------------------------------------------------------- chart of accounts

def group_parent(admin, root="Expense"):
	return admin.get_list("Account", [["company", "=", COMPANY], ["is_group", "=", 1], ["root_type", "=", root],
	                                  ["parent_account", "is", "set"]], ["name"], limit=1)[0]["name"]


def new_account(sess, admin, is_group=0, **kw):
	return sess.insert({"doctype": "Account", "account_name": uniq("P Acc"), "company": COMPANY,
	                    "parent_account": group_parent(admin), "is_group": is_group, **kw})["name"]


def test_accountant_creates_and_edits_leaf_accounts(admin, s, setup):
	a = new_account(s["accountant"], admin)
	s["accountant"].update("Account", a, {"account_name": a.split(" - ")[0] + " renamed"})
	versions = admin.get_list("Version", [["ref_doctype", "=", "Account"], ["docname", "=", a]], ["name"])
	assert versions, "account change must be in the audit log"


def test_structure_changes_need_chief_accountant(admin, s, setup):
	denied(new_account, s["accountant"], admin, is_group=1)
	g = new_account(s["chief"], admin, is_group=1)
	leaf = new_account(s["accountant"], admin)
	denied(s["accountant"].update, "Account", leaf, {"parent_account": g})
	denied(s["accountant"].update, "Account", leaf, {"account_type": "Cost of Goods Sold"})
	denied(s["accountant"].update, "Account", leaf, {"twob_critical": 1})
	s["chief"].update("Account", leaf, {"parent_account": g, "twob_critical": 1})
	denied(s["accountant"].update, "Account", leaf, {"account_name": "x critical"})  # critical now
	denied(s["accountant"].call, "frappe.client.delete", doctype="Account", name=leaf)  # no delete right


def test_used_account_cannot_be_deleted_or_deactivated_with_balance(admin, s, setup):
	leaf = new_account(s["chief"], admin)
	je = journal(s["accountant"], {**setup, "expense": leaf})
	approve(s["chief"], request(s["accountant"], "Journal Entry", je)["request"])
	assert gl(admin, je)
	for who in (s["chief"], admin):
		denied(who.call, "frappe.client.delete", doctype="Account", name=leaf)
	e = denied(s["chief"].update, "Account", leaf, {"disabled": 1}, exc="ValidationError")
	assert "balance" in e.message
	unused = new_account(s["accountant"], admin)
	s["accountant"].update("Account", unused, {"disabled": 1})  # dependency check passes
	assert admin.get("Account", unused)["disabled"] == 1


def test_company_default_account_cannot_be_deactivated(admin, s, setup):
	cash = admin.get("Company", COMPANY).get("default_cash_account")
	assert cash
	e = denied(s["chief"].update, "Account", cash, {"disabled": 1})
	assert "default" in e.message.lower() or "balance" in e.message.lower()
