"""Approval invariant (ADR-0001 condition C3).

If a Workflow governs a doctype, a document may only be submitted through a workflow
transition that the current user is allowed to perform. Frappe's own
`set_workflow_state_on_action` moves a directly submitted document to the first
"submitted" state without checking the transition (root cause of PoC S11 run-1 bypass).
This guard runs twice: early in `before_submit` and again in `on_submit` (same DB
transaction, so a failure rolls back any ledger entries already made).
"""

import frappe
from frappe import _
from frappe.model.workflow import (
	WorkflowPermissionError,
	get_workflow_name,
	has_approval_access,
	is_transition_condition_satisfied,
)


def _skip() -> bool:
	f = frappe.flags
	return bool(f.in_install or f.in_patch or f.in_migrate or f.in_fixtures or f.twob_skip_approval_guard)


def _effective_target(doc, workflow):
	"""State the document will be in after submit (mirrors Frappe's set_workflow_state_on_action)."""
	field = workflow.workflow_state_field
	current = doc.get(field)
	submitted = [s.state for s in workflow.states if str(s.doc_status) == "1"]
	if current in submitted:
		return current
	return submitted[0] if submitted else current


def check_submit_allowed(doc, method=None):
	if _skip():
		return
	name = get_workflow_name(doc.doctype)
	if not name:
		return
	workflow = frappe.get_cached_doc("Workflow", name)
	field = workflow.workflow_state_field
	before = doc.get_doc_before_save()
	prev = (before.get(field) if before else None) or workflow.states[0].state
	target = doc.get(field) if method == "on_submit" else _effective_target(doc, workflow)
	user = frappe.session.user
	roles = set(frappe.get_roles(user))
	for t in workflow.transitions:
		if (
			t.state == prev
			and t.next_state == target
			and t.allowed in roles
			and has_approval_access(user, doc, t)
			and is_transition_condition_satisfied(t, doc)
		):
			return
	frappe.throw(
		_("{0} {1} cannot be submitted from workflow state {2}: no permitted transition to {3} for {4}.").format(
			_(doc.doctype), doc.name, frappe.bold(prev), frappe.bold(target), user
		),
		WorkflowPermissionError,
		title=_("Approval required"),
	)
