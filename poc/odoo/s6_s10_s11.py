"""S10 API integration + approval + webhook, S11 roles/permissions/reversal, S6 stock count (Odoo 19 CE + OCA).
Mirrors poc/erpnext/s6_s10_s11.py + s11b_hardening.py: same users, same invoices, same denials."""
import sys, time, json, pathlib, requests
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from oclient import Odoo, OdooError, log, EVID
from s2_masters_opening import ctx, acc, bu, dist, ensure, loc, prod, once, state
from s3_s7_transactions import partner, journal, tax

PWD = "PoC-Only-Pass1!"  # local PoC users only
GROUPS = {"integration": ["account.group_account_invoice"], "accountant": ["account.group_account_user"],
          "chief": ["account.group_account_manager", "account.group_account_user"],
          "auditor": ["account.group_account_readonly"], "storekeeper": ["stock.group_stock_user"]}


def users(o):
    cid = ctx(o)
    out = {}
    for u, groups in GROUPS.items():
        login = f"{u}@poc.local"
        gids = [o.ref("base.group_user")] + [o.ref(g) for g in groups]
        uid = ensure(o, "res.users", [["login", "=", login]], {"name": u.title(), "login": login, "password": PWD,
                     "company_id": cid, "company_ids": [(6, 0, [cid])], "group_ids": [(6, 0, gids)]})
        out[u] = uid
    # per-warehouse restriction: CE has no setting -> custom group + record rules (configuration, no code)
    g = ensure(o, "res.groups", [["name", "=", "2B Yarn store only"]], {"name": "2B Yarn store only"})
    o.write("res.users", out["storekeeper"], {"group_ids": [(4, g)]})
    yarn = loc(o, "Yarn store")
    for model, dom in [("stock.quant", f"[('location_id', 'child_of', {yarn})]"),
                       ("stock.move", f"['|', ('location_id', 'child_of', {yarn}), ('location_dest_id', 'child_of', {yarn})]"),
                       ("stock.move.line", f"['|', ('location_id', 'child_of', {yarn}), ('location_dest_id', 'child_of', {yarn})]")]:
        ensure(o, "ir.rule", [["name", "=", f"2B yarn only {model}"]], {"name": f"2B yarn only {model}",
               "model_id": o.one("ir.model", [["model", "=", model]])["id"], "domain_force": dom, "groups": [(6, 0, [g])]})
    log("S11", "users_and_roles", True, {"users": out, "groups": GROUPS, "storekeeper_rule_group": g})
    return out


def expect_denied(scn, step, fn):
    try:
        res = fn()
        return log(scn, step, False, {"unexpected_success": str(res)[:200]})
    except OdooError as e:
        return log(scn, step, True, {"denied": str(e)[:240]})


def api_key(user_login):
    """Odoo API keys require an identity check (password re-entry) -> done through a web session of that user."""
    s = requests.Session(); s.headers["Host"] = f"{Odoo().db}.localhost"
    base = "http://127.0.0.1:8091"
    r = s.post(f"{base}/web/session/authenticate", json={"params": {"db": Odoo().db, "login": user_login, "password": PWD}})
    assert r.json().get("result"), r.text[:300]
    def kw(model, method, args, kwargs=None):
        j = s.post(f"{base}/web/dataset/call_kw", json={"params": {"model": model, "method": method, "args": args,
                   "kwargs": kwargs or {}}}).json()
        if "error" in j: raise OdooError(j["error"]["data"]["message"])
        return j["result"]
    act = kw("res.users", "api_key_wizard", [[r.json()["result"]["uid"]]])
    if act.get("res_model") == "res.users.identitycheck":
        chk = act["res_id"]
        # Odoo 19 reads the password from the call context (field is not stored)
        act = kw("res.users.identitycheck", "run_check", [[chk]], {"context": {"password": PWD}})
    d = kw("res.users.apikeys.description", "create", [{"name": "2B integration PoC", "duration": 30}])
    res = kw("res.users.apikeys.description", "make_key", [[d]])
    return res["context"]["default_key"]


