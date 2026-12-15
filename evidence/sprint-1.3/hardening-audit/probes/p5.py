exec(open("/private/tmp/claude-501/s/566968045456/scratchpad/hp/lib.py").read())
import subprocess
a=Frappe(); sa1,sa2=Frappe("sysadmin@policy.test",PWD),Frappe("sysadmin2@policy.test",PWD)
def st(t):
    x=a.get("TwoB Security Settings","TwoB Security Settings"); print(f"[{t}]",x["activation_status"],"| list rows",len(x["stock_operations"]),"| ACTIVE list",len(json.loads(x["active_config"])["stock_operations"]),"| changed by",x.get("pending_changed_by"))
st("after wizard, before migrate"); print("approval rules on site:",len(a.get_list("TwoB Approval Rule")))
ws=mk(sa1,sa2,"ws",*USERS["ws"]); wm=mk(sa1,sa2,"wm",*USERS["wm"])
ensure(a,"Item",[["name","=","P-STOCK"]],{"item_code":"P-STOCK","item_name":"Policy stock item","item_group":"Products","stock_uom":"Nos","is_stock_item":1,"valuation_rate":10000})
def se(c,t,q,sub=True):
    d={"doctype":"Stock Entry","stock_entry_type":t,"company":COMPANY,"items":[{"item_code":"P-STOCK","qty":q,"basic_rate":10000,("s_warehouse" if t=="Material Issue" else "t_warehouse"):"Stores - TBT"}]}
    n=c.insert(d)["name"]
    if sub: c.submit("Stock Entry",n)
    x=a.get("Stock Entry",n); return n,"docstatus",x["docstatus"],"GL rows",len(gl(a,n)),"value",x["total_outgoing_value"] or x["total_incoming_value"]
sh("staff posts Material Receipt",lambda:se(ws,"Material Receipt",1000))
sh("staff POSTS write-off (Material Issue), alone, no approval",lambda:se(ws,"Material Issue",500))
print(subprocess.run(["docker","exec","twob-dev-backend-1","bench","--site",SITE,"migrate"],capture_output=True,text=True).returncode)
st("after migrate")
sh("staff POSTS write-off after migrate (pending)",lambda:se(ws,"Material Issue",100))
print(bench_execute(SITE,"twob_core.setup.demo.install_reference_rules",company=COMPANY)[-200:])
sh("staff DRAFTS write-off, rules installed, list pending",lambda:se(ws,"Material Issue",1,False))
sh("staff POSTS write-off, rules installed",lambda:se(ws,"Material Issue",1))
sh("activation by second person",lambda:activate(sa1,"TwoB Security Settings","TwoB Security Settings")); st("activated")
sh("staff drafts write-off after activation",lambda:se(ws,"Material Issue",1,False))
sh("staff drafts Material Receipt after activation",lambda:se(ws,"Material Receipt",1,False))
sh("Stock Reconciliation draft by staff",lambda:ws.insert({"doctype":"Stock Reconciliation","company":COMPANY,"purpose":"Stock Reconciliation","items":[{"item_code":"P-STOCK","warehouse":"Stores - TBT","qty":1,"valuation_rate":10000}]})["name"])
