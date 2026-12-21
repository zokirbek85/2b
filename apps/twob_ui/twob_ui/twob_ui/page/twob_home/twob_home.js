// 2B home page. Every figure comes from twob_ui.api.home, which reads with the rights of the
// signed-in user. A figure without data says so; a figure the user may not read says so. Nothing
// here is a fixed or invented number.

frappe.pages["twob-home"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("TwoB Home"), single_column: true });
	new TwoBHome(page);
};

const FIGURES = [
	["cash", "Cash and bank", "wallet"],
	["receivables", "Receivables", "arrow-down-left"],
	["payables", "Payables", "arrow-up-right"],
	["stock", "Stock and inventories", "package"],
	["income", "Income", "trending-up"],
	["expense", "Expenses", "trending-down"],
	["result", "Financial result", "scale"],
];

class TwoBHome {
	constructor(page) {
		this.page = page;
		this.state = {};
		this.$body = $('<div class="twob-home"></div>').appendTo(page.main);
		page.set_secondary_action(__("Refresh"), () => this.load(), { icon: "refresh" });
		this.make_filters();
		this.load();
	}

	make_filters() {
		const p = this.page;
		this.f_company = p.add_field({ fieldname: "company", label: __("Company"), fieldtype: "Select",
			change: () => { this.state.cost_center = null; this.load({ company: this.f_company.get_value() }); } });
		this.f_cc = p.add_field({ fieldname: "cost_center", label: __("Business unit"), fieldtype: "Select",
			change: () => this.load({ cost_center: this.f_cc.get_value() || null }) });
		this.f_from = p.add_field({ fieldname: "from_date", label: __("From"), fieldtype: "Date",
			change: () => this.load({ from_date: this.f_from.get_value() }) });
		this.f_to = p.add_field({ fieldname: "to_date", label: __("To"), fieldtype: "Date",
			change: () => this.load({ to_date: this.f_to.get_value() }) });
	}

	load(change) {
		if (this.loading) return;
		Object.assign(this.state, change || {});
		this.loading = true;
		frappe.call({ method: "twob_ui.api.home", args: this.state })
			.then((r) => this.render(r.message))
			.always(() => (this.loading = false));
	}

	set_quiet(field, value, options) {
		if (options) field.df.options = options;
		field.refresh();
		field.$input && field.$input.val(value || "");
		field.value = value || "";
	}

	render(d) {
		if (!d || !d.company) {
			this.$body.html(`<div class="twob-empty">${__("No company is assigned to you. Ask your company administrator.")}</div>`);
			return;
		}
		Object.assign(this.state, { company: d.company, from_date: d.from_date, to_date: d.to_date, cost_center: d.cost_center });
		this.set_quiet(this.f_company, d.company, d.companies.join("\n"));
		this.set_quiet(this.f_cc, d.cost_center, ["", ...d.cost_centers].join("\n"));
		this.f_cc.toggle(d.cost_centers.length > 0);
		this.set_quiet(this.f_from, frappe.datetime.str_to_user(d.from_date));
		this.set_quiet(this.f_to, frappe.datetime.str_to_user(d.to_date));
		this.currency = d.currency;
		this.$body.html(`
			${this.header(d)}
			<div class="twob-figures">${FIGURES.map(([k, label, icon]) => this.figure(d.figures[k], label, icon)).join("")}</div>
			<div class="twob-columns">
				${this.approvals(d.approvals)}
				${this.recent(d.recent)}
			</div>
			${this.alerts(d.alerts)}
			<p class="twob-note">${__("Figures come from posted ledger entries (GL Entry) that you may read. Balances are at the end of the period; income and expenses are movements within it.")}</p>`);
	}

