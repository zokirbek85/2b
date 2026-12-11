"""Reference approval rules for one company. These are configuration data that an administrator
edits in Desk (TwoB Approval Rule). They are not hardcoded limits and are installed only on request:

    bench --site <site> execute twob_core.setup.demo.install_reference_rules --kwargs "{'company': '...'}"

Amounts are in the company currency unless a rule names a currency.
"""

import frappe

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
	# Stock: write-offs, inventory differences, unusual adjustments
	rule("Stock reconciliation", "Stock Reconciliation", [WM, CHIEF])
	rule("Stock write-off", "Stock Entry", [WM], condition="doc.stock_entry_type == 'Material Issue'")
	rule("Stock write-off large", "Stock Entry", [WM, CHIEF], condition="doc.stock_entry_type == 'Material Issue'", min_amount=10_000_000)
	rule("Stock surplus", "Stock Entry", [WM], condition="doc.stock_entry_type == 'Material Receipt'")
	rule("Stock variance", "Stock Entry", [WM, CHIEF],
	     condition="doc.stock_entry_type in ('Repack', 'Manufacture') and abs(flt(doc.value_difference)) > 0")
	# Payroll: requires Frappe HR (hrms); rule is created only if Payroll Entry exists
	rule("Payroll", "Payroll Entry", [HRM, CFO])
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
		                      "submit_on_final_approval": 1, **spec})
		doc.insert(ignore_permissions=True)
		made.append(doc.name)
	frappe.db.commit()
	return {"created": made, "skipped_not_installed": skipped}
