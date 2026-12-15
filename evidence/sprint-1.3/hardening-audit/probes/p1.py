import sys,os,json
sys.path.insert(0,"tests/lib")
from frappe_client import Frappe,FrappeError,SITE
from policy_lib import bench_execute,PWD
def sh(title,fn):
    try: r=fn(); print("OK  ",title,"->",str(r)[:400])
    except FrappeError as e: print("FAIL",title,"->",e.status,e.exc_type,e.message[:400].replace("\n"," "))
    except AssertionError as e: print("FAIL",title,"->",str(e)[-400:])
a=Frappe()
print("stock entry types:",len(a.get_list("Stock Entry Type")))
def st():
    s=a.get("TwoB Security Settings","TwoB Security Settings")
    print("settings:",s["activation_status"],"pending by",s.get("pending_changed_by"),"rows",len(s["stock_operations"]),"active:",s["active_config"].replace("\n",""))
st()
for k in ("sysadmin","sysadmin2"): sh("bootstrap "+k,lambda:bench_execute(SITE,"twob_core.access.bootstrap_admin",email=k+"@policy.test",first_name=k,password=PWD))
sa=Frappe("sysadmin@policy.test",PWD)
sh("plain user",lambda:sa.insert({"doctype":"User","email":"plain@policy.test","first_name":"plain","send_welcome_email":0,"new_password":PWD,"user_type":"System User"})["name"])
W="frappe.desk.page.setup_wizard.setup_wizard."
base={"language":"English","country":"Uzbekistan","timezone":"Asia/Tashkent","currency":"UZS","company_name":"2B Test Co","company_abbr":"TBT","chart_of_accounts":"Standard","fy_start_date":"2026-01-01","fy_end_date":"2026-12-31"}
sh("G47 wizard by Administrator with a NEW first user",lambda:a.call(W+"setup_complete",args={**base,"full_name":"First User","email":"first@policy.test","password":"Wizard-Pass-9!"}))
print("first user exists:",a.exists("User",[["name","=","first@policy.test"]]),"companies:",a.get_list("Company"))
print("setup complete:",a.get("System Settings","System Settings").get("setup_complete"))
def login(u,p):
    try: Frappe(u,p); return True
    except FrappeError: return False
for who in ("plain","sysadmin"):
    c=Frappe(who+"@policy.test",PWD)
    for label,args in (("no country",{"full_name":"x","email":"sysadmin2@policy.test","password":"Stolen-Pass-9!"}),("full",{**base,"full_name":"sysadmin2","email":"sysadmin2@policy.test","password":"Stolen-Pass-9!"})):
        sh(f"takeover: {who} runs setup_complete ({label})",lambda:c.call(W+"setup_complete",args=args))
        print("   stolen password works:",login("sysadmin2@policy.test","Stolen-Pass-9!"),"own:",login("sysadmin2@policy.test",PWD))
    for label,sd in (("no data",{}),("full",{"language":"en","country":"Uzbekistan","currency":"UZS","time_zone":"Asia/Tashkent"})):
        sh(f"takeover: {who} runs initialize_system_settings_and_user ({label})",lambda:c.call(W+"initialize_system_settings_and_user",system_settings_data=sd,user_data={"full_name":"sysadmin2","email":"sysadmin2@policy.test","password":"Stolen-Pass-9!"}))
        print("   stolen password works:",login("sysadmin2@policy.test","Stolen-Pass-9!"),"own:",login("sysadmin2@policy.test",PWD))
print("setup complete:",a.get("System Settings","System Settings").get("setup_complete"),"companies:",a.get_list("Company"))
st()
