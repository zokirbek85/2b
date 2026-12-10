from odoo import _, fields, models
from odoo.exceptions import AccessError, UserError

APPROVAL_FIELDS = {"twob_approval_state", "twob_approval_requested_by", "twob_approved_by"}


class ResCompany(models.Model):
    _inherit = "res.company"
    twob_bill_approval_required = fields.Boolean("Vendor bills need approval")


class AccountMove(models.Model):
    _inherit = "account.move"

    twob_approval_state = fields.Selection(
        [("none", "Not requested"), ("to_approve", "Pending approval"), ("approved", "Approved"), ("rejected", "Rejected")],
        default="none", copy=False, readonly=True, tracking=True, string="Approval")
    twob_approval_requested_by = fields.Many2one("res.users", copy=False, readonly=True)
    twob_approved_by = fields.Many2one("res.users", copy=False, readonly=True)

    def _needs_approval(self):
        self.ensure_one()
        return self.company_id.twob_bill_approval_required and self.move_type in ("in_invoice", "in_refund")

    def write(self, vals):
        # approval fields are only changed by the methods below (which use sudo); RPC callers cannot set them
        if APPROVAL_FIELDS & set(vals) and not self.env.su:
            raise AccessError(_("Approval fields can only be changed through the approval actions."))
        return super().write(vals)

    def action_request_approval(self):
        for m in self:
            if m.state != "draft" or not m._needs_approval():
                raise UserError(_("Only draft vendor bills can be sent for approval."))
            m.sudo().write({"twob_approval_state": "to_approve", "twob_approval_requested_by": self.env.user.id})
            m.message_post(body=_("Approval requested by %s", self.env.user.name))
        return True

    def _check_approver(self):
        if not self.env.user.has_group("account.group_account_manager"):
            raise AccessError(_("Only an accounting manager can approve or reject vendor bills."))
        for m in self:
            if m.twob_approval_state != "to_approve":
                raise UserError(_("Bill %s is not pending approval.", m.display_name))
            if m.twob_approval_requested_by == self.env.user:
                raise AccessError(_("You cannot approve your own request."))

    def action_approve_and_post(self):
        self._check_approver()
        self.sudo().write({"twob_approval_state": "approved", "twob_approved_by": self.env.user.id})
        self.message_post(body=_("Approved by %s", self.env.user.name))
        return self.action_post()  # posted as the approving user (not sudo)

    def action_reject(self):
        self._check_approver()
        self.sudo().write({"twob_approval_state": "rejected", "twob_approved_by": self.env.user.id})
        self.message_post(body=_("Rejected by %s", self.env.user.name))
        return True

    def _post(self, soft=True):
        for m in self:
            if m._needs_approval() and m.twob_approval_state != "approved":
                raise UserError(_("Vendor bill %s requires manager approval before posting.", m.display_name))
        return super()._post(soft)
