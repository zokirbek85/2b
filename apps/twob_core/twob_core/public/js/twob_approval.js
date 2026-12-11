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
		const purposeRule = s.rules || {};
		if (!latest && !purposeRule.Submit && !purposeRule.Dispose) return;
		if (latest) {
			const lvl = latest.status === "Pending" ? ` (${__("level")} ${latest.current_level}/${latest.total_levels})` : "";
			frm.dashboard.add_indicator(`${__("Approval")}: ${__(latest.status)}${lvl}`, COLORS[latest.status] || "blue");
		}
		const grp = __("Approval");
		frm.add_custom_button(__("History"), () => {
			frappe.msgprint({ title: __("Approval history"), message: history_html(s.history), wide: true });
		}, grp);
		const can_request = (purpose) =>
			purposeRule[purpose] && (!latest || latest.purpose !== purpose || !["Pending", "Approved"].includes(latest.status));
		if (frm.doc.docstatus === 0 && can_request("Submit")) {
			frm.add_custom_button(__("Send for approval"), () => call("request_approval", { doctype: frm.doctype, name: frm.docname, purpose: "Submit" }, frm), grp);
		}
		if (frm.doctype === "Asset" && frm.doc.docstatus === 1 && can_request("Dispose")) {
			frm.add_custom_button(__("Request disposal approval"), () => call("request_approval", { doctype: frm.doctype, name: frm.docname, purpose: "Dispose" }, frm), grp);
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

	$(document).on("form-refresh", function (e, frm) {
		if (!frm || frm.is_new() || !frm.doc || !frm.doc.company) return;
		if (!frm.meta.fields.some((df) => df.fieldname === "twob_approval_status") && frm.doctype !== "Asset") return;
		frappe.call({ method: API + "get_status", args: { doctype: frm.doctype, name: frm.docname } }).then((r) => {
			if (r.message) render(frm, r.message);
		});
	});
})();
