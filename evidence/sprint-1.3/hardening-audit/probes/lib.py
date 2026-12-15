exec(open("/private/tmp/claude-501/s/566968045456/scratchpad/hp/p1.py").read().split("a=Frappe()")[0])
from policy_lib import *
from frappe_client import SITE
def mk(sa1,sa2,key,roles,perms):
    e=f"{key}@{DOMAIN}"
    if not sa1.exists("User",[["name","=",e]]):
        sa1.insert({"doctype":"User","email":e,"first_name":key,"send_welcome_email":0,"user_type":"System User"})
        access_change(sa1,sa2,e,add_roles=roles,add_permissions=[{"allow":x,"for_value":v} for x,vs in perms.items() for v in vs])
        own_password(e)
    return Frappe(e,PWD)
