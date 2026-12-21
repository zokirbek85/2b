// 2B desk script: module status panels and the purchase invoice requisites warning.
// It changes no right and no rule: the server decides what a user may open or do.

frappe.provide("twob_ui");

// What each 2B module offers today and what is not built yet. Plain facts, kept in step with
// docs/product/2b-ui-demo.md. Shown on the module page, never as a button that does nothing.
twob_ui.STATUS = {
	"TwoB Buying": {
		ready: [
			"Purchase invoices: create, check, send for approval, approve or reject; posting to the ledger after the final approval.",
			"Suppliers and items.",
		],
		todo: [
			"Purchase orders and receipts work as in ERPNext; no 2B approval rule is set up for them.",
			"The requisites check (supplier TIN, invoice number and date) is a warning; making it mandatory waits for the Chief Accountant.",
		],
	},
	"TwoB Selling": {
		ready: ["Sales invoices, with approval above the amount of the company's rule.", "Customers."],
		todo: ["Electronic invoices are not connected.", "VAT on sales waits for the activation of the VAT rate (A3)."],
	},
	"TwoB Bank and Cash": {
		ready: ["Payments to suppliers, approved by the Chief Accountant."],
		todo: ["Bank statement import and bank connections are not built.", "Who may add or change bank accounts is still open (D30)."],
	},
	"TwoB Stock": {
		ready: ["Stock documents, with the 2B limits per warehouse operation."],
		todo: ["The home page shows stock only after the first stock posting."],
	},
	"TwoB Manufacturing": {
		ready: [],
		todo: ["Manufacturing is not built yet: cost allocation of cotton ginning (C1) and production rights come in phase 2."],
	},
	"TwoB Accounting": {
		ready: ["Journal entries with approval, chart of accounts, cost centers, the 2B ledger report.",
			"Trial balance (OSV), account card and correspondence sheet (C2, development version) from posted entries."],
		todo: [
			"A cancellation in a later month is shown in that month's turnover; the rule is provisional until the Chief Accountant confirms it.",
			"The NAS chart of accounts is a draft (A2, D26); until it is approved, ERPNext's standard chart is used.",
			"Period closing (D29) and the 37 financial document types of A4 are closed.",
		],
	},
	"TwoB Fixed Assets": {
		ready: ["Assets, with approval of acquisition, disposal and value adjustment."],
		todo: ["Uzbek depreciation rules are not set up."],
	},
	"TwoB Payroll": {
		ready: ["Payroll approval and posting in one step (local development only, D15)."],
		todo: [
			"Uzbek statutory payroll (income tax, social tax, pension) is not set up (G22).",
			"Frappe HR may be used only in development until the legal review (D2).",
		],
	},
	"TwoB Taxes": {
		ready: ["VAT setup register (draft, A3)."],
		todo: ["The VAT rate is a draft and not active; VAT rounding is provisional (D25).", "Tax returns and e-invoices are not built."],
	},
	"TwoB Reports": {
		ready: ["Trial balance (OSV), account card and correspondence sheet (C2, development version) from posted entries.",
			"2B ledger: the posted entries you may read.", "Approvals waiting for you."],
		todo: [
			"ERPNext's financial reports (general ledger, trial balance, balance sheet, profit and loss) are not open to 2B roles; opening them needs a decision of the Product Owner.",
			"Statutory forms (balance sheet, income statement) are not built yet.",
		],
	},
	"TwoB Approvals": {
		ready: ["Approval requests, the approval log that is never changed, and the approval rules (a rule changes only by two persons)."],
		todo: [],
	},
	"TwoB Company and Users": {
		ready: ["Company details; users and their access, changed by two administrators; disabling and enabling accounts."],
		todo: ["The TIN is shown on the home page once it is entered in the company details."],
	},
	"TwoB Settings": {
		ready: ["Security settings, accounting frameworks, rule sets and chart templates, all under dual control."],
		todo: ["Rule sets and chart templates are drafts awaiting verification by the Chief Accountant (A1, A2)."],
	},
};

twob_ui.status_html = function (status) {
	const list = (items) => items.map((t) => `<li>${__(t)}</li>`).join("");
	const ready = status.ready.length
		? `<div><b>${__("Works now")}</b><ul>${list(status.ready)}</ul></div>` : "";
	const todo = status.todo.length
		? `<div><b>${__("Not built yet")}</b><ul>${list(status.todo)}</ul></div>` : "";
	return `<div class="twob-status">${ready}${todo}</div>`;
};

twob_ui.show_status = function (tries = 0) {
	const route = frappe.get_route() || [];
	const name = route[0] === "Workspaces" ? route[route.length - 1] : null;
	const status = name && twob_ui.STATUS[name];
	$(".twob-status").remove();
	if (!status) return;
	const $target = $(".page-container:visible .layout-main-section, .page-container:visible .page-body").first();
	if (!$target.length || !$target.find(".ce-block, .codex-editor, .widget").length) {
		if (tries < 20) setTimeout(() => twob_ui.show_status(tries + 1), 150);
		return;
	}
	$target.prepend(twob_ui.status_html(status));
};

$(document).on("page-change", () => setTimeout(() => twob_ui.show_status(), 50));
frappe.router && frappe.router.on && frappe.router.on("change", () => setTimeout(() => twob_ui.show_status(), 50));

// Purchase invoice: show missing requisites before it is sent for approval. A warning only (PO
// decision of 2026-12-18); the server does not refuse a document for this.
frappe.ui.form.on("Purchase Invoice", {
	refresh(frm) {
		if (frm.doc.docstatus !== 0) return;
		const missing = [];
		if (!frm.doc.tax_id) missing.push(__("supplier TIN"));
		if (!frm.doc.bill_no) missing.push(__("supplier invoice number"));
		if (!frm.doc.bill_date) missing.push(__("supplier invoice date"));
		if (missing.length) {
			frm.dashboard.add_comment(__("Requisites missing: {0}. Check them before you send the invoice for approval.",
				[missing.join(", ")]), "yellow", true);
		}
	},
});