class Json2:
    """Odoo 19 JSON-2 API: POST /json/2/<model>/<method>, bearer API key."""
    def __init__(self, key, db):
        self.s = requests.Session()
        self.s.headers.update({"Authorization": f"bearer {key}", "X-Odoo-Database": db, "Host": f"{db}.localhost",
                               "Content-Type": "application/json"})
    def __call__(self, model, method, **kw):
        r = self.s.post(f"http://127.0.0.1:8091/json/2/{model}/{method}", data=json.dumps(kw))
        if r.status_code != 200:
            raise OdooError(f"HTTP {r.status_code}: {r.text[:400]}")
        return r.json()


def webhook(o):
    url = f"http://twob-odoo-webhook-1:8095/odoo/{o.db}/vendor-bill-posted"
    mid = o.one("ir.model", [["model", "=", "account.move"]])["id"]
    fids = [f["id"] for f in o.search_read("ir.model.fields", [["model", "=", "account.move"],
            ["name", "in", ["name", "ref", "partner_id", "amount_total", "state", "twob_approved_by"]]], ["id"])]
    act = ensure(o, "ir.actions.server", [["name", "=", "2B hub: vendor bill posted"]], {
        "name": "2B hub: vendor bill posted", "model_id": mid, "state": "webhook", "webhook_url": url,
        "webhook_field_ids": [(6, 0, fids)]})
    ensure(o, "base.automation", [["name", "=", "Vendor bill posted -> 2B hub"]], {
        "name": "Vendor bill posted -> 2B hub", "model_id": mid, "trigger": "on_create_or_write",
        "filter_pre_domain": "[('state', '!=', 'posted')]",
        "filter_domain": "[('state', '=', 'posted'), ('move_type', '=', 'in_invoice')]",
        "action_server_ids": [(6, 0, [act])]})
    return url


def wait_hook(o, ref):
    p = EVID.parent / "webhooks.jsonl"
    for _ in range(20):
        hooks = [json.loads(l) for l in p.read_text().splitlines() if f"/odoo/{o.db}/" in l and ref in l] if p.exists() else []
        if hooks: return hooks
        time.sleep(2)
    return []


def bill_vals(o, ref, amount, with_tax=True):
    return {"move_type": "in_invoice", "partner_id": partner(o, "Agro Supply MChJ"), "invoice_date": "2026-11-26",
            "date": "2026-11-26", "invoice_date_due": "2026-12-10", "ref": ref, "company_id": ctx(o),
            "invoice_line_ids": [(0, 0, {"product_id": prod(o, "TRANSPORT"), "quantity": 1, "price_unit": amount,
                "account_id": acc(o, "9430"), "tax_ids": [(6, 0, [tax(o, "purchase", 12)] if with_tax else [])],
                "analytic_distribution": dist(o, "AGR")})]}


