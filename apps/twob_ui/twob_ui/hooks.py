app_name = "twob_ui"
app_title = "2B"
app_publisher = "2B"
app_description = "2B UI: brand theme, workspaces and home dashboard on Frappe Desk"
app_email = "dev@2b.local"
app_license = "LicenseRef-2B-pending-D2"

# The UI holds no rights and no business rule. Rights come from twob_core (policy, company scope,
# approvals); this app only shows what the signed-in user may already read or do.
required_apps = ["frappe/erpnext", "twob_core", "twob_uz"]

add_to_apps_screen = [
	{
		"name": app_name,
		"logo": "/assets/twob_ui/images/2b-logo.svg",
		"title": app_title,
		"route": "/desk/twob-home",
		"sequence_id": 0,
	}
]

app_include_css = ["/assets/twob_ui/css/twob_ui.css"]
app_include_js = ["/assets/twob_ui/js/twob_ui.js"]
app_include_icons = ["/assets/twob_ui/icons/twob-icons.svg"]

after_install = "twob_ui.setup.after_install"
after_migrate = "twob_ui.setup.after_migrate"
