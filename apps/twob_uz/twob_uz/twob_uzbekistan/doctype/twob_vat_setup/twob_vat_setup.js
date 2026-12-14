// VAT setup: choose the two accounts, or create them in a chart that has none
frappe.ui.form.on("TwoB VAT Setup", {
	setup(frm) {
		const only = (root_type) => () => ({ filters: { company: frm.doc.company, account_type: "Tax", root_type, is_group: 0, disabled: 0 } });
		frm.set_query("output_account", only("Liability"));
		frm.set_query("input_account", only("Asset"));
	},
	refresh(frm) {
		if (!frm.is_new() || !frappe.model.can_create("Account")) return;
		frm.add_custom_button(__("Create VAT accounts"), () => {
			if (!frm.doc.company) return frappe.msgprint(__("Select the company first."));
			frappe.call({ method: "twob_uz.vat.setup.create_accounts", type: "POST", freeze: true, args: { company: frm.doc.company } })
				.then((r) => r.message && frm.set_value(r.message));
		});
	},
});