def s10_s11(o):
    cid = ctx(o)
    u = users(o)
    sess = {k: Odoo(login=f"{k}@poc.local", pwd=PWD) for k in GROUPS}
    for k in sess: sess[k].ctx["allowed_company_ids"] = [cid]

    # --- out-of-the-box control test (before any customisation) ---
    def ootb():
        m = sess["accountant"].create("account.move", bill_vals(o, "OOTB-CHECK", 1000, False))
        try:
            sess["accountant"].x("account.move", "action_post", [m]); posted = True
        except OdooError:
            posted = False
        st = o.search_read("account.move", [["id", "=", m]], ["state"])[0]["state"]
        if st == "posted":  # undo the probe with a reversal (never delete)
            w = o.create("account.move.reversal", {"move_ids": [(6, 0, [m])], "date": "2026-11-26",
                         "reason": "PoC probe", "journal_id": journal(o, "BILL")})
            o.x("account.move.reversal", "refund_moves", [w])
            cn = o.search_read("account.move", [["reversed_entry_id", "=", m]], ["id", "state"])[0]
            if cn["state"] == "draft":  # credit notes from the wizard are drafts -> post them
                o.x("account.move", "action_post", [cn["id"]])
        return {"bill": m, "accountant_could_post_without_approval": posted}
    r = once("s11_ootb_probe", ootb)
    log("S11", "OOTB_vendor_bill_approval_control", not r["accountant_could_post_without_approval"],
        {**r, "finding": "Odoo CE: any Billing/Accountant user posts vendor bills directly; no approval step. "
         "OCA account_move_tier_validation not ported to 19.0 -> custom add-on twob_bill_approval (85 lines)."})

    # --- configure: approval add-on + duplicate check + webhook ---
    o.write("res.company", cid, {"twob_bill_approval_required": True})
    url = webhook(o)
    log("S11", "approval_configured", True, {"addon": "twob_bill_approval", "rule": "in_invoice/in_refund need "
        "group_account_manager approval, no self-approval; approval fields writable only via actions", "webhook": url})

    # --- S10: integration user authenticates with an API key, JSON-2 API ---
    key = once("s10_api_key", lambda: api_key("integration@poc.local"))
    api = Json2(key, o.db)
    me = api("res.users", "read", ids=[u["integration"]], fields=["login"])
    def mk():
        v = bill_vals(o, "EXT-API-0001", 5e6)
        v["invoice_line_ids"] = [[0, 0, v["invoice_line_ids"][0][2]]]
        return api("account.move", "create", vals_list=[v], context={"allowed_company_ids": [cid]})[0]
    b1 = once("s10_api_bill", mk)
    d = o.search_read("account.move", [["id", "=", b1]], ["state", "create_uid", "amount_total"])[0]
    log("S10", "api_key_json2_creates_draft", d["state"] == "draft",
        {"auth_as": me, "bill": b1, "state": d["state"], "created_by": d["create_uid"], "total": d["amount_total"]})
    # duplicate supplier reference (idempotent retry)
    def dup():
        v = bill_vals(o, "EXT-API-0001", 5e6)
        v["invoice_line_ids"] = [[0, 0, v["invoice_line_ids"][0][2]]]
        return api("account.move", "create", vals_list=[v], context={"allowed_company_ids": [cid]})
    dres = once("s10_dup_probe", lambda: {"created": dup()[0]})
    dmove = o.search_read("account.move", [["id", "=", dres["created"]]], ["duplicated_ref_ids", "state"])[0]
    log("S10", "idempotent_retry_rejected_duplicate_ref", False,
        {"finding": "Odoo accepted a second draft with the same vendor reference (only a warning field)",
         "duplicate_move": dres["created"], "duplicated_ref_ids": dmove["duplicated_ref_ids"]})
    # the duplicate cannot be posted? (Odoo blocks posting duplicates?)
    expect_denied("S10", "duplicate_ref_cannot_be_posted",
                  lambda: (sess["chief"].x("account.move", "action_post", [dres["created"]])))
    if o.search_read("account.move", [["id", "=", dres["created"]]], ["state"])[0]["state"] == "draft":
        o.x("account.move", "button_cancel", [dres["created"]])  # drafts may be cancelled (never posted)

    # approval chain
    if o.search_read("account.move", [["id", "=", b1]], ["twob_approval_state"])[0]["twob_approval_state"] == "none":
        api("account.move", "action_request_approval", ids=[b1], context={"allowed_company_ids": [cid]})
    expect_denied("S11", "accountant_cannot_post_pending_bill", lambda: sess["accountant"].x("account.move", "action_post", [b1]))
    expect_denied("S11", "accountant_cannot_approve", lambda: sess["accountant"].x("account.move", "action_approve_and_post", [b1]))
    expect_denied("S11", "integration_user_cannot_set_approved_via_write",
                  lambda: api("account.move", "write", ids=[b1], vals={"twob_approval_state": "approved"},
                              context={"allowed_company_ids": [cid]}))
    expect_denied("S11", "integration_user_cannot_post", lambda: api("account.move", "action_post", ids=[b1],
                  context={"allowed_company_ids": [cid]}))
    if o.search_read("account.move", [["id", "=", b1]], ["state"])[0]["state"] == "draft":
        sess["chief"].x("account.move", "action_approve_and_post", [b1])
    d = o.search_read("account.move", [["id", "=", b1]], ["state", "twob_approval_state", "twob_approved_by", "amount_total", "name"])[0]
    poster = o.search_read("account.move", [["id", "=", b1]], ["write_uid"])[0]["write_uid"]
    log("S10", "approved_by_chief_and_posted", d["state"] == "posted" and d["twob_approved_by"]
        and d["twob_approved_by"][0] == u["chief"], {"bill": d, "last_write_by": poster})
    hooks = wait_hook(o, "EXT-API-0001")
    log("S10", "webhook_delivered", bool(hooks), hooks[-1]["body"] if hooks else "no delivery")
    # second bill: chief rejects -> no ledger effect (mirrors ERPNext s11b)
    def mk2():
        v = bill_vals(o, "EXT-API-0002", 2e6, False)
        v["invoice_line_ids"] = [[0, 0, v["invoice_line_ids"][0][2]]]
        return api("account.move", "create", vals_list=[v], context={"allowed_company_ids": [cid]})[0]
    b2 = once("s11b_bill", mk2)
    if o.search_read("account.move", [["id", "=", b2]], ["twob_approval_state"])[0]["twob_approval_state"] == "none":
        api("account.move", "action_request_approval", ids=[b2], context={"allowed_company_ids": [cid]})
        sess["chief"].x("account.move", "action_reject", [b2])
    d2 = o.search_read("account.move", [["id", "=", b2]], ["state", "twob_approval_state"])[0]
    gl2 = o.search_read("account.move.line", [["move_id", "=", b2], ["parent_state", "=", "posted"]], ["id"])
    log("S11", "chief_rejects_no_ledger_effect", d2["state"] == "draft" and d2["twob_approval_state"] == "rejected"
        and not gl2, {"bill": b2, **d2, "posted_lines": len(gl2)})

    # --- S11: posted documents immutable, auditor read-only, storekeeper restricted ---
    bd = state["s3_bill_diesel"]
    old_ref = o.search_read("account.move", [["id", "=", bd]], ["ref"])[0]["ref"]
    try:  # Odoo treats the vendor reference as a non-accounting field on posted bills
        sess["accountant"].write("account.move", bd, {"ref": "CHANGED"})
        trail = o.search_read("mail.tracking.value", [["mail_message_id.res_id", "=", bd],
                              ["mail_message_id.model", "=", "account.move"]], ["field_id", "old_value_char", "new_value_char"])
        log("S11", "posted_bill_vendor_ref_editable", False, {"finding": "accountant changed 'ref' on a POSTED bill",
            "tracked_in_chatter": trail})
        o.write("account.move", bd, {"ref": old_ref})
    except OdooError as e:
        log("S11", "posted_bill_vendor_ref_editable", True, {"denied": str(e)[:200]})
    line = o.search_read("account.move.line", [["move_id", "=", bd], ["display_type", "=", "product"]], ["id"])[0]["id"]
    expect_denied("S11", "accountant_cannot_edit_posted_invoice_amount",
                  lambda: sess["accountant"].write("account.move", bd, {"invoice_line_ids": [(1, line, {"price_unit": 1})]}))
    n = len(sess["auditor"].search_read("account.move.line", [["company_id", "=", cid]], ["id"]))
    log("S11", "auditor_can_read_ledger", n > 0, {"aml_visible": n})
    expect_denied("S11", "auditor_cannot_create_journal", lambda: sess["auditor"].create("account.move", {
        "move_type": "entry", "journal_id": journal(o, "MISC"), "date": "2026-11-27", "line_ids": [
            (0, 0, {"account_id": acc(o, "9430"), "debit": 1}), (0, 0, {"account_id": acc(o, "5010"), "credit": 1})]}))
    locs = {q["location_id"][1] for q in sess["storekeeper"].search_read("stock.quant", [], ["location_id"])}
    mlocs = {m["location_dest_id"][1] for m in sess["storekeeper"].search_read("stock.move", [], ["location_dest_id"])}
    log("S11", "storekeeper_sees_only_own_warehouse", all("Yarn" in l for l in locs) and bool(locs),
        {"quant_locations": sorted(locs), "move_dest_locations": sorted(mlocs)})

    # correction by reversal
    je = once("s11_wrong_je", lambda: (lambda m: (sess["chief"].x("account.move", "action_post", [m]), m)[1])(
        sess["chief"].create("account.move", {"move_type": "entry", "journal_id": journal(o, "MISC"), "date": "2026-11-27",
            "ref": "S11 erroneous entry (to be reversed)", "line_ids": [
                (0, 0, {"account_id": acc(o, "9430"), "debit": 1e6, "analytic_distribution": dist(o, "ADM")}),
                (0, 0, {"account_id": acc(o, "5010"), "credit": 1e6})]})))
    def rev():
        w = sess["chief"].create("account.move.reversal", {"move_ids": [(6, 0, [je])], "date": "2026-11-27",
                                 "reason": "S11 correction", "journal_id": journal(o, "MISC")})
        sess["chief"].x("account.move.reversal", "refund_moves", [w])
        return o.search_read("account.move", [["reversed_entry_id", "=", je]], ["id"])[0]["id"]
    rv = once("s11_reversal", rev)
    lines = o.search_read("account.move.line", [["move_id", "in", [je, rv]]], ["move_id", "account_id", "debit", "credit"])
    net = sum(l["debit"] - l["credit"] for l in lines if l["account_id"][0] == acc(o, "9430"))
    log("S11", "correction_by_reversal_keeps_trail", len(lines) == 4 and abs(net) < 0.01,
        {"je": je, "reversal": rv, "net_9430": net, "lines": len(lines)})
    expect_denied("S11", "posted_entry_delete_denied", lambda: sess["chief"].x("account.move", "unlink", [je]))
    # can a manager reset a posted entry to draft (and then edit/delete it)?
    try:
        sess["chief"].x("account.move", "button_draft", [rv])
        st = o.search_read("account.move", [["id", "=", rv]], ["state"])[0]["state"]
        log("S11", "OOTB_posted_entry_reset_to_draft_control", False,
            {"finding": "Accounting manager can reset a POSTED entry to draft (editable again)", "state_after": st})
        sess["chief"].x("account.move", "action_post", [rv])  # restore
    except OdooError as e:
        log("S11", "OOTB_posted_entry_reset_to_draft_control", True, {"denied": str(e)[:200]})
    # hardening: inalterability (hash) on all journals of the company + lock date
    for j in o.search_read("account.journal", [["company_id", "=", cid]], ["id", "code"]):
        o.write("account.journal", j["id"], {"restrict_mode_hash_table": True})
    log("S11", "hardening_journal_inalterability_enabled", True, "restrict_mode_hash_table on all journals")
    def wrong2():
        m = sess["chief"].create("account.move", {"move_type": "entry", "journal_id": journal(o, "MISC"), "date": "2026-11-27",
            "ref": "S11 hardening probe", "line_ids": [(0, 0, {"account_id": acc(o, "9430"), "debit": 1}),
                                                       (0, 0, {"account_id": acc(o, "5010"), "credit": 1})]})
        sess["chief"].x("account.move", "action_post", [m]); return m
    p = once("s11_hash_probe", wrong2)
    expect_denied("S11", "after_hardening_posted_entry_cannot_reset_to_draft",
                  lambda: sess["chief"].x("account.move", "button_draft", [p]))
    if o.search_read("account.move", [["reversed_entry_id", "=", p]], ["id"]) == []:
        w = o.create("account.move.reversal", {"move_ids": [(6, 0, [p])], "date": "2026-11-27", "reason": "probe",
                     "journal_id": journal(o, "MISC")})
        o.x("account.move.reversal", "refund_moves", [w])


