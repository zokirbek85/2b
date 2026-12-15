import frappe,hashlib
frappe.init("dev.localhost"); frappe.connect()
def h(q):
    r=frappe.db.sql(q); return len(r),hashlib.sha256(repr(r).encode()).hexdigest()[:16]
for t in ["Custom DocPerm","DocPerm","Has Role","User Permission","TwoB Approval Rule","TwoB Approval Log","Singles","Custom Field","Property Setter","Version","Patch Log"]:
    print(t, h(f"select * from `tab{t}` order by 1,2,3"))
print("User",h("select name,enabled,creation from tabUser order by name"))
