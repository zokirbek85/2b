import frappe,time
frappe.init("dev.localhost"); frappe.connect()
frappe.db.sql("set session transaction read only"); frappe.db.commit()
from twob_core import company_scope as cs
import collections
auto=("All","Desk User","Guest")
print("== rights of automatic roles in use on dev, by module (effective table)")
cust={r[0] for r in frappe.db.sql("select distinct parent from `tabCustom DocPerm`")}
rows=[(r.parent,r.role,r.read,r.write,r.create,r.submit,r.if_owner) for r in frappe.get_all("Custom DocPerm",{"role":["in",auto]},["parent","role","read","write","create","submit","if_owner"])]
std=[(r.parent,r.role,r.read,r.write,r.create,r.submit,r.if_owner) for r in frappe.get_all("DocPerm",{"role":["in",auto],"parent":["not in",list(cust)]},["parent","role","read","write","create","submit","if_owner"])]
mod=dict(frappe.get_all("DocType",fields=["name","module"],as_list=True))
print("custom rows",len(rows),"standard rows",len(std))
sd={(r.parent,r.role,r.permlevel,r.if_owner):r for r in frappe.get_all("DocPerm",{"role":["in",auto]},["parent","role","permlevel","if_owner","read","write","create"])}
print("custom rows of automatic roles that are NOT shipped:",[r for r in rows if not any(k[0]==r[0] and k[1]==r[1] for k in sd)])
bus={"Accounts","Assets","Buying","Selling","Stock","Manufacturing","HR","Payroll","Setup","TwoB Core","Projects","CRM"}
print("business:",sorted({(x[0],x[1],"read" if x[2] else "", "write" if x[3] else "","own" if x[6] else "") for x in rows+std if mod.get(x[0]) in bus}))
print("property setters ignore_user_permissions:",frappe.get_all("Property Setter",{"property":"ignore_user_permissions"},["name"],limit=20))
for dt in ("Client Script","Server Script","Webhook","Social Login Key","Notification","DocShare"): print(dt,frappe.db.count(dt))
print("LDAP enabled",frappe.db.get_single_value("LDAP Settings","enabled"),"outgoing mail",frappe.db.count("Email Account",{"default_outgoing":1}))
orig=cs.users_within
def allu(c): return set(frappe.get_all("User",pluck="name",limit=0)) if c is None else orig(c)
cs.users_within=allu
def unl(role): return [u for u in frappe.get_all("Has Role",{"role":role,"parenttype":"User"},pluck="parent") if frappe.db.get_value("User",u,"enabled") and cs.user_companies(u) is None and u!="Administrator"]
print("== unlimited readers of Version:",{r:unl(r) for r in ("2B System Administrator","2B Chief Accountant","2B Chief Financial Officer","2B Auditor")})
u="sysadmin@policy.test"; frappe.set_user(u); T=frappe.qb.DocType("Version")
dts=[r[0] for r in frappe.db.sql("select distinct ref_doctype from tabVersion")]
tot=dict(frappe.db.sql("select ref_doctype,count(*) from tabVersion group by 1"))
for lab,q in (("now",None),("proposed",cs._reference_condition("Version",u,None,dts))):
    for what in ("count","page"):
        s=frappe.qb.from_(T); s=s.select(frappe.qb.functions("COUNT","*")) if what=="count" else s.select(T.name,T.ref_doctype).orderby(T.creation,order=frappe.qb.desc).limit(20)
        if q is not None: s=s.where(q)
        t=time.time(); r=s.run(); print(lab,what,r[0][0] if what=="count" else len(r),round((time.time()-t)*1000),"ms")
q=cs._reference_condition("Version",u,None,dts)
keep=dict(frappe.qb.from_(T).select(T.ref_doctype,frappe.qb.functions("COUNT","*")).where(q).groupby(T.ref_doctype).run())
print("kept for sysadmin:",keep); print("hidden:",{k:v-keep.get(k,0) for k,v in tot.items() if v-keep.get(k,0)})
frappe.db.rollback()
