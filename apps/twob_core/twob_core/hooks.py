from twob_core.policy_guard import REFUSED as _REFUSED

app_name = "twob_core"
app_title = "2B Core"
app_publisher = "2B"
app_description = "2B Core: roles, permission policy, approval engine, audit trail"
app_email = "dev@2b.local"
app_license = "LicenseRef-2B-pending-D2"
required_apps = ["frappe/erpnext"]

# Policy (roles, explicit least-privilege matrix, account/stock settings) is applied on every migrate.
before_install = "twob_core.setup.policy.before_install"
after_install = "twob_core.setup.policy.after_install"
before_migrate = "twob_core.setup.policy.ensure_roles"
after_migrate = "twob_core.setup.policy.after_migrate"

app_include_js = ["/assets/twob_core/js/twob_approval.js"]

# Administrator hardening: web access is refused unless site config twob_admin_web_access = "allow"
# (development and test sites); every such session is audited. Sessions start only from the login page.
on_login = "twob_core.credentials.on_login"
on_session_creation = "twob_core.access.on_session_creation"
auth_hooks = ["twob_core.credentials.refuse_foreign_keys", "twob_core.access.deny_admin_requests"]

scheduler_events = {
	"daily": ["twob_core.audit.daily_verify", "twob_core.policy_drift.scheduled_check"],
	# A5: MariaDB audit configuration drift (EVENT privilege, plugin variables)
	"hourly": ["twob_core.db_audit.scheduled_check"],
}

doc_events = {
	"*": {
		"validate": "twob_core.approvals.engine.on_validate",
		# ADR-0001 C3 + approval policy: checked early (before_submit) and again in on_submit, in the
		# same transaction, so a failure rolls back any ledger rows already written.
		# D18: Administrator never submits / posts / cancels business documents (checked first)
		"before_submit": [
			"twob_core.admin_policy.block_admin_business_action",
			"twob_core.approval.check_submit_allowed",
			"twob_core.approvals.engine.check_submit",
		],
		"on_submit": [
			"twob_core.approval.check_submit_allowed",
			"twob_core.approvals.engine.check_submit",
			"twob_core.emergency.audit_admin_write",
		],
		# D14: cancellation (reversal) of posted documents needs an approved Cancel request
		"before_cancel": ["twob_core.admin_policy.block_admin_business_action", "twob_core.approvals.engine.check_cancel"],
		"on_cancel": ["twob_core.approvals.engine.check_cancel", "twob_core.emergency.audit_admin_write"],
		"before_update_after_submit": "twob_core.admin_policy.block_admin_business_action",
		"on_update_after_submit": ["twob_core.approvals.engine.on_update_after_submit", "twob_core.emergency.audit_admin_write"],
		"on_update": "twob_core.emergency.audit_admin_write",  # D18: Administrator writes are recorded
		"on_trash": ["twob_core.guards.block_posted_delete", "twob_core.emergency.audit_admin_write"],
	},
	"Account": {
		"validate": "twob_core.guards.validate_account",
		"on_trash": "twob_core.guards.protect_account_delete",
	},
	"User": {
		"before_validate": "twob_core.credentials.guard_credentials",
		"validate": "twob_core.access.guard_user_roles",
		"on_update": "twob_core.credentials.log_change",
	},
	"Activity Log": {"before_insert": "twob_core.credentials.block_impersonation"},
	"User Permission": {
		"validate": "twob_core.access.guard_user_permission",
		"on_trash": "twob_core.access.guard_user_permission",
	},
	# G41: child rows saved with their User do not fire this; a row written on its own does
	"Has Role": {
		"before_validate": "twob_core.policy_guard.guard_role_rows",
		"validate": "twob_core.access.guard_role_row",
		"on_trash": ["twob_core.policy_guard.guard_role_rows", "twob_core.access.guard_role_row"],
	},
	"Salary Slip": {"before_submit": "twob_core.testing.on_slip_before_submit"},  # inert outside test sites
	"Stock Entry": {"validate": "twob_core.guards.validate_stock_scope"},
	"Stock Reconciliation": {"validate": "twob_core.guards.validate_stock_scope"},
	"Purchase Receipt": {"validate": "twob_core.guards.validate_stock_scope"},
	"Delivery Note": {"validate": "twob_core.guards.validate_stock_scope"},
}


