"""Demo data of demo.localhost (local only). Run from the repository root:

    TWOB_SITE=demo.localhost .venv/bin/python deploy/demo/seed_demo.py

Everything goes through the normal 2B paths, as people would do it: two System Administrators add the
users by access change (one requests, the other approves); the users create masters and documents
with their own rights; approvals are given by the approvers. Nothing is written into a ledger
directly. Every record is marked DEMO. The password of the demo users is not in the repository: it is
TWOB_DEMO_PASSWORD, from the environment or from deploy/dev/.env (git-ignored).
"""
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "lib"))
os.environ.setdefault("TWOB_SITE", "demo.localhost")

from frappe_client import SITE, Frappe  # noqa: E402

assert SITE == "demo.localhost", f"demo data goes only to demo.localhost, not {SITE}"

COMPANY, ABBR = "2B Demo MChJ", "DEMO"


def demo_password():
	if value := os.environ.get("TWOB_DEMO_PASSWORD"):
		return value
	env = ROOT / "deploy" / "dev" / ".env"
	for line in env.read_text().splitlines() if env.exists() else []:
		if line.startswith("TWOB_DEMO_PASSWORD="):
			return line.split("=", 1)[1].strip()
	sys.exit("Set TWOB_DEMO_PASSWORD (environment or deploy/dev/.env).")


PWD = demo_password()
BACKEND = os.environ.get("TWOB_BACKEND_CONTAINER", "twob-dev-backend-1")
ENGINE = "twob_core.approvals.engine."

USERS = {  # email: (first name, 2B role)
	"buxgalter@demo.test": ("Buxgalter", "2B Accountant"),
	"bosh.buxgalter@demo.test": ("Bosh buxgalter", "2B Chief Accountant"),
	"moliya.direktor@demo.test": ("Moliya direktori", "2B Chief Financial Officer"),
	"direktor@demo.test": ("Direktor", "2B Director"),
	"korxona.admin@demo.test": ("Korxona administratori", "2B Company Administrator"),
	"kuzatuvchi@demo.test": ("Kuzatuvchi", "2B Auditor"),
	"xarid@demo.test": ("Xarid menejeri", "2B Procurement Manager"),
}


def bench(method, **kw):
	out = subprocess.run(["docker", "exec", BACKEND, "bench", "--site", SITE, "execute", method, "--kwargs", repr(kw)],
	                     capture_output=True, text=True, timeout=300)
	assert out.returncode == 0, out.stderr[-2000:]


def users(sa1, sa2):
	for email, (first, role) in USERS.items():
		if not sa1.exists("User", [["name", "=", email]]):
			sa1.insert({"doctype": "User", "email": email, "first_name": first, "send_welcome_email": 0,
			            "user_type": "System User", "language": "uz"})
		if role not in {r["role"] for r in sa1.get("User", email)["roles"]}:
			r = sa1.call("twob_core.access.request_access_change", user=email, reason="DEMO user",
			             add_roles=[role], add_permissions=[{"allow": "Company", "for_value": COMPANY}])
			sa2.call("twob_core.access.approve_access_change", name=r["name"], comment="DEMO user")
		bench("twob_core.tests.standard_users.set_password", email=email, password=PWD)
		print("user", email, role)


def ensure(sess, doctype, name, doc):
	if not sess.exists(doctype, [["name", "=", name]]):
		sess.insert({"doctype": doctype, **doc})


def masters(s):
	xarid, bux = s["xarid@demo.test"], s["buxgalter@demo.test"]
	for code, name, sales in (("DEMO-XIZMAT", "DEMO Xizmat (xarid)", 0), ("DEMO-TRANSPORT", "DEMO Transport xizmati", 0),
	                          ("DEMO-SOTUV", "DEMO Xizmat (sotuv)", 1)):
		ensure(xarid, "Item", code, {"item_code": code, "item_name": name, "item_group": "Services", "stock_uom": "Nos",
		                             "is_stock_item": 0, "is_sales_item": sales, "is_purchase_item": 1 - sales})
	for name, tax_id in (("DEMO Paxta Servis MChJ", "DEMO-STIR-001"), ("DEMO Logistika MChJ", None)):
		ensure(bux, "Supplier", name, {"supplier_name": name, "supplier_group": "Services", "tax_id": tax_id})
	ensure(bux, "Customer", "DEMO Mijoz MChJ", {"customer_name": "DEMO Mijoz MChJ", "customer_type": "Company"})


def pi(sess, supplier, item, amount, bill_no, day, remarks):
	d = {"doctype": "Purchase Invoice", "company": COMPANY, "supplier": supplier, "posting_date": f"2026-12-{day:02d}",
	     "set_posting_time": 1, "due_date": f"2026-12-{day:02d}", "remarks": remarks,
	     "items": [{"item_code": item, "qty": 1, "rate": amount}]}
	if bill_no:
		d.update({"bill_no": bill_no, "bill_date": f"2026-12-{day:02d}"})
	return sess.insert(d)["name"]


def request(sess, doctype, name, comment=None):
	return sess.call(ENGINE + "request_approval", doctype=doctype, name=name, purpose="Submit", comment=comment)


