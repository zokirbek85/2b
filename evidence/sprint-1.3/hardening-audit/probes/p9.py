exec(open("/private/tmp/claude-501/s/566968045456/scratchpad/hp/p1.py").read().split("a=Frappe()")[0])
import subprocess
a=Frappe(); W="frappe.desk.page.setup_wizard.setup_wizard."
sh("wizard with first user BEFORE 2B",lambda:a.call(W+"setup_complete",args={"language":"English","country":"Uzbekistan","timezone":"Asia/Tashkent","currency":"UZS","company_name":"2B Test Co","company_abbr":"TBT","chart_of_accounts":"Standard","fy_start_date":"2026-01-01","fy_end_date":"2026-12-31","full_name":"First User","email":"first@policy.test","password":"Wizard-Pass-9!"}))
for app in ("twob_core","twob_uz"): print("install",app,subprocess.run(["docker","exec","twob-dev-backend-1","bench","--site",SITE,"install-app",app],capture_output=True).returncode)
f=Frappe("first@policy.test","Wizard-Pass-9!"); a=Frappe()
roles=[r["role"] for r in a.get("User","first@policy.test")["roles"]]
print("first user roles after 2B:",len(roles),"System Manager" in roles,"Accounts Manager" in roles,[r for r in roles if r.startswith("2B")])
x=a.get("TwoB Security Settings","TwoB Security Settings"); print("stock list:",x["activation_status"],len(json.loads(x["active_config"])["stock_operations"]))
def je():
    acc=lambda t:f.get_list("Account",[["is_group","=",0],t],["name"],1)[0]["name"]
    c,e=acc(["account_type","=","Cash"]),acc(["root_type","=","Expense"])
    n=f.insert({"doctype":"Journal Entry","company":"2B Test Co","posting_date":"2026-12-10","accounts":[{"account":e,"debit_in_account_currency":5e8,"cost_center":"Main - TBT"},{"account":c,"credit_in_account_currency":5e8,"cost_center":"Main - TBT"}]})["name"]
    f.submit("Journal Entry",n); return n,f.get("Journal Entry",n)["docstatus"]
sh("first user posts Journal Entry 500 mln alone",je)
sh("first user adds salary right for Desk User",lambda:f.call("frappe.core.page.permission_manager.permission_manager.add",parent="Salary Slip",role="Desk User",permlevel=0))