	header(d) {
		const tax = d.tax_id ? frappe.utils.escape_html(d.tax_id) : `<span class="twob-muted">${__("Not set up yet")}</span>`;
		const cc = d.cost_center ? frappe.utils.escape_html(d.cost_center) : __("All business units");
		return `<div class="twob-company">
			<div><div class="twob-company-name">${frappe.utils.escape_html(d.company)}</div>
			<div class="twob-company-meta">${__("TIN")}: ${tax} · ${__("Business unit")}: ${cc}</div></div>
			<div class="twob-period">${__("Period")}: ${frappe.datetime.str_to_user(d.from_date)} – ${frappe.datetime.str_to_user(d.to_date)}</div>
		</div>`;
	}

	money(v) {
		return format_currency(v, this.currency, 0);
	}

	figure(f, label, icon) {
		let value, cls = "";
		if (f.status === "ok") {
			value = this.money(f.value);
			if (f.value < 0) cls = "is-negative";
		} else if (f.status === "no_permission") {
			value = `<span class="twob-muted">${__("No access")}</span>`;
		} else {
			value = `<span class="twob-muted">${__("Not available")}</span>`;
		}
		const src = f.source ? `title="${frappe.utils.escape_html(__(f.source))}"` : "";
		return `<div class="twob-figure ${cls}" ${src}>
			<div class="twob-figure-label">${frappe.utils.icon(icon, "sm")} ${__(label)}</div>
			<div class="twob-figure-value">${value}</div>
		</div>`;
	}

	approvals(a) {
		const rows = a.items.map((r) => `<a class="twob-row" href="/desk/${frappe.router.slug(r.reference_doctype)}/${encodeURIComponent(r.reference_name)}">
			<span>${__(r.reference_doctype)} <b>${frappe.utils.escape_html(r.reference_name)}</b>
				<span class="twob-muted">· ${__("level {0} of {1}", [r.level, r.total_levels])}</span></span>
			<span class="twob-amount">${format_currency(r.amount, r.currency, 0)}</span></a>`).join("");
		const more = a.count > a.items.length
			? `<a class="twob-more" href="/desk/query-report/TwoB Pending Approvals">${__("All {0}", [a.count])}</a>` : "";
		return `<section class="twob-card">
			<h4>${__("Waiting for your approval")} <span class="twob-badge">${a.count}</span></h4>
			${rows || `<div class="twob-muted">${__("Nothing is waiting for you.")}</div>`}${more}
		</section>`;
	}

	recent(r) {
		let body;
		if (r.status === "no_permission") body = `<div class="twob-muted">${__("No access")}</div>`;
		else if (!r.items.length) body = `<div class="twob-muted">${__("Not available")}</div>`;
		else body = r.items.map((x) => `<a class="twob-row" href="/desk/${frappe.router.slug(x.voucher_type)}/${encodeURIComponent(x.voucher_no)}">
			<span>${__(x.voucher_type)} <b>${frappe.utils.escape_html(x.voucher_no)}</b>
				<span class="twob-muted">· ${frappe.datetime.str_to_user(x.posting_date)}</span></span>
			<span class="twob-amount">${this.money(x.amount)}</span></a>`).join("");
		return `<section class="twob-card"><h4>${__("Recent postings")}</h4>${body}</section>`;
	}

	alerts(list) {
		if (!list.length) return `<section class="twob-card twob-alerts"><h4>${__("Alerts")}</h4><div class="twob-muted">${__("No alerts.")}</div></section>`;
		const rows = list.map((x) => {
			const args = (x.args || []).map((v) => (typeof v === "string" ? __(v) : v));
			const amount = x.amount ? ` · ${this.money(x.amount)}` : "";
			const text = `${__(x.text, args)}${amount}`;
			const inner = `<span class="twob-dot is-${x.level}"></span><span>${text}</span>`;
			return x.route ? `<a class="twob-row twob-alert" href="/desk/${x.route}">${inner}</a>` : `<div class="twob-row twob-alert">${inner}</div>`;
		}).join("");
		return `<section class="twob-card twob-alerts"><h4>${__("Alerts")}</h4>${rows}</section>`;
	}
}
