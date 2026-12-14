"""The chart of NSBU 21 as a draft. Idempotent; an existing chart is never changed.

data/nsbu_21_2025-09-24.csv: codes, official names and natures were taken on 2026-12-14 from Annex 1 of
the act on lex.uz (docs/7282737, edition of 24.09.2025, where the annex was last changed). The official
list exists only in Uzbek, Cyrillic script. name_uz is its transliteration; name_ru follows the Russian
text of the repealed act (reg. 1181) where the account is the same; name_en and the ERPNext columns are
2B's work. The Chief Accountant checks all of it before activation.
"""

import csv
from pathlib import Path

import frappe

from twob_uz.charts import TEMPLATE
from twob_uz.charts.template import CHECKS
from twob_uz.frameworks import RULE_VERSION

STANDARD = "NSBU 21"
DATA = Path(__file__).parent / "data" / "nsbu_21_2025-09-24.csv"


def read_rows() -> list[dict]:
	with DATA.open(encoding="utf-8", newline="") as f:
		return [{k: int(v) if k in CHECKS else v for k, v in r.items()} for r in csv.DictReader(f)]


def seed():
	version = frappe.db.get_value(RULE_VERSION, {"framework": "NAS", "standard_code": STANDARD}, order_by="valid_from")
	if not version or frappe.db.exists(TEMPLATE, {"rule_version": version}):
		return
	frappe.get_doc({"doctype": TEMPLATE, "title": "NSBU 21 (reg. 3593, edition of 24.09.2025)", "rule_version": version,
	                "description": "Official list: Annex 1 of the act, in Uzbek (Cyrillic). Other names and the ERPNext settings are 2B's work.",
	                "accounts": read_rows()}).insert(ignore_permissions=True)
