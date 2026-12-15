exec(open("/private/tmp/claude-501/s/566968045456/scratchpad/hp/lib.py").read())
import requests
a=Frappe(); sa1,sa2=Frappe("sysadmin@policy.test",PWD),Frappe("sysadmin2@policy.test",PWD)
U={k:mk(sa1,sa2,k,*USERS[k]) for k in ("hrm","hrm2","cfo","chief","accountant","auditor","coadmin","accountant_tb2")}
U["chief_all"]=mk(sa1,sa2,"chief_all",["2B Chief Accountant"],{})
U["sysadmin"]=sa1; U["plain"]=Frappe("plain@policy.test",PWD)
print("=== rules missing for a company")
cash2=one(a,"Account",[["company","=",COMPANY2],["is_group","=",0],["account_type","=","Cash"]])
ensure(a,"Supplier Group",[["name","=","Local"]],{"supplier_group_name":"Local"}); ensure(a,"Supplier",[["name","=","C3 Supplier"]],{"supplier_name":"C3 Supplier","supplier_group":"Local"})
def pay(c,co,cash):
    n=payment(c,None,900_000_000,co,cash); c.submit("Payment Entry",n); return n,"docstatus",docstatus(a,"Payment Entry",n),"GL",len(gl(a,n))
print("rules for company 2:",len(a.get_list("TwoB Approval Rule",[["company","=",COMPANY2]])),"rules without company:",len(a.get_list("TwoB Approval Rule",[["company","is","not set"]])))
sh("accountant of company 1 posts payment 900 mln alone",lambda:pay(U["accountant"],COMPANY,one(a,"Account",[["company","=",COMPANY],["is_group","=",0],["account_type","=","Cash"]])))
sh("accountant of company 2 posts payment 900 mln alone",lambda:pay(U["accountant_tb2"],COMPANY2,cash2))
print("=== G43")
h=U["hrm"]
emp=h.insert({"doctype":"Employee","first_name":uniq("Emp"),"company":COMPANY,"gender":"Male","date_of_birth":"1990-01-01","date_of_joining":"2026-01-01","status":"Active"})["name"]
ssa=h.insert({"doctype":"Salary Structure Assignment","employee":emp,"company":COMPANY,"salary_structure":"TB Standard Monthly TBT","from_date":"2026-12-01","base":7777777,"currency":"UZS","payroll_payable_account":a.get("Company",COMPANY)["default_payroll_payable_account"]})["name"]
h.update("Salary Structure Assignment",ssa,{"base":8888888})
def vers(c): return c.get_list("Version",[["ref_doctype","=","Salary Structure Assignment"],["docname","=",ssa]],["name","data"])
for k in ("sysadmin","chief_all","chief","cfo","auditor","coadmin","accountant","plain"):
    c=U[k]
    sh(f"{k}: the document itself",lambda:c.get("Salary Structure Assignment",ssa)["base"])
    sh(f"{k}: Version list",lambda:["8888888" in r["data"] for r in vers(c)])
vn=a.get_list("Version",[["ref_doctype","=","Salary Structure Assignment"],["docname","=",ssa]])[0]["name"]
sh("sysadmin: one Version by name (REST)",lambda:"8888888" in sa1.get("Version",vn)["data"])
sh("sysadmin: Desk getdoc",lambda:sa1._check(sa1.s.get(sa1.base+"/api/method/frappe.desk.form.load.getdoc",params={"doctype":"Version","name":vn})) and "opened")
r=sa1.s.post(sa1.base+"/api/method/frappe.desk.reportview.export_query",data={"doctype":"Version","file_format_type":"CSV","fields":json.dumps(["`tabVersion`.`name`","`tabVersion`.`data`"]),"filters":json.dumps([["Version","docname","=",ssa]]),"title":"v"})
print("sysadmin: export CSV ->",r.status_code,"8888888" in r.text,r.text[:120] if r.status_code!=200 else "")
for k in ("sysadmin","chief_all"):
    vis={}
    for r in U[k].get_list("Version",[],["ref_doctype"]): vis[r["ref_doctype"]]=vis.get(r["ref_doctype"],0)+1
    print(k,"sees history of:",vis)
print("=== G46")
t=U["accountant_tb2"]
def em(rows): return len(rows),str(rows)[:260]
sh("tb2 accountant: User list",lambda:em(t.get_list("User",[],["name","full_name"])))
sh("  with phone/last login/ip",lambda:em(t.get_list("User",[],["name","mobile_no","last_ip","last_login"])))
sh("  search_link",lambda:em(t.call("frappe.desk.search.search_link",doctype="User",txt="sys")))
sh("  mentions",lambda:em(t.call("frappe.desk.search.get_names_for_mentions",search_term="s",page_length=50)))
sh("  get_user_info_for_viewers",lambda:t.call("frappe.desk.form.load.get_user_info_for_viewers",users=["director@policy.test","cfo@policy.test","Administrator"]))
sh("  open User doc",lambda:t.get("User","cfo@policy.test"))
sh("  Contact list",lambda:em(t.get_list("Contact",[],["name","email_id","mobile_no","user"])))
sh("plain (no role): User list",lambda:em(U["plain"].get_list("User",[],["name"])))
sh("plain: mentions",lambda:em(U["plain"].call("frappe.desk.search.get_names_for_mentions",search_term="c",page_length=50)))
sh("plain: Contact",lambda:em(U["plain"].get_list("Contact",[],["name"])))
sh("guest: viewers",lambda:Frappe(user=None).call("frappe.desk.form.load.get_user_info_for_viewers",users=["cfo@policy.test"]))
