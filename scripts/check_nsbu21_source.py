"""Compare the chart data of NSBU 21 with the official text on lex.uz (A2). Read-only; needs the internet.

	python3 -I scripts/check_nsbu21_source.py [saved-page.html]

Compares every code, official name and nature of Annex 1. Exit code 1 if anything differs, for example
because the act was amended. This supports the Chief Accountant's check of the text; it does not replace it.
"""
import csv
import html
import pathlib
import re
import sys
import urllib.request

URL = "https://lex.uz/uz/docs/7282737"
DATA = pathlib.Path(__file__).resolve().parents[1] / "apps/twob_uz/twob_uz/charts/data/nsbu_21_2025-09-24.csv"
NATURE = {"А": "Active", "КА": "Contra-active", "П": "Passive", "КП": "Contra-passive", "Т": "Transit", "БТ": "Off-balance"}

if len(sys.argv) > 1:
	page = pathlib.Path(sys.argv[1]).read_text(encoding="utf-8")
else:
	with urllib.request.urlopen(urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"}), timeout=60) as r:
		page = r.read().decode("utf-8")
page = re.sub(r"<(script|style).*?</\1>", "", page, flags=re.S)
official, reserved = {}, []
for tr in re.findall(r"<tr.*?</tr>", page, flags=re.S):
	cells = [" ".join(html.unescape(re.sub(r"<[^>]+>", "", td)).replace("‎", "").split()) for td in re.findall(r"<td.*?</td>", tr, flags=re.S)]
	if len(cells) != 3 or not re.fullmatch(r"\d{3,4}", cells[0]) or cells[2] not in {"", *NATURE} or cells[0] in official:
		continue
	if cells[1]:
		official[cells[0]] = (cells[1], cells[2])
	else:
		reserved.append(cells[0])
ours = {r["account_code"]: r for r in csv.DictReader(DATA.open(encoding="utf-8", newline=""))}
problems = [f"missing in our data: {c} {official[c]}" for c in sorted(set(official) - set(ours))]
problems += [f"not in the official text: {c}" for c in sorted(set(ours) - set(official))]
for c in sorted(set(ours) & set(official)):
	name, nature = official[c]
	if ours[c]["official_name"] != name:
		problems.append(f"{c}: {ours[c]['official_name']!r} != {name!r}")
	if nature and ours[c]["nature"] != NATURE[nature]:
		problems.append(f"{c}: nature {ours[c]['nature']} != {NATURE[nature]}")
print(f"official accounts: {len(official)}, reserved numbers without a name: {len(reserved)}, ours: {len(ours)}, differences: {len(problems)}")
print("\n".join(problems))
sys.exit(bool(problems))
