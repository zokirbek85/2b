"""G56 technical proof (L8). Installed on ui-run1.localhost only; `before_install` refuses every other site.

A separate app, so that no hook of it exists on a site where it is not installed. It lies inside
apps/twob_core because that directory is already on the Python path of all dev containers. Where the
final solution lives is decision L7."""

app_name = "twob_ledger"
app_title = "2B Ledger archive (G56 proof)"
app_publisher = "2B"
app_description = "Unchangeable copy of ledger rows that ERPNext replaces; control of late stock entries"
app_email = "dev@2b.local"
app_license = "LicenseRef-2B-pending-D2"
required_apps = ["frappe/erpnext", "twob_core"]

before_install = "twob_ledger.archive.before_install"
after_install = "twob_ledger.archive.protect"
after_migrate = "twob_ledger.archive.protect"
before_uninstall = "twob_ledger.archive.unprotect"

extend_doctype_class = {"Repost Item Valuation": "twob_ledger.runs.RecordedRepost"}

_SOURCE = {
	"before_submit": "twob_ledger.late.on_before_submit",
	"before_cancel": "twob_ledger.late.on_before_cancel",
	"on_submit": "twob_ledger.late.forget_cause",
	"on_cancel": "twob_ledger.late.forget_cause",
}
doc_events = {
	dt: _SOURCE
	for dt in (
		"Purchase Receipt", "Purchase Invoice", "Delivery Note", "Sales Invoice", "Stock Entry",
		"Stock Reconciliation", "Subcontracting Receipt", "Asset Capitalization", "Landed Cost Voucher",
	)
}
doc_events["Repost Item Valuation"] = {"before_submit": "twob_ledger.late.on_repost_created"}

scheduler_events = {"hourly": ["twob_ledger.runs.settle"], "daily": ["twob_ledger.archive.daily_verify"]}