def s6_count(o):
    cid = ctx(o)
    # count variance goes to 9430 (opening used TMP0 on the same virtual location -> switch account first)
    inv_loc = o.one("stock.location", [["usage", "=", "inventory"], ["company_id", "in", [cid, False]]])["id"]
    o.write("stock.location", inv_loc, {"valuation_account_id": acc(o, "9430")})
    def cnt():
        q = o.one("stock.quant", [["product_id", "=", prod(o, "YARN-30-1")], ["location_id", "=", loc(o, "Yarn store")]])
        o.write("stock.quant", q["id"], {"inventory_quantity": 1990, "accounting_date": "2026-11-28"})
        o.x("stock.quant", "action_apply_inventory", [q["id"]])
        return q["id"]
    once("s6_count", cnt)
    lines = o.search_read("account.move.line", [["company_id", "=", cid], ["account_id", "=", acc(o, "9430")],
                          ["date", "=", "2026-11-28"]], ["move_id", "debit", "credit", "analytic_distribution"])
    loss = sum(l["debit"] - l["credit"] for l in lines)
    log("S6", "stock_count_variance_posted", abs(loss - 450000) < 0.01, {"lines": lines})
    tr = o.search_read("stock.move.line", [["product_id", "=", prod(o, "RAW-COTTON")], ["state", "=", "done"]],
                       ["reference", "lot_id", "location_id", "location_dest_id", "quantity", "date"])
    log("S6", "batch_trace_raw_cotton", len(tr) >= 4, tr)


if __name__ == "__main__":
    o = Odoo()
    steps = {"s10": s10_s11, "s6c": s6_count}
    for k in (sys.argv[1:] or steps):
        steps[k](o)
