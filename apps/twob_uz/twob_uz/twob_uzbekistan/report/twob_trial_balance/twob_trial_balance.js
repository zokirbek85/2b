// ОСВ: a click on an account opens its card for the same period.
frappe.query_reports["TwoB Trial Balance"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", reqd: 1,
			default: frappe.defaults.get_user_default("Company") },
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", reqd: 1, default: frappe.datetime.month_start() },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", reqd: 1, default: frappe.datetime.month_end() },
		{ fieldname: "from_account", label: __("From account"), fieldtype: "Link", options: "Account",
			get_query: () => ({ filters: { company: frappe.query_report.get_filter_value("company") } }) },
		{ fieldname: "to_account", label: __("To account"), fieldtype: "Link", options: "Account",
			get_query: () => ({ filters: { company: frappe.query_report.get_filter_value("company") } }) },
		{ fieldname: "party_type", label: __("Counterparty type"), fieldtype: "Select", options: ["", "Customer", "Supplier", "Employee"],
			on_change: () => frappe.query_report.set_filter_value("party", "") },
		{ fieldname: "party", label: __("Counterparty"), fieldtype: "Dynamic Link",
			get_options: () => frappe.query_report.get_filter_value("party_type") },
		{ fieldname: "currency", label: __("Account currency"), fieldtype: "Link", options: "Currency" },
		{ fieldname: "cost_center", label: __("Business unit"), fieldtype: "Link", options: "Cost Center",
			get_query: () => ({ filters: { company: frappe.query_report.get_filter_value("company") } }) },
		{ fieldname: "separate_parties", label: __("Debit and credit balances of counterparties separately"), fieldtype: "Check", default: 1 },
		{ fieldname: "show_groups", label: __("Subtotals by account groups"), fieldtype: "Check", default: 1 },
		{ fieldname: "show_parties", label: __("Show counterparties"), fieldtype: "Check", default: 0 },
	],
	tree: true,
	name_field: "account",
	parent_field: "parent_account",
	initial_depth: 5,
	// Links are built from the filters in force; the server checks the rights of the report they open.
	open(report, extra) {
		const keep = ["company", "from_date", "to_date", "party_type", "party", "currency", "cost_center"];
		const f = {};
		keep.forEach((k) => { const v = frappe.query_report.get_filter_value(k); if (v) f[k] = v; });
		return `/desk/query-report/${encodeURIComponent(report)}?${new URLSearchParams({ ...f, ...extra })}`;
	},
	// Amounts without the currency sign and empty instead of zero, so that wide figures stay readable.
	amount(value, data, zero = "") {
		return `<div style="text-align:right">${value ? format_number(value, get_number_format(data.currency), 2) : zero}</div>`;
	},
	formatter(value, row, column, data, default_formatter) {
		const text = column.fieldtype === "Currency" && data ? this.amount(value, data) : default_formatter(value, row, column, data);
		if (!data) return text;
		if (column.fieldname === "account") {
			if (!data.account || data.is_party) return "";
			const extra = { account: data.account };
			const label = frappe.utils.escape_html(data.account_number || data.account);
			return `<a href="${this.open("TwoB Account Card", extra)}"${data.is_group ? ' style="font-weight:600"' : ""}>${label}</a>`;
		}
		return data.is_total || data.is_group ? `<b>${text}</b>` : text;
	},
};
