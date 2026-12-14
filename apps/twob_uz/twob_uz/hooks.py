app_name = "twob_uz"
app_title = "2B Uzbekistan"
app_publisher = "2B"
app_description = "2B Uzbekistan: accounting frameworks, NAS chart, VAT, UZS, statutory reports"
app_email = "dev@2b.local"
app_license = "LicenseRef-2B-pending-D2"

# Apps
# ------------------

required_apps = ["frappe/erpnext", "twob_core"]

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "twob_uz",
# 		"logo": "/assets/twob_uz/logo.png",
# 		"title": "TwoB Uzbekistan",
# 		"route": "/twob_uz",
# 		"has_permission": "twob_uz.api.permission.has_app_permission",
# 	}
# ]

# The dock, the rail down the left of the desk, is a document rather than a hook. Author it in
# Manage Dock on a developer-mode site and press Export to App, and it is written to
# `twob_uz/dock/twob_uz/twob_uz.json` for git to carry. An app that ships none has no
# rail: its sidebar gets a switcher in the header instead.
#
# A companion app, one that extends a host app rather than standing on its own, says so with
# `mount_on` on that same record, and its entries are appended to the host's rail. Mounting keeps
# the companion off the apps screen, so it takes precedence over any add_to_apps_screen above.

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/twob_uz/css/twob_uz.css"
# app_include_js = "/assets/twob_uz/js/twob_uz.js"

# include js, css files in header of web template
# web_include_css = "/assets/twob_uz/css/twob_uz.css"
# web_include_js = "/assets/twob_uz/js/twob_uz.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "twob_uz/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_kanban_js = {"doctype" : "public/js/doctype_kanban.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "twob_uz/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# automatically load and sync documents of this doctype from downstream apps
# importable_doctypes = [doctype_1]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "twob_uz.utils.jinja_methods",
# 	"filters": "twob_uz.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "twob_uz.install.before_install"
after_install = ["twob_uz.utils.uzs.after_install", "twob_uz.frameworks.seed.after_install"]

# A1: framework registry records take effect only after activation by a second person
twob_dual_control = {
	"TwoB Accounting Framework": "twob_uz.frameworks.registry.framework_config",
	"TwoB Rule Set Version": "twob_uz.frameworks.registry.rule_version_config",
	"TwoB Framework Assignment": "twob_uz.frameworks.registry.assignment_config",
	"TwoB VAT Setup": "twob_uz.vat.setup.setup_config",  # A3
	"TwoB Chart Template": "twob_uz.charts.template.template_config",  # A2
	"TwoB Company Chart": "twob_uz.charts.company_chart.company_chart_config",
}
setup_wizard_complete = "twob_uz.utils.uzs.after_setup_wizard"

# Uninstallation
# ------------

# before_uninstall = "twob_uz.uninstall.before_uninstall"
# after_uninstall = "twob_uz.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "twob_uz.utils.before_app_install"
# after_app_install = "twob_uz.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "twob_uz.utils.before_app_uninstall"
# after_app_uninstall = "twob_uz.utils.after_app_uninstall"

# Build
# ------------------
# To hook into the build process

# after_build = "twob_uz.build.after_build"

# To hook into the build process of other apps
# The list of apps being built is passed as an argument

# after_app_build = "twob_uz.build.after_app_build"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "twob_uz.notifications.get_notification_config"

# Awesome Bar
# -----------
# Extra search results: list of dicts with label, description, route, index.
# route: ["List", "ToDo"], "/desk/docs/some/page", or "https://example.com"
# awesomebar_search = ["twob_uz.search.awesomebar_results"]

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
	"*": {
		# V5: UZS amount in words in uz-Latn / ru / en
		"validate": "twob_uz.utils.uzs.set_in_words",
	},
	# A1: the default Finance Book may not be the book of a parallel framework
	# A3: ERPNext's outdated 20 % VAT templates are disabled as soon as it creates them
	# A2: a statutory chart is not copied from another company
	"Company": {"validate": ["twob_uz.frameworks.registry.guard_company_default_book", "twob_uz.charts.guard.guard_company"],
	            "on_update": "twob_uz.vat.setup.on_company_update"},
	# A3: VAT rate by date, accounts and invoice checks
	"TwoB Rule Set Version": {"validate": ["twob_uz.vat.rules.validate_rule_version", "twob_uz.charts.template.validate_rule_version"],
	                          "on_update": "twob_uz.vat.rules.on_rule_version_update"},
	# A2: accounts of a company with a statutory chart stay consistent with it
	"Account": {"validate": "twob_uz.charts.guard.validate_account",
	            "on_trash": "twob_uz.charts.guard.protect_delete",
	            "after_rename": ["twob_uz.vat.setup.on_account_rename", "twob_uz.charts.guard.on_account_rename"]},
	"Sales Invoice": {"validate": "twob_uz.vat.guard.validate_invoice"},
	"Purchase Invoice": {"validate": "twob_uz.vat.guard.validate_invoice"},
}

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"twob_uz.tasks.all"
# 	],
# 	"daily": [
# 		"twob_uz.tasks.daily"
# 	],
# 	"hourly": [
# 		"twob_uz.tasks.hourly"
# 	],
# 	"weekly": [
# 		"twob_uz.tasks.weekly"
# 	],
# 	"monthly": [
# 		"twob_uz.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "twob_uz.install.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
# extend_doctype_class = {
# 	"Task": "twob_uz.custom.task.CustomTaskMixin"
# }

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "twob_uz.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "twob_uz.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["twob_uz.utils.before_request"]
# after_request = ["twob_uz.utils.after_request"]

# Job Events
# ----------
# before_job = ["twob_uz.utils.before_job"]
# after_job = ["twob_uz.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"twob_uz.auth.validate"
# ]

# on_social_login = "twob_uz.auth.on_social_login"

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []

