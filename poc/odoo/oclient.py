"""Minimal Odoo JSON-RPC client for the 2B PoC (Host-header routed databases via dbfilter)."""
import json, os, pathlib, datetime, requests

DB = os.environ.get("ODOO_DB", "odoo1")
EVID = pathlib.Path(__file__).parent / "evidence" / os.environ.get("POC_RUN", f"run1-{DB}")
EVID.mkdir(parents=True, exist_ok=True)


class OdooError(Exception):
    pass


class Odoo:
    def __init__(self, db=DB, login="admin", pwd="admin", base="http://127.0.0.1:8091"):
        self.db, self.base, self.login, self.pwd = db, base, login, pwd
        self.s = requests.Session()
        self.s.headers.update({"Host": f"{db}.localhost", "Content-Type": "application/json"})
        self.ctx = {"lang": "en_US", "tz": "Asia/Tashkent"}
        self.uid = self._rpc("common", "authenticate", db, login, pwd, {}) if login else None
        if login and not self.uid:
            raise OdooError(f"login failed for {login}")

    def _rpc(self, service, method, *args):
        r = self.s.post(f"{self.base}/jsonrpc", json={"jsonrpc": "2.0", "method": "call",
                        "params": {"service": service, "method": method, "args": list(args)}})
        j = r.json()
        if "error" in j:
            d = j["error"].get("data", {})
            raise OdooError(f"{d.get('name', '')}: {d.get('message', j['error'].get('message'))}"[:1500])
        return j.get("result")

    def x(self, model, method, *args, **kw):
        kw["context"] = {**self.ctx, **kw.get("context", {})}
        return self._rpc("object", "execute_kw", self.db, self.uid, self.pwd, model, method, list(args), kw)

    def search_read(self, model, domain=None, fields=None, **kw):
        return self.x(model, "search_read", domain or [], fields=fields or ["id", "display_name"], **kw)

    def create(self, model, vals):
        r = self.x(model, "create", [vals] if isinstance(vals, dict) else vals)
        return r[0] if isinstance(r, list) and isinstance(vals, dict) else r

    def write(self, model, ids, vals):
        return self.x(model, "write", ids if isinstance(ids, list) else [ids], vals)

    def ref(self, xmlid):
        mod, name = xmlid.split(".")
        r = self.search_read("ir.model.data", [["module", "=", mod], ["name", "=", name]], ["res_id"])
        return r[0]["res_id"] if r else None

    def one(self, model, domain, fields=None):
        r = self.search_read(model, domain, fields or ["id"], limit=1)
        return r[0] if r else None


def log(scenario, step, ok, detail=None):
    rec = {"ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
           "scenario": scenario, "step": step, "ok": ok, "detail": detail}
    with open(EVID / "run-log.jsonl", "a") as f:
        f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
    print(("PASS " if ok else "FAIL ") + f"{scenario} {step}: " + (json.dumps(detail, default=str)[:300] if detail else ""))
    return ok
