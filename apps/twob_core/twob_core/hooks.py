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

# Administrator hardening: every Administrator web session is audited; refused when
# site config twob_admin_web_access = "deny"
on_session_creation = "twob_core.access.on_session_creation"
auth_hooks = ["twob_core.access.deny_admin_requests"]

scheduler_events = {
	"daily": ["twob_core.audit.daily_verify"],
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
	"User": {"validate": "twob_core.access.guard_user_roles"},
	"User Permission": {
		"validate": "twob_core.access.guard_user_permission",
		"on_trash": "twob_core.access.guard_user_permission",
	},
	"Custom DocPerm": {
		"validate": "twob_core.access.guard_policy_perms",
		"on_trash": "twob_core.access.guard_policy_perms",
	},
	"Role": {"validate": "twob_core.access.guard_policy_perms", "on_trash": "twob_core.access.guard_policy_perms"},
	"Salary Slip": {"before_submit": "twob_core.testing.on_slip_before_submit"},  # inert outside test sites
	"Stock Entry": {"validate": "twob_core.guards.validate_stock_scope"},
	"Stock Reconciliation": {"validate": "twob_core.guards.validate_stock_scope"},
	"Purchase Receipt": {"validate": "twob_core.guards.validate_stock_scope"},
	"Delivery Note": {"validate": "twob_core.guards.validate_stock_scope"},
}

# B1: Frappe HR's partial bulk slip submission is replaced by the atomic, approval-gated 2B routine
override_doctype_class = {"Payroll Entry": "twob_core.overrides.payroll.TwoBPayrollEntry"}

override_whitelisted_methods = {
	"erpnext.assets.doctype.asset.depreciation.scrap_asset": "twob_core.overrides.assets.scrap_asset",
}
