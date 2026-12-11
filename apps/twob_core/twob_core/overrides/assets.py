"""Asset disposal (scrap / write-off) behind an approved "Dispose" request.

``erpnext.assets.doctype.asset.depreciation.scrap_asset`` is the whitelisted endpoint the Asset
form's "Scrap Asset" button calls. ``hooks.override_whitelisted_methods`` routes that endpoint
here. The ERPNext implementation is reused unchanged; only the approval gate is added.
"""

import frappe
from frappe import _
from frappe.utils import getdate, now_datetime, today

from twob_core.approvals import engine


def _require_dispose_approval(asset_name):
	req = engine.latest_request("Asset", asset_name, "Dispose")
	if not req or req.status != "Approved" or req.posted_on:
		frappe.throw(
			_("Disposal of Asset {0} requires an approved disposal request (current: {1}).").format(
				asset_name, _(req.status) if req else _("Not requested")
			),
			engine.ApprovalRequiredError,
			title=_("Approval required"),
		)
	asset = frappe.get_doc("Asset", asset_name)
	if engine.fingerprint(asset) != req.doc_hash:
		frappe.throw(_("Asset {0} changed after disposal approval {1}.").format(asset_name, req.name), engine.ApprovalRequiredError)
	return req


def _mark_used(req):
	req.posted_on = now_datetime()
	engine._save_request(req)
	engine._log("Posted", req, request=req.name, doc_hash=req.doc_hash, comment=_("Asset scrapped"))


@frappe.whitelist(methods=["POST"])
def scrap_asset(asset_name: str, scrap_date=None):
	"""Endpoint override: same permission checks as ERPNext, plus the approval gate."""
	from erpnext.assets.doctype.asset.depreciation import scrap_asset as erpnext_scrap_asset

	req = _require_dispose_approval(asset_name)
	frappe.flags.twob_executing_dispose = asset_name
	try:
		erpnext_scrap_asset(asset_name, scrap_date)
	finally:
		frappe.flags.twob_executing_dispose = None
	_mark_used(req)


def execute_scrap(asset_name, req):
	"""Called by the engine on final approval when the rule posts automatically. The approver's
	authority comes from the approval chain, so ERPNext's per-user JE submit check is not
	repeated here (the engine runs this as the requester); the ERPNext scrap steps are unchanged."""
	from erpnext.assets.doctype.asset.depreciation import (
		create_journal_entry_for_scrap,
		depreciate_asset,
		get_note_for_scrap,
		validate_asset_for_scrap,
	)

	_require_dispose_approval(asset_name)
	asset = frappe.get_doc("Asset", asset_name)
	scrap_date = getdate(today())
	frappe.flags.twob_executing_dispose = asset_name
	try:
		asset.db_set("disposal_date", scrap_date)
		validate_asset_for_scrap(asset, scrap_date)
		depreciate_asset(asset, scrap_date, get_note_for_scrap(asset))
		asset.reload()
		create_journal_entry_for_scrap(asset, scrap_date)
	finally:
		frappe.flags.twob_executing_dispose = None
	_mark_used(req)
