// Account card: a click on the document number opens the document.
frappe.query_reports["TwoB Account Card"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", reqd: 1,
			default: frappe.defaults.get_user_default("Company") },
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", reqd: 1, default: frappe.datetime.month_start() },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", reqd: 1, default: frappe.datetime.month_end() },
		{ fieldname: "account", label: __("Account"), fieldtype: "Link", options: "Account", reqd: 1,
			get_query: () => ({ filters: { company: frappe.query_report.get_filter_value("company") } }) },
		{ fieldname: "party_type", label: __("Counterparty type"), fieldtype: "Select", options: ["", "Customer", "Supplier", "Employee"],
			on_change: () => frappe.query_report.set_filter_value("party", "") },
		{ fieldname: "party", label: __("Counterparty"), fieldtype: "Dynamic Link",
			get_options: () => frappe.query_report.get_filter_value("party_type") },
		{ fieldname: "currency", label: __("Account currency"), fieldtype: "Link", options: "Currency" },
		{ fieldname: "cost_center", label: __("Business unit"), fieldtype: "Link", options: "Cost Center",
			get_query: () => ({ filters: { company: frappe.query_report.get_filter_value("company") } }) },
		{ fieldname: "show_cancelled", label: __("Show what was cancelled within the period"), fieldtype: "Check", default: 0 },
	],
	// Amounts without the currency sign and empty instead of zero, so that wide figures stay readable.
	amount(value, data, zero = "") {
		return `<div style="text-align:right">${value ? format_number(value, get_number_format(data.currency), 2) : zero}</div>`;
	},
	formatter(value, row, column, data, default_formatter) {
		const text = column.fieldtype === "Currency" && data ? this.amount(value, data, column.fieldname === "balance" ? "0" : "") : default_formatter(value, row, column, data);
		if (!data) return text;
		if (data.is_total) return `<b>${text}</b>`;
		return data.is_off ? `<span class="text-muted">${text}</span>` : text;
	},
};
