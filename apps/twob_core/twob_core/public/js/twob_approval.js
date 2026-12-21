// 2B approval panel on every governed form: status, history, request / approve / reject.
// Display and convenience only; all enforcement is server-side (twob_core.approvals.engine).
(function () {
	const API = "twob_core.approvals.engine.";
	const COLORS = { Pending: "orange", Approved: "green", Rejected: "red", Invalidated: "grey" };

	function history_html(h) {
		if (!h.length) return `<p class="text-muted">${__("No approval history.")}</p>`;
		const rows = h
			.map(
				(e) => `<tr><td>${frappe.datetime.str_to_user(e.timestamp)}</td><td>${__(e.action)}</td>
				<td>${e.level || ""}</td><td>${frappe.utils.escape_html(e.user || "")}</td>
				<td>${frappe.utils.escape_html(e.comment || "")}</td></tr>`
			)
			.join("");
		return `<table class="table table-bordered table-sm"><thead><tr><th>${__("Time")}</th><th>${__("Action")}</th>
			<th>${__("Level")}</th><th>${__("User")}</th><th>${__("Comment")}</th></tr></thead><tbody>${rows}</tbody></table>`;
	}

	function call(method, args, frm) {
		return frappe.call({ method: API + method, args, freeze: true }).then(() => frm.reload_doc());
	}

	function render(frm, s) {
		const latest = s.latest;
		const rules = s.rules || {};
		const has_rule = Object.values(rules).some(Boolean);
		if (!latest && !has_rule && !s.cancel_governed) return;
		const grp = __("Approval");
		if (latest) {
			const lvl = latest.status === "Pending" ? ` (${__("level")} ${latest.current_level}/${latest.total_levels})` : "";
			const what = latest.purpose === "Submit" ? "" : ` · ${__(latest.purpose)}`;
			// In the message area above the form: on forms with tabs (invoices) the dashboard indicators
			// sit inside the Connections tab, where nobody sees them.
			frm.dashboard.add_comment(`${__("Approval")}${what}: ${__(latest.status)}${lvl}`, COLORS[latest.status] || "blue", true);
		}
		if (frm.doc.twob_supersedes) {
			frm.dashboard.add_comment(__("Corrected copy of rejected {0}", [frm.doc.twob_supersedes]), "blue", true);
		}
		frm.add_custom_button(__("History"), () => {
			frappe.msgprint({ title: __("Approval history"), message: history_html(s.history), wide: true });
		}, grp);
		const last = (purpose) => (s.requests || []).find((r) => r.purpose === purpose);
		const can_request = (purpose) => {
			const r = last(purpose);
			return rules[purpose] && (!r || !["Pending", "Approved", "Rejected"].includes(r.status));
		};
		const req = (purpose, comment) =>
			call("request_approval", { doctype: frm.doctype, name: frm.docname, purpose, comment }, frm);

		if (frm.doc.docstatus === 0 && can_request("Submit")) {
			frm.add_custom_button(__("Send for approval"), () => req("Submit"), grp);
		}
		const sub = last("Submit");
		if (frm.doc.docstatus === 0 && sub && sub.status === "Rejected") {
			frm.dashboard.set_headline(__("This document was rejected and is permanently blocked. Create a corrected copy."), "red");
			frm.add_custom_button(__("Create corrected copy"), () => {
				frappe.call({ method: API + "create_corrected_copy", args: { doctype: frm.doctype, name: frm.docname }, freeze: true })
					.then((r) => r.message && frappe.set_route("Form", frm.doctype, r.message.name));
			}, grp);
		}
		if (frm.doctype === "Asset" && frm.doc.docstatus === 1 && can_request("Dispose")) {
			frm.add_custom_button(__("Request disposal approval"), () => req("Dispose"), grp);
		}
		if (frm.doctype === "Payroll Entry" && frm.doc.docstatus === 1 && frm.doc.salary_slips_created &&
			!frm.doc.salary_slips_submitted && can_request("Post Payroll")) {
			frm.add_custom_button(__("Request payroll posting approval"), () => req("Post Payroll"), grp);
		}
		if (frm.doc.docstatus === 1 && s.cancel_governed && (can_request("Cancel") || !rules.Cancel)) {
			frm.add_custom_button(__("Request cancellation"), () => {
				frappe.prompt({ fieldname: "reason", fieldtype: "Small Text", label: __("Reason for cancellation"), reqd: 1 },
					(v) => req("Cancel", v.reason), __("Request cancellation of {0}", [frm.docname]));
			}, grp);
		}
		if (s.can_decide && latest) {
			frm.add_custom_button(__("Approve"), () => {
				frappe.prompt({ fieldname: "comment", fieldtype: "Small Text", label: __("Comment") },
					(v) => call("approve", { request: latest.name, comment: v.comment }, frm), __("Approve {0}", [latest.name]));
			}, grp);
			frm.add_custom_button(__("Reject"), () => {
				frappe.prompt({ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 },
					(v) => call("reject", { request: latest.name, reason: v.reason }, frm), __("Reject {0}", [latest.name]));
			}, grp);
		}
	}

	// Dual control: a second authorized person activates a saved draft (the server decides who may)
	$(document).on("form-refresh", function (e, frm) {
		if (!frm || frm.is_new() || !frm.doc || frm.is_dirty()) return;
		if (!frm.fields_dict.activation_status || !frm.fields_dict.active_config || frm.doc.activation_status === "Active") return;
		if ((frm.doc.pending_changed_by || "").split("\n").includes(frappe.session.user) || frappe.session.user === "Administrator") return;
		frm.add_custom_button(__("Activate (second person)"), () => {
			frappe.prompt({ fieldname: "comment", fieldtype: "Small Text", label: __("Comment") }, (v) => {
				frappe.call({ method: "twob_core.dual_control.activate", type: "POST", freeze: true,
					args: { doctype: frm.doctype, name: frm.docname, comment: v.comment } }).then(() => frm.reload_doc());
			}, __("Activate {0}", [frm.docname]));
		});
	});

	$(document).on("form-refresh", function (e, frm) {
		if (!frm || frm.is_new() || !frm.doc || !frm.doc.company) return;
		if (!frm.meta.fields.some((df) => df.fieldname === "twob_approval_status") && frm.doctype !== "Asset") return;
		frappe.call({ method: API + "get_status", args: { doctype: frm.doctype, name: frm.docname } }).then((r) => {
			if (r.message) render(frm, r.message);
		});
	});
})();
