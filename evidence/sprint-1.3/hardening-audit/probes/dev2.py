import frappe
frappe.init("dev.localhost"); frappe.connect(); frappe.db.sql("set session transaction read only"); frappe.db.commit()
print("permlevel of 'All' rows:",frappe.db.sql("select parent,permlevel,`read`,if_owner from `tabCustom DocPerm` where role='All' and parent in ('Sales Invoice','POS Invoice','Request for Quotation','Expense Claim','Leave Application')"),frappe.db.sql("select parent,permlevel,`read` from tabDocPerm where role='All' and parent in ('Sales Invoice','Expense Claim','Leave Application','POS Invoice','Request for Quotation')"))
logs=["Version","Comment","Communication","Access Log","Activity Log","Error Log","Deleted Document","Prepared Report","View Log","Route History","File","Data Import","Notification Log","Permission Log","Email Queue","Scheduled Job Log","API Request Log","TwoB Approval Log","TwoB Approval Request","Contact","Address"]
from frappe.permissions import get_role_permissions
for u in ("sysadmin","coadmin","chief","cfo","accountant","auditor","hrs","ws"):
    e=u+"@policy.test"; print(u,[d for d in logs if get_role_permissions(frappe.get_meta(d),user=e).get("read")])
print("2B roles with no company limit (enabled users):",frappe.db.sql("""select h.role,count(distinct u.name) from `tabHas Role` h join tabUser u on u.name=h.parent and u.enabled=1 where h.role like '2B %%' and not exists(select 1 from `tabUser Permission` p where p.user=u.name and p.allow='Company') group by 1"""))
print("companies and active rules:",frappe.db.sql("select c.name,(select count(*) from `tabTwoB Approval Rule` r where r.company=c.name and r.enabled=1 and r.activation_status='Active') from tabCompany c"))
print("System Manager holders:",frappe.db.sql("select parent from `tabHas Role` where role='System Manager' and parenttype='User'"))
frappe.db.rollback()
