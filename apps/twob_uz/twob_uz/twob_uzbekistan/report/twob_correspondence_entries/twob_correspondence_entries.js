// The documents behind one cell of the correspondence sheet. One empty account means
// "not determined"; both empty: every correspondence of the period.
frappe.query_reports["TwoB Correspondence Entries"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", reqd: 1,
			default: frappe.defaults.get_user_default("Company") },
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", reqd: 1, default: frappe.datetime.month_start() },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", reqd: 1, default: frappe.datetime.month_end() },
		{ fieldname: "debit_account", label: __("Debit account"), fieldtype: "Link", options: "Account",
			get_query: () => ({ filters: { company: frappe.query_report.get_filter_value("company") } }) },
		{ fieldname: "credit_account", label: __("Credit account"), fieldtype: "Link", options: "Account",
			get_query: () => ({ filters: { company: frappe.query_report.get_filter_value("company") } }) },
	],
	// Amounts without the currency sign and empty instead of zero, so that wide figures stay readable.
	amount(value, data, zero = "") {
		return `<div style="text-align:right">${value ? format_number(value, get_number_format(data.currency), 2) : zero}</div>`;
	},
	formatter(value, row, column, data, default_formatter) {
		const text = column.fieldtype === "Currency" && data ? this.amount(value, data) : default_formatter(value, row, column, data);
		return data && data.is_total ? `<b>${text}</b>` : text;
	},
};
