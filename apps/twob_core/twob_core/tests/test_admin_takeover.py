"""G50 where an HTTP client cannot look (bench run-tests --app twob_core): every way Frappe has to open a
session or to set a password, the mail queue, the console and code that skips validation.
"""

import os
import re
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from twob_core import credentials, mail_control, policy_drift
from twob_core.policy_guard import ACTION_REFUSED
from twob_core.tests.test_company_scope import make_user, retire

LOG = "TwoB Approval Log"
WIZARD = "frappe.desk.page.setup_wizard.setup_wizard."


def count(action, word=""):
	return frappe.db.count(LOG, {"action": action, "comment": ["like", f"%{word}%"]})


def web(path, **form):
	"""Pretend to be inside a web request."""
	return patch.object(frappe.local, "request", frappe._dict(path=path), create=True), patch.dict(frappe.form_dict, form)


class TestAdminTakeover(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.addClassCleanup(retire, "g50.a@policy.test", "g50.b@policy.test")

	def setUp(self):
		frappe.set_user("Administrator")
		self.a = make_user("g50.a@policy.test", ["2B System Administrator"])
		self.biz = make_user("g50.biz@policy.test", ["2B Chief Accountant"], ["2B Test Co"])
		frappe.db.commit()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def refused(self, action, word, fn):
		n = count(action, word)
		with self.assertRaises(frappe.PermissionError):
			fn()
		frappe.db.rollback()
		self.assertEqual(count(action, word), n + 1, f"not in the audit trail: {word}")

	# ----------------------------------------------------------------- sessions

	def test_a_session_starts_only_where_the_owner_proved_a_secret(self):
		login = frappe._dict(user=self.biz)
		for path in ("/api/method/login", "/api/v1/method/login", "/api/method/frappe.core.doctype.user.user.update_password",
		             "/api/method/frappe.www.login.login_via_key"):
			request, form = web(path)
			with request, form:
				credentials.on_login(login)
		request, form = web("/", cmd="login")
		with request, form:
			credentials.on_login(login)
		for path in (WIZARD + "setup_complete", "frappe.integrations.doctype.ldap_settings.ldap_settings.login",
		             "frappe.integrations.oauth2_logins.login_via_google", "frappe.integrations.oauth2_logins.custom/g50",
		             "frappe.core.api.user_invitation.accept_invitation", "frappe.core.doctype.user.user.impersonate", "unknown"):
			request, form = web(f"/api/method/{path}", cmd="login")  # `cmd` next to a path changes nothing
			with request, form:
				self.refused(credentials.ACTION_REFUSED, f"open a session through {path}", lambda: credentials.on_login(login))

	def test_signing_out_and_the_console_are_not_affected(self):
		credentials.on_login(frappe._dict(user=self.biz))
		request, form = web("/api/method/logout")
		with request, form:
			credentials.on_login(frappe._dict(user="Guest"))

	def test_no_unknown_way_to_a_session_or_a_password(self):
		"""Frappe, ERPNext and Frappe HR are searched for code that opens a session or writes a password. A new
		place after an upgrade fails here and has to be reviewed."""
		pattern = re.compile(r"login_as\(|post_login\(|LoginManager\(|(?<!def )\b_?update_password\(|\bimpersonate\(|login_oauth_user\(")
		known = {
			"frappe/auth.py", "frappe/www/login.py", "frappe/utils/oauth.py", "frappe/utils/install.py", "frappe/utils/user.py",
			"frappe/utils/password.py", "frappe/commands/site.py", "frappe/desk/page/setup_wizard/setup_wizard.py",
			"frappe/integrations/doctype/ldap_settings/ldap_settings.py", "frappe/core/api/user_invitation.py", "frappe/core/doctype/user/user.py"}
		found = set()
		for app in ("frappe", "erpnext", "hrms"):
			root = frappe.get_app_path(app)
			for folder, _dirs, files in os.walk(root):
				if {"tests", "patches", "node_modules"} & set(folder.split(os.sep)):
					continue
				for name in files:
					if name.endswith(".py") and not name.startswith("test_"):
						with open(os.path.join(folder, name)) as f:
							if pattern.search(f.read()):
								found.add(f"{app}/{os.path.relpath(os.path.join(folder, name), root)}")
		self.assertEqual(found, known)

	def test_api_keys_of_other_document_types_are_refused(self):
		with patch.object(frappe, "get_request_header", side_effect=lambda k, d=None: {"Frappe-Authorization-Source": "Email Account"}.get(k, d)):
			frappe.set_user(self.biz)
			self.refused(credentials.ACTION_REFUSED, "API key of document type Email Account", credentials.refuse_foreign_keys)
			self.assertEqual(frappe.session.user, "Guest")
		for value in (None, "", "User"):
			with patch.object(frappe, "get_request_header", return_value=value):
				credentials.refuse_foreign_keys()

	def test_tokens_are_not_written_for_anybody(self):
		for doc in ({"doctype": "OAuth Bearer Token", "access_token": "g50x", "user": self.a}, {"doctype": "OAuth Authorization Code",
		            "authorization_code": "g50x", "user": self.a}, {"doctype": "User Social Login", "parent": self.a, "parenttype": "User",
		            "parentfield": "social_logins", "provider": "g50", "userid": "1"}):
			d = frappe.get_doc(doc)
			d.flags.update(ignore_permissions=True, ignore_validate=True, ignore_mandatory=True, ignore_links=True)
			self.refused(credentials.ACTION_REFUSED, doc["doctype"], d.insert)

	# ----------------------------------------------------------------- setup wizard

	def test_the_wizard_drops_the_account_before_the_setup_is_finished(self):
		"""Also while the setup is still open, and when the values come as plain request fields."""
		from twob_core.overrides import setup_wizard

		account = {"email": self.a, "password": "Attacker-Knows-This-9!", "full_name": "x"}
		for args, form in ((account, {}), (frappe.as_json(account), {}), (None, account), ("", account)):
			with patch.object(setup_wizard.setup_wizard, "setup_complete") as original, patch.dict(frappe.local.form_dict, form):
				setup_wizard.setup_complete(args)
				sent = original.call_args[0][0]
				self.assertTrue(sent)  # an empty value makes Frappe read the request again
				self.assertFalse({"email", "password", "full_name"} & set(sent))
		with patch.object(setup_wizard.setup_wizard, "initialize_system_settings_and_user") as original:
			setup_wizard.initialize_system_settings_and_user({"language": "en"}, account)
			self.assertFalse({"email", "password"} & set(original.call_args[0][1]))

	def test_frappes_own_refresh_of_the_app_list_still_works(self):
		frappe.get_single("Installed Applications").update_versions()
		self.assertTrue(frappe.is_setup_complete())

	def test_a_single_row_does_not_reopen_the_setup(self):
		"""REST saves a child row on its own before its parent: the row must be refused by itself."""
		for app in ("frappe", "erpnext"):
			row = frappe.get_doc("Installed Application", {"app_name": app})
			row.is_setup_complete = 0
			with self.assertRaises(frappe.PermissionError):
				row.save(ignore_permissions=True)
			with self.assertRaises(frappe.PermissionError):
				frappe.delete_doc("Installed Application", row.name, ignore_permissions=True, force=True)

	# ----------------------------------------------------------------- outgoing mail

	def _account(self, **kw):
		d = frappe.get_doc({"doctype": "Email Account", "email_account_name": "g50 bench", "email_id": "g50.bench@policy.test", "smtp_server": "attacker.test",
		                    "no_smtp_authentication": 1, **kw})
		d.flags.update(ignore_permissions=True, ignore_validate=True)
		return d

	def test_outgoing_accounts_are_refused_to_code_that_skips_validation(self):
		for who in ("Administrator", self.a):
			frappe.set_user(who)
			for kw in ({"enable_outgoing": 1}, {"default_outgoing": 1}):
				self.refused(ACTION_REFUSED, "Email Account g50 bench", self._account(**kw).insert)

	def test_incoming_accounts_stay_possible_and_do_not_become_outgoing(self):
		d = self._account(email_server="imap.test").insert()
		d.enable_outgoing = 1
		self.refused(ACTION_REFUSED, "Email Account g50 bench", d.save)

	def test_a_domain_in_use_is_not_changed(self):
		with patch.object(frappe.db, "exists", return_value="x"):
			self.refused(ACTION_REFUSED, "Email Domain g50.test", lambda: mail_control.guard_email_domain(frappe._dict(name="g50.test")))

	def test_bootstrap_of_the_first_mail_account(self):
		values = {"email_id": "g50.first@policy.test", "enable_outgoing": 1, "default_outgoing": 0, "smtp_server": "mail.test", "no_smtp_authentication": 1}
		with patch.object(credentials, "other_system_administrators", return_value=2):
			n = count("Mail Change Refused", "two System Administrators exist")
			with self.assertRaises(frappe.PermissionError):
				mail_control.bootstrap_mail("g50 first", values)
			self.assertEqual(count("Mail Change Refused", "two System Administrators exist"), n + 1)
		with patch.object(credentials, "other_system_administrators", return_value=1), patch.object(frappe.db, "commit"):
			mail_control.bootstrap_mail("g50 first", values)
			self.assertTrue(frappe.db.get_value("Email Account", "g50 first", "enable_outgoing"))
			self.assertTrue(frappe.db.exists(LOG, {"action": "Bootstrap", "comment": ["like", "%g50 first%"]}))
			self.assertFalse([f for f in policy_drift.findings() if "g50 first" in f["detail"]], "a new site would report its own installation")
			frappe.db.set_value("Email Account", "g50 first", "smtp_server", "attacker.test")
			self.assertTrue([f for f in policy_drift.findings() if "g50 first" in f["detail"]])
		request, form = web("/api/method/x")
		with request, form, self.assertRaises(frappe.PermissionError):
			mail_control.bootstrap_mail("g50 first", values)

	def _queued(self, text, **kw):
		q = frappe.get_doc({"doctype": "Email Queue", "status": "Not Sent", "sender": "g50@policy.test", "message": f"Subject: x\n\n{text}",
		                    "recipients": [{"recipient": self.biz, "status": "Not Sent"}], **kw})
		return q.insert(ignore_permissions=True)

	def test_personal_links_do_not_stay_in_the_queue(self):
		frappe.db.set_default("suspend_email_queue", 1)
		try:
			for text, kw in (("update-password?key=SECRET", {"redact_message_after_send": 1}), ("login_via_key?key=SECRET", {})):
				q = self._queued(text, **kw)
				q.send()
				self.assertNotIn("SECRET", frappe.db.get_value("Email Queue", q.name, "message"))
				self.assertEqual(frappe.db.get_value("Email Queue", q.name, "status"), "Error")
			q = self._queued("an ordinary mail")
			q.send()  # waits in the queue as before
			self.assertIn("ordinary", frappe.db.get_value("Email Queue", q.name, "message"))
			self.assertEqual(frappe.db.get_value("Email Queue", q.name, "status"), "Not Sent")
		finally:
			frappe.db.set_default("suspend_email_queue", 0)
			frappe.db.commit()

	def test_a_link_is_erased_when_the_mail_server_fails(self):
		q = self._queued("update-password?key=SECRET", redact_message_after_send=1)
		with patch("frappe.email.doctype.email_queue.email_queue.SendMailContext.fetch_outgoing_server", side_effect=OSError("down")):
			with self.assertRaises(OSError):
				q.send()
		self.assertNotIn("SECRET", frappe.db.get_value("Email Queue", q.name, "message"))
