// Шахматка: debit accounts in rows, credit accounts in columns; a click on an amount opens its documents.
frappe.query_reports["TwoB Correspondence Sheet"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", reqd: 1,
			default: frappe.defaults.get_user_default("Company") },
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", reqd: 1, default: frappe.datetime.month_start() },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", reqd: 1, default: frappe.datetime.month_end() },
		{ fieldname: "account", label: __("Account"), fieldtype: "Link", options: "Account",
			get_query: () => ({ filters: { company: frappe.query_report.get_filter_value("company") } }) },
	],
	// Links are built from the filters in force; the server checks the rights of the report they open.
	open(report, extra) {
		const keep = ["company", "from_date", "to_date"];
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
			return data.account ? `<a href="${this.open("TwoB Account Card", { account: data.account })}">${text.replace(/<\/?a[^>]*>/g, "")}</a>` : "";
		}
		if (column.credit_account === undefined) return data.is_total || column.fieldname === "total" ? `<b>${text}</b>` : text;
		if (value === undefined || value === null) return "";
		if (data.is_total) return `<b>${text}</b>`;
		const extra = {};
		if (data.account) extra.debit_account = data.account;
		if (column.credit_account) extra.credit_account = column.credit_account;
		return `<a href="${this.open("TwoB Correspondence Entries", extra)}">${text}</a>`;
	},
};
