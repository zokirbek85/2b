"""Minimal Frappe REST client for the 2B PoC (local, Host-header routed sites)."""
import json, time, datetime, pathlib, os
import requests

SITE = os.environ.get("POC_SITE", "t1.localhost")
EVID = pathlib.Path(__file__).parent / "evidence" / os.environ.get("POC_RUN", "run1-t1.localhost")
EVID.mkdir(parents=True, exist_ok=True)


class FrappeError(Exception):
    pass


class Frappe:
    def __init__(self, site=SITE, base="http://127.0.0.1:8090", user="Administrator", pwd="admin"):
        self.base, self.site = base, site
        self.s = requests.Session()
        self.s.headers.update({"Host": site, "Accept": "application/json"})
        if user:
            self.login(user, pwd)

    def login(self, user, pwd):
        r = self.s.post(f"{self.base}/api/method/login", data={"usr": user, "pwd": pwd})
        self._check(r)

    def use_token(self, key, secret):
        self.s.cookies.clear()
        self.s.headers["Authorization"] = f"token {key}:{secret}"

    def _check(self, r):
        if r.status_code >= 400:
            msg = r.text
            try:
                j = r.json()
                parts = [j.get("exc_type", "")]
                if j.get("_server_messages"):
                    parts += [json.loads(m).get("message", m) for m in json.loads(j["_server_messages"])]
                if j.get("exception"):
                    parts.append(j["exception"][-400:])
                if j.get("exc") and r.status_code >= 500:
                    tb = json.loads(j["exc"])[0] if j["exc"].startswith("[") else j["exc"]
                    parts.append("TRACE: " + tb[-1800:])
                msg = " | ".join(p for p in parts if p)
            except Exception:
                pass
            raise FrappeError(f"HTTP {r.status_code}: {msg[:4000]}")
        return r.json() if r.content else {}

    def call(self, method, **kw):
        r = self.s.post(f"{self.base}/api/method/{method}",
                        json={k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in kw.items()})
        return self._check(r).get("message")

    def doc_method(self, dt, dn, method, **args):
        r = self.s.post(f"{self.base}/api/method/run_doc_method",
                        json={"dt": dt, "dn": dn, "method": method, "args": json.dumps(args) if args else None})
        return self._check(r).get("message")

    def get(self, doctype, name):
        r = self.s.get(f"{self.base}/api/resource/{doctype}/{requests.utils.quote(name, safe='')}")
        return self._check(r)["data"]

    def get_list(self, doctype, filters=None, fields=None, limit=0, order_by=None):
        p = {"filters": json.dumps(filters or []), "fields": json.dumps(fields or ["name"]),
             "limit_page_length": limit}
        if order_by:
            p["order_by"] = order_by
        r = self.s.get(f"{self.base}/api/resource/{doctype}", params=p)
        return self._check(r)["data"]

    def exists(self, doctype, filters):
        return bool(self.get_list(doctype, filters, limit=1))

    def insert(self, doc):
        dt = doc["doctype"]
        r = self.s.post(f"{self.base}/api/resource/{dt}", json=doc)
        return self._check(r)["data"]

    def update(self, doctype, name, values):
        r = self.s.put(f"{self.base}/api/resource/{doctype}/{requests.utils.quote(name, safe='')}", json=values)
        return self._check(r)["data"]

    def submit(self, doctype, name):
        doc = self.get(doctype, name)
        return self.call("frappe.client.submit", doc=doc)

    def cancel(self, doctype, name):
        return self.call("frappe.client.cancel", doctype=doctype, name=name)

    def upload(self, filename, content, private=1):
        r = self.s.post(f"{self.base}/api/method/upload_file",
                        files={"file": (filename, content)}, data={"is_private": private})
        return self._check(r)["message"]

    def gl(self, company, to_date=None, from_date=None, extra=None):
        flt = [["company", "=", company], ["is_cancelled", "=", 0]]
        if to_date: flt.append(["posting_date", "<=", to_date])
        if from_date: flt.append(["posting_date", ">=", from_date])
        flt += extra or []
        return self.get_list("GL Entry", flt, ["name", "posting_date", "account", "debit", "credit", "cost_center",
                             "voucher_type", "voucher_no", "is_opening", "party", "against_voucher"])

    def balance(self, company, account, to_date):
        return sum(g["debit"] - g["credit"] for g in self.gl(company, to_date, extra=[["account", "=", account]]))

    def report(self, name, filters):
        return self.call("frappe.desk.query_report.run", report_name=name, filters=filters)


def log(scenario, step, ok, detail=None, path=EVID / "run-log.jsonl"):
    rec = {"ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
           "scenario": scenario, "step": step, "ok": ok, "detail": detail}
    with open(path, "a") as f:
        f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
    print(("PASS " if ok else "FAIL ") + f"{scenario} {step}: " + (json.dumps(detail, default=str)[:300] if detail else ""))
    return ok
