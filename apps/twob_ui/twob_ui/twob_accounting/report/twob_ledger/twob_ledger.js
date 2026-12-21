// 2B ledger filters. The company list holds only the companies the reader may open.
frappe.query_reports["TwoB Ledger"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", reqd: 1,
			default: frappe.defaults.get_user_default("Company") },
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", reqd: 1,
			default: frappe.datetime.month_start() },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", reqd: 1, default: frappe.datetime.get_today() },
		{ fieldname: "account", label: __("Account"), fieldtype: "Link", options: "Account",
			get_query: () => ({ filters: { company: frappe.query_report.get_filter_value("company") } }) },
		{ fieldname: "voucher_type", label: __("Voucher Type"), fieldtype: "Link", options: "DocType" },
		{ fieldname: "voucher_no", label: __("Voucher No"), fieldtype: "Data" },
	],
};