def _guarded(function, *events):
	return dict.fromkeys(events or ("before_validate", "on_trash", "before_rename"), function)


_GUARD = "twob_core.policy_guard."
# G44: rights, roles, scripts, webhooks, ... change only through reviewed code
doc_events.update({dt: _guarded(_GUARD + "guard") for dt in _REFUSED})
doc_events.update({
	"Property Setter": _guarded(_GUARD + "guard_property_setter"),
	"Custom Field": _guarded(_GUARD + "guard_custom_field"),
	"Report": _guarded(_GUARD + "guard_report"),
	"DocShare": _guarded(_GUARD + "guard_share"),
	"System Settings": _guarded(_GUARD + "guard_system_settings", "before_validate"),
	"Website Settings": _guarded(_GUARD + "guard_website_settings", "before_validate"),
	"Scheduled Job Type": _guarded(_GUARD + "guard_scheduled_job"),
	# G50: the setup stays finished, the list of apps complete, sign-in with the own password only
	"Installed Applications": _guarded(_GUARD + "guard_setup_state"),
	"Installed Application": _guarded(_GUARD + "guard_setup_state"),
	"DefaultValue": _guarded(_GUARD + "guard_default"),
	"OAuth Bearer Token": _guarded("twob_core.credentials.guard_token"),
	"OAuth Authorization Code": _guarded("twob_core.credentials.guard_token"),
	"User Social Login": _guarded("twob_core.credentials.guard_token"),
	"LDAP Settings": _guarded("twob_core.credentials.guard_external_login"),
	"Social Login Key": _guarded("twob_core.credentials.guard_external_login"),
	"Email Account": _guarded("twob_core.mail_control.guard_email_account"),
	"Email Domain": _guarded("twob_core.mail_control.guard_email_domain"),
})

# G40, G43, G53: history, log and approval requests follow the document they are about; access records
# are limited to the companies of the reader
permission_query_conditions = {
	"TwoB Approval Log": "twob_core.company_scope.query_condition",
	"TwoB Approval Request": "twob_core.company_scope.query_condition",
	"Version": "twob_core.company_scope.query_condition",
	"TwoB Access Change": "twob_core.company_scope.query_condition",
	"User Permission": "twob_core.company_scope.query_condition",
}
has_permission = {
	"TwoB Approval Log": "twob_core.company_scope.has_permission",
	"TwoB Approval Request": "twob_core.company_scope.has_permission",
	"Version": "twob_core.company_scope.has_permission",
	"TwoB Access Change": "twob_core.company_scope.has_permission",
	"User Permission": "twob_core.company_scope.has_permission",
}

# B1: Frappe HR's partial bulk slip submission is replaced by the atomic, approval-gated 2B routine
override_doctype_class = {"Payroll Entry": "twob_core.overrides.payroll.TwoBPayrollEntry"}

# G45: reset links for accounts with roles
extend_doctype_class = {
	"User": "twob_core.credentials.UserCredentialControl",
	"Customize Form": "twob_core.policy_guard.CustomizeFormControl",  # G44
	"Email Queue": "twob_core.mail_control.SecretMail",  # G50: links are not kept in the queue
}

override_whitelisted_methods = {
	"erpnext.assets.doctype.asset.depreciation.scrap_asset": "twob_core.overrides.assets.scrap_asset",
	"frappe.desk.page.setup_wizard.setup_wizard.setup_complete": "twob_core.overrides.setup_wizard.setup_complete",
	"frappe.desk.page.setup_wizard.setup_wizard.initialize_system_settings_and_user":
		"twob_core.overrides.setup_wizard.initialize_system_settings_and_user",
	"frappe.core.page.permission_manager.permission_manager.add": "twob_core.policy_guard.permission_manager_add",
	"frappe.core.page.permission_manager.permission_manager.update": "twob_core.policy_guard.permission_manager_update",
	"frappe.core.page.permission_manager.permission_manager.remove": "twob_core.policy_guard.permission_manager_remove",
	"frappe.core.page.permission_manager.permission_manager.reset": "twob_core.policy_guard.permission_manager_reset",
}
