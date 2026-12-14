"""Initial registry content. Idempotent; existing records are never changed.

- The three frameworks and the IFRS Finance Book are structure: activated at install, logged as Bootstrap.
- Rule versions are legal data: created as drafts with the source "Not verified". A named person compares
  them with the official text and records it; a second person activates them (dual control).
- No company is assigned: that is a decision per company (D4).

Dates and numbers were read on lex.uz on 2026-12-14 (docs/regulatory/uz-accounting-framework.md).
"""

import frappe

from twob_core.dual_control import bootstrap_activate
from twob_uz.frameworks import FRAMEWORK, RULE_VERSION

IFRS_BOOK = "IFRS"

FRAMEWORKS = (  # order matters: NFRS continues from NAS
	{"framework_code": "NAS", "title": "NAS of Uzbekistan (BHMS / НСБУ)"},
	{"framework_code": "NFRS", "title": "NFRS of Uzbekistan (MHMS / НСФО)", "continues_from": "NAS",
	 "description": "Phased transition: subjects without a registered NFRS continue under NAS."},
	{"framework_code": "IFRS", "title": "IFRS (MHXS / МСФО)", "requires_finance_book": 1},
)

RULE_VERSIONS = (
	{"framework": "NAS", "standard_code": "NSBU 1", "title": "NSBU 1 (reg. 3544): financial statements and accounting policy",
	 "subjects": "accounting-policy\nfinancial-statements", "valid_from": "2025-01-01", "valid_to": "2026-12-31",
	 "legal_act": "Order No. 130 of the Minister of Economy and Finance of 14.06.2024; repealed from 01.01.2027 by order No. 392 of 23.07.2026",
	 "registration_no": "3544", "registration_date": "2024-08-06", "source_url": "https://lex.uz/ru/docs/7050608"},
	{"framework": "NFRS", "standard_code": "NSFO 1", "title": "NSFO 1 (reg. 3923): presentation and disclosure in financial statements",
	 "subjects": "financial-statements", "valid_from": "2027-01-01",
	 "legal_act": "Order No. 392 of the Minister of Economy and Finance of 23.07.2026",
	 "registration_no": "3923", "registration_date": "2026-08-13", "source_url": "https://lex.uz/uz/docs/-8405084",
	 "description": "Not for public-interest entities and budget organizations."},
	{"framework": "NFRS", "standard_code": "NSFO 2", "title": "NSFO 2 (reg. 3810): accounting policy and accounting estimates",
	 "subjects": "accounting-policy", "valid_from": "2027-01-01",
	 "legal_act": "Order No. 345 of the Minister of Economy and Finance of 12.03.2026",
	 "registration_no": "3810", "registration_date": "2026-04-11", "source_url": "https://lex.uz/ru/docs/-8130039",
	 "description": "Not for public-interest entities and budget organizations."},
	{"framework": "NAS", "standard_code": "Tax Code Art. 258", "title": "VAT rates (Tax Code, Art. 258)",
	 "subjects": "vat-rates", "valid_from": "2023-01-01", "rules": '{"standard_rate": 12}',
	 "legal_act": "Tax Code of 30.12.2019, Art. 258 as amended by Law No. ZRU-812 of 30.12.2022",
	 "source_url": "https://lex.uz/ru/docs/4674893",
	 "description": "Tax law, the same under every accounting framework (A3)."},
	{"framework": "NAS", "standard_code": "NSBU 21", "title": "NSBU 21 (reg. 3593): chart of accounts, edition of 24.09.2025",
	 "subjects": "chart-of-accounts", "valid_from": "2025-09-24",
	 "rules": '{"code_length": 4, "off_balance_code_length": 3, "currency": "UZS"}',
	 "legal_act": "Order No. 191 of the Minister of Economy and Finance of 14.11.2024; Annex 1 (the chart) as amended by order No. 282 of 26.08.2025 (reg. 3593-1)",
	 "registration_no": "3593", "registration_date": "2024-12-27", "source_url": "https://lex.uz/uz/docs/7282737",
	 "description": "Not for budget organizations and non-bank credit organizations (para. 2). Replaced the 2002 chart (reg. 1181) on 01.01.2025. "
	                "The edition of 24.09.2025 added account 0870. Order reg. 3593-2 (16.03.2026) changed only the instruction, not the chart (A2)."},
)


def seed():
	if not frappe.db.exists("Finance Book", IFRS_BOOK):
		frappe.get_doc({"doctype": "Finance Book", "finance_book_name": IFRS_BOOK}).insert(ignore_permissions=True)
	for spec in FRAMEWORKS:
		if not frappe.db.exists(FRAMEWORK, spec["framework_code"]):
			frappe.get_doc({"doctype": FRAMEWORK, **spec}).insert(ignore_permissions=True)
			bootstrap_activate(FRAMEWORK, spec["framework_code"], "initial accounting frameworks (A1)")
	for spec in RULE_VERSIONS:
		if not frappe.db.exists(RULE_VERSION, {"framework": spec["framework"], "standard_code": spec["standard_code"]}):
			frappe.get_doc({"doctype": RULE_VERSION, "source_status": "Not verified", **spec}).insert(ignore_permissions=True)


def after_install():
	from twob_core.setup.policy import apply_permission_policy
	from twob_uz.charts.seed import seed as seed_chart

	seed()
	seed_chart()
	apply_permission_policy()  # twob_core was installed first, before these document types existed
