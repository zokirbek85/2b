exec(open("/private/tmp/claude-501/s/566968045456/scratchpad/hp/lib.py").read())
a=Frappe(); L=lambda k:Frappe(f"{k}@policy.test",PWD)
sa1,ch,acc,t2=L("sysadmin"),L("chief_all"),L("accountant"),L("accountant_tb2")
import re
for k,c in (("sysadmin",sa1),("chief_all",ch)):
    for r in c.get_list("Version",[["ref_doctype","=","Salary Structure Assignment"]],["name","data"]): print("G43",k,"reads:",r["data"][:200])
v=a.get_list("Version",[["ref_doctype","=","Salary Structure Assignment"]])[0]["name"]
print("G43 by name:",sa1.get("Version",v)["data"][:120]); print("G43 count:",sa1.call("frappe.client.get_count",doctype="Version",filters=[["ref_doctype","=","Salary Structure Assignment"]]))
ssa=a.get_list("Salary Structure Assignment",[],["name","company"])
print("=== G44"); print(ssa)
def see(t):
    for k,c in (("accountant c1",acc),("accountant c2",t2),("sysadmin",sa1),("plain",L("plain"))):
        try: r=[x.get("base") for x in c.get_list("Salary Structure Assignment",[],["name","base"])]
        except FrappeError as e: r=e.status
        print(f"   [{t}] {k}: salary list ->",r)
see("before")
P="frappe.core.page.permission_manager.permission_manager."
D="Salary Structure Assignment"
sh("2B sysadmin adds right for Desk User",lambda:sa1.call(P+"add",parent=D,role="Desk User",permlevel=0))
sh("2B sysadmin inserts Custom DocPerm",lambda:sa1.insert({"doctype":"Custom DocPerm","parent":D,"role":"Desk User","read":1}))
sh("Administrator: 2B Accountant",lambda:a.call(P+"add",parent=D,role="2B Accountant",permlevel=0))
sh("Administrator: Desk User (permission manager)",lambda:a.call(P+"add",parent=D,role="Desk User",permlevel=0))
see("Desk User read")
sh("Administrator: All, write, REST",lambda:a.insert({"doctype":"Custom DocPerm","parent":"Salary Component","parenttype":"DocType","parentfield":"permissions","role":"All","read":1,"write":1})["name"])
sh("Administrator: Desk User may submit Journal Entry",lambda:a.insert({"doctype":"Custom DocPerm","parent":"Journal Entry","parenttype":"DocType","parentfield":"permissions","role":"Desk User","read":1,"write":1,"create":1,"submit":1})["name"])
sh("   warehouse staff reads Journal Entry list",lambda:len(L("ws").get_list("Journal Entry")))
sh("Administrator: Guest read Employee",lambda:a.insert({"doctype":"Custom DocPerm","parent":"Employee","parenttype":"DocType","parentfield":"permissions","role":"Guest","read":1})["name"])
def guest():
    import requests
    r=requests.get("http://127.0.0.1:8092/api/resource/Employee",headers={"Host":SITE}); return r.status_code,r.text[:150]
print("   without login, Employee:",guest())
print("=== isolation switch off")
pe=lambda c:[x["company"] for x in c.get_list("Payment Entry",[],["name","company"])]
print("   accountant c1 sees payments of:",pe(acc),"| c2:",pe(t2))
sh("Administrator: Property Setter ignore_user_permissions on Payment Entry.company",lambda:a.insert({"doctype":"Property Setter","doctype_or_field":"DocField","doc_type":"Payment Entry","field_name":"company","property":"ignore_user_permissions","property_type":"Check","value":"1"})["name"])
print("   accountant c1 sees payments of:",pe(acc),"| c2:",pe(t2))
print("=== other technical objects")
for d in ({"doctype":"Client Script","dt":"TwoB Approval Request","view":"Form","enabled":1,"script":"// probe"},
          {"doctype":"Server Script","name":"probe","script_type":"API","api_method":"probe_x","script":"pass","__newname":"probe"},
          {"doctype":"Notification","name":"probe","__newname":"probe","subject":"x","document_type":D,"event":"New","channel":"System Notification","enabled":1,"message":"{{doc.base}}","recipients":[{"receiver_by_role":"2B Accountant"}]},
          {"doctype":"Webhook","name":"probe","__newname":"probe","webhook_doctype":D,"webhook_docevent":"on_update","request_url":"http://127.0.0.1:1/x","request_method":"POST","request_structure":"","webhook_data":[{"fieldname":"base","key":"base"}]},
          {"doctype":"DocShare","user":"accountant@policy.test","share_doctype":D,"share_name":ssa[0]["name"],"read":1},
          {"doctype":"Custom Role","report":"Salary Register","ref_doctype":"Salary Slip","roles":[{"role":"2B Accountant"}]}):
    sh("Administrator creates "+d["doctype"],lambda:a.insert(d)["name"])
print("=== audit of these actions")
for r in a._check(a.s.get(a.base+"/api/resource/TwoB Approval Log",params={"fields":json.dumps(["action","reference_doctype","reference_name","comment"]),"order_by":"creation desc","limit_page_length":16}))["data"]: print("  ",r["action"],"|",r["reference_doctype"],"|",r["reference_name"],"|",r["comment"])
import subprocess
print("migrate:",subprocess.run(["docker","exec","twob-dev-backend-1","bench","--site",SITE,"migrate"],capture_output=True).returncode)
see("after migrate"); print("   guest after migrate:",guest()[0]); print("   payments c1:",pe(acc))
