// Company chart: show what activation would do, before a second person activates it
frappe.ui.form.on("TwoB Company Chart", {
	setup(frm) {
		frm.set_query("chart_template", () => ({ filters: { activation_status: "Active", enabled: 1 } }));
	},
	refresh(frm) {
		if (frm.is_new() || frm.is_dirty() || frm.doc.activation_status === "Active") return;
		frm.add_custom_button(__("Check"), () => {
			frappe.call({ method: "twob_uz.charts.company_chart.preview", args: { name: frm.docname }, freeze: true }).then((r) => {
				const p = r.message, esc = frappe.utils.escape_html;
				const problems = p.problems.map((t) => `<li>${esc(t)}</li>`).join("");
				frappe.msgprint({
					title: __("What activation would do"),
					indicator: problems ? "red" : "green",
					message: `<p>${__("Accounts to create: {0}. Accounts to disable: {1}.", [p.create, p.disable])}</p>` +
						(problems ? `<p>${__("Activation is not possible yet:")}</p><ul>${problems}</ul>` : ""),
				});
			});
		});
	},
});
