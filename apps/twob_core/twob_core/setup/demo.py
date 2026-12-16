"""Reference approval rules for one company. These are configuration data that an administrator
edits in Desk (TwoB Approval Rule). They are not hardcoded limits and are installed only on request:

    bench --site <site> execute twob_core.setup.demo.install_reference_rules --kwargs "{'company': '...'}"

Rules installed here are activated as a logged console bootstrap; every later change needs a
second person (dual control).

Amounts are in the company currency unless a rule names a currency.
"""

import frappe

from twob_core.dual_control import bootstrap_activate

CHIEF, CFO, DIR, ACC = "2B Chief Accountant", "2B Chief Financial Officer", "2B Director", "2B Accountant"
WM, SALES, HRM = "2B Warehouse Manager", "2B Sales Manager", "2B HR Manager"


def reference_rules(abbr: str):
	R = []

	def rule(name, dt, levels, **kw):
		R.append({"rule_name": f"{abbr} {name}", "document_type": dt,
		          "levels": [{"approver_role": r} for r in levels], **kw})

	# Outgoing payments: always
	rule("PE pay", "Payment Entry", [CHIEF], condition="doc.payment_type == 'Pay'")
	rule("PE pay large", "Payment Entry", [CHIEF, CFO], condition="doc.payment_type == 'Pay'", min_amount=50_000_000)
	# Manual journal entries: always, Chief Accountant or higher
	rule("JE manual", "Journal Entry", [CHIEF])
	rule("JE manual large", "Journal Entry", [CHIEF, CFO], min_amount=100_000_000)
	# Purchase invoices: by threshold, per currency
	rule("PI", "Purchase Invoice", [CHIEF], min_amount=10_000_000)
	rule("PI large", "Purchase Invoice", [CHIEF, DIR], min_amount=100_000_000)
	rule("PI USD", "Purchase Invoice", [CHIEF], currency_mode="Only documents in a specific currency", currency="USD",
	     min_amount=1_000)
	# Sales invoices: threshold + exceptional commercial conditions + asset sale
	rule("SI large", "Sales Invoice", [CFO], min_amount=200_000_000)
	rule("SI discount", "Sales Invoice", [SALES, CFO], priority=10,
	     condition="flt(doc.additional_discount_percentage) > 10 or any(flt(i.discount_percentage) > 10 for i in doc.items)")
	rule("SI asset sale", "Sales Invoice", [CHIEF, DIR], priority=20, condition="any(i.is_fixed_asset for i in doc.items)")
	# Fixed assets: acquisition, disposal, revaluation
	rule("Asset acquisition", "Asset", [DIR])
	rule("Asset disposal", "Asset", [CHIEF, DIR], purpose="Dispose")
	rule("Asset value adjustment", "Asset Value Adjustment", [CHIEF])
	# Stock: write-offs, inventory differences, unusual adjustments. By purpose, not by the name of
	# the stock entry type, which the setup of ERPNext may translate
	rule("Stock reconciliation", "Stock Reconciliation", [WM, CHIEF])
	rule("Stock write-off", "Stock Entry", [WM], condition="doc.purpose == 'Material Issue'")
	rule("Stock write-off large", "Stock Entry", [WM, CHIEF], condition="doc.purpose == 'Material Issue'", min_amount=10_000_000)
	rule("Stock surplus", "Stock Entry", [WM], condition="doc.purpose == 'Material Receipt'")
	rule("Stock variance", "Stock Entry", [WM, CHIEF],
	     condition="doc.purpose in ('Repack', 'Manufacture') and abs(flt(doc.value_difference)) > 0")
	# Payroll (Frappe HR; local dev only, D15). Payroll Entry submit only creates draft slips;
	# the final posting (slips + accrual journal) is the "Post Payroll" approval on the computed slips.
	rule("Payroll run", "Payroll Entry", [HRM])
	rule("Payroll posting", "Payroll Entry", [HRM, CFO], purpose="Post Payroll")
	rule("Salary slip outside payroll", "Salary Slip", [HRM, CFO])
	rule("Salary change", "Salary Structure Assignment", [HRM, CFO])
	rule("Additional salary", "Additional Salary", [HRM])
	# D14: cancellation (reversal) of posted documents. Closed periods add the CFO automatically.
	for dt in ("Journal Entry", "Payment Entry", "Purchase Invoice", "Sales Invoice"):
		rule(f"{dt} cancel", dt, [CHIEF], purpose="Cancel")
		rule(f"{dt} cancel large", dt, [CHIEF, CFO], purpose="Cancel", min_amount=100_000_000)
	for dt in ("Purchase Receipt", "Delivery Note", "Stock Entry", "Stock Reconciliation"):
		rule(f"{dt} cancel", dt, [WM, CHIEF], purpose="Cancel")
	for dt in ("Asset", "Asset Value Adjustment"):
		rule(f"{dt} cancel", dt, [CHIEF, DIR], purpose="Cancel")
	for dt in ("Payroll Entry", "Salary Slip", "Salary Structure Assignment", "Additional Salary"):
		rule(f"{dt} cancel", dt, [HRM, CFO], purpose="Cancel")
	return R


def install_reference_rules(company: str, enabled: int = 1):
	abbr = frappe.get_cached_value("Company", company, "abbr")
	made, skipped = [], []
	for spec in reference_rules(abbr):
		if not frappe.db.exists("DocType", spec["document_type"]):
			skipped.append(spec["rule_name"])
			continue
		if frappe.db.exists("TwoB Approval Rule", spec["rule_name"]):
			continue
		doc = frappe.get_doc({"doctype": "TwoB Approval Rule", "company": company, "enabled": enabled,
		                      "submit_on_final_approval": 1, "closed_period_role": CFO, **spec})
		doc.insert(ignore_permissions=True)
		bootstrap_activate("TwoB Approval Rule", doc.name, "reference rule installed from the server console")
		made.append(doc.name)
	frappe.db.commit()
	return {"created": made, "skipped_not_installed": skipped}
