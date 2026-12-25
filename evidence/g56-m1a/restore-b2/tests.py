import sys, json, frappe
frappe.init('g56-restore2.localhost'); frappe.connect()
from twob_core import audit
from twob_core.ledger import archive as A
R = {}
def err(stmt, *v):
    try:
        frappe.db.sql(stmt, v); return "changed"
    except Exception as e:
        return str(e)[:140]
# 1 seal and verify
R["seal_first_run_note"] = "the first seal() ran in an earlier attempt of this script (it stopped later on a wrong column name); its seal is listed below"
R["seal_again"] = A.seal(); frappe.db.commit()
R["newest_seals"] = frappe.db.sql("select id, at, first_id, last_id, rows_sealed from twob_g56_seal order by id desc limit 2", as_dict=True)
R["seal_audit_entries"] = frappe.db.sql("select name, creation, left(comment, 200) comment from `tabTwoB Approval Log` where action = %s order by creation desc limit 2", "Ledger Archive Sealed", as_dict=True)
v = A.verify(); R["verify_ok"] = v["ok"]; R["verify_problems"] = v["problems"]
# 2 G55: change of the newest audit entry refused by 2B
name = frappe.db.sql("select name from `tabTwoB Approval Log` order by creation desc limit 1")[0][0]
R["g55_update"] = err("update `tabTwoB Approval Log` set comment = comment where name = %s", name); frappe.db.rollback()
R["g55_delete"] = err("delete from `tabTwoB Approval Log` where name = %s", name); frappe.db.rollback()
# 3 G56: DELETE and UPDATE of a posted GL row are copied to the archive in the same transaction; rolled back after
gl = frappe.db.sql("select name, debit, credit from `tabGL Entry` where is_cancelled=0 order by name limit 1", as_dict=True)[0]
n0 = frappe.db.sql("select count(*) from twob_g56_archive")[0][0]; max0 = frappe.db.sql("select max(id) from twob_g56_archive")[0][0]
R["gl_delete"] = err("delete from `tabGL Entry` where name = %s", gl.name)
row = frappe.db.sql("select id, src, row_name, op, json_unquote(json_extract(old_row,'$.name')) old_name from twob_g56_archive where id > %s", max0, as_dict=True)
R["gl_delete_archived_in_same_tx"] = row
frappe.db.rollback()
R["after_rollback_archive_count_same"] = frappe.db.sql("select count(*) from twob_g56_archive")[0][0] == n0
R["after_rollback_gl_row_back"] = bool(frappe.db.exists("GL Entry", gl.name))
R["gl_update"] = err("update `tabGL Entry` set debit = debit + 1 where name = %s", gl.name)
row = frappe.db.sql("select id, row_name, op, json_unquote(json_extract(old_row,'$.debit')) old_debit, json_unquote(json_extract(new_row,'$.debit')) new_debit from twob_g56_archive where id > %s", max0, as_dict=True)
R["gl_update_archived_in_same_tx"] = row
frappe.db.rollback()
R["after_rollback_debit_unchanged"] = frappe.db.get_value("GL Entry", gl.name, "debit") == gl.debit
# 4 archive itself refuses change
aid = frappe.db.sql("select min(id) from twob_g56_archive")[0][0]
R["archive_update"] = err("update twob_g56_archive set op = op where id = %s", aid); frappe.db.rollback()
R["archive_delete"] = err("delete from twob_g56_archive where id = %s", aid); frappe.db.rollback()
# 5 site works: counts through the ORM, a company, installed apps
R["orm"] = {"gl": frappe.db.count("GL Entry"), "companies": frappe.get_all("Company", pluck="name"),
            "apps": frappe.get_installed_apps(), "users_enabled": frappe.db.count("User", {"enabled": 1})}
frappe.db.rollback()
print(json.dumps(R, default=str, ensure_ascii=False))