def documents(s):
	bux, chief, cfo = s["buxgalter@demo.test"], s["bosh.buxgalter@demo.test"], s["moliya.direktor@demo.test"]
	if bux.get_list("Purchase Invoice", [["company", "=", COMPANY]], ["name"], limit=1):
		print("documents exist already, skipped")
		return
	cash, capital = f"Cash - {ABBR}", f"Capital Stock - {ABBR}"
	# opening cash: manual journal entry, Chief Accountant and CFO approve (>= 100 million)
	old = bux.get_list("Journal Entry", [["company", "=", COMPANY], ["docstatus", "=", 0]], ["name"], limit=1)
	je = old[0]["name"] if old else bux.insert({"doctype": "Journal Entry", "company": COMPANY, "posting_date": "2026-12-01",
	                 "user_remark": "DEMO: boshlang'ich pul qoldig'i (demo ma'lumot)",
	                 "accounts": [{"account": cash, "debit_in_account_currency": 300_000_000},
	                              {"account": capital, "credit_in_account_currency": 300_000_000}]})["name"]
	pending = bux.get_list("TwoB Approval Request", [["reference_name", "=", je], ["status", "=", "Pending"]], ["name"], limit=1)
	r = {"request": pending[0]["name"]} if pending else request(bux, "Journal Entry", je, "DEMO opening balance")
	chief.call(ENGINE + "approve", request=r["request"], comment="DEMO: tekshirildi")
	cfo.call(ENGINE + "approve", request=r["request"], comment="DEMO: tasdiqlandi")
	print("journal entry", je, "approved and posted")

	small = pi(bux, "DEMO Paxta Servis MChJ", "DEMO-XIZMAT", 4_500_000, "DEMO-HF-0101", 3, "DEMO: kichik xarid")
	bux.submit("Purchase Invoice", small)
	print("purchase invoice", small, "below 10 million: posted without approval")

	mid = pi(bux, "DEMO Paxta Servis MChJ", "DEMO-XIZMAT", 25_000_000, "DEMO-HF-0102", 5, "DEMO: xizmat xaridi")
	r = request(bux, "Purchase Invoice", mid, "DEMO")
	chief.call(ENGINE + "approve", request=r["request"], comment="DEMO: rekvizitlar to'g'ri")
	print("purchase invoice", mid, "approved by the Chief Accountant and posted")

	big = pi(bux, "DEMO Paxta Servis MChJ", "DEMO-XIZMAT", 150_000_000, "DEMO-HF-0103", 10, "DEMO: katta xarid")
	r = request(bux, "Purchase Invoice", big, "DEMO")
	chief.call(ENGINE + "approve", request=r["request"], comment="DEMO: 1-bosqich")
	print("purchase invoice", big, "level 1 approved, waiting for the Director")

	rej = pi(bux, "DEMO Logistika MChJ", "DEMO-TRANSPORT", 12_000_000, "DEMO-HF-0104", 12, "DEMO: transport")
	r = request(bux, "Purchase Invoice", rej, "DEMO")
	chief.call(ENGINE + "reject", request=r["request"], reason="DEMO: shartnoma ilova qilinmagan")
	print("purchase invoice", rej, "rejected")

	draft = pi(bux, "DEMO Logistika MChJ", "DEMO-TRANSPORT", 8_000_000, None, 15, "DEMO: qoralama, rekvizitlarsiz")
	print("purchase invoice", draft, "draft without supplier invoice number")

	si = bux.insert({"doctype": "Sales Invoice", "company": COMPANY, "customer": "DEMO Mijoz MChJ",
	                 "posting_date": "2026-12-08", "set_posting_time": 1, "due_date": "2026-12-08",
	                 "remarks": "DEMO: xizmat sotuvi", "items": [{"item_code": "DEMO-SOTUV", "qty": 1, "rate": 40_000_000}]})["name"]
	bux.submit("Sales Invoice", si)
	print("sales invoice", si, "posted")

	pe = bux.insert({"doctype": "Payment Entry", "payment_type": "Pay", "company": COMPANY, "posting_date": "2026-12-11",
	                 "party_type": "Supplier", "party": "DEMO Paxta Servis MChJ", "paid_from": cash,
	                 "paid_amount": 25_000_000, "received_amount": 25_000_000, "reference_no": "DEMO-TOLOV-1",
	                 "reference_date": "2026-12-11", "mode_of_payment": "Cash",
	                 "references": [{"reference_doctype": "Purchase Invoice", "reference_name": mid,
	                                 "allocated_amount": 25_000_000}]})["name"]
	r = request(bux, "Payment Entry", pe, "DEMO")
	chief.call(ENGINE + "approve", request=r["request"], comment="DEMO: to'lov tasdiqlandi")
	print("payment", pe, "approved and posted")


def main():
	sa1, sa2 = Frappe("admin1@demo.test", PWD), Frappe("admin2@demo.test", PWD)
	users(sa1, sa2)
	s = {e: Frappe(e, PWD) for e in USERS}
	masters(s)
	documents(s)


if __name__ == "__main__":
	main()
