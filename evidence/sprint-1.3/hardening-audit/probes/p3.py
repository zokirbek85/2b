exec(open("/private/tmp/claude-501/s/566968045456/scratchpad/hp/p1.py").read().split("a=Frappe()")[0])
a=Frappe()
for act in ("Credential Change","Credential Change Refused"):
    print(act,a.get_list("TwoB Approval Log",[["action","=",act]],["reference_name","comment"]))
print("Installed Applications log:",a.get_list("TwoB Approval Log",[["reference_doctype","like","Installed App%"]],["action","reference_doctype","comment"]))
print("Version of Installed Applications:",a.get_list("Version",[["ref_doctype","like","Installed App%"]],["name"]))
print("Activity Log for victims:",a.get_list("Activity Log",[["user","like","sysadmin%"]],["subject","operation","status","creation"])[-6:])
