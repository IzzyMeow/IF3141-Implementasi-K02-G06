from odoo import _, fields, models
from odoo.exceptions import ValidationError


class WarkopPurchaseOrderRejectWizard(models.TransientModel):
    _name = "warkop.purchase.order.reject.wizard"
    _description = "Wizard Penolakan Purchase Order"

    order_id = fields.Many2one(
        "warkop.purchase.order",
        string="Purchase Order",
        required=True,
        readonly=True,
    )
    reason = fields.Text(
        string="Alasan Penolakan",
        required=True,
    )

    def action_confirm(self):
        self.ensure_one()
        reason = (self.reason or "").strip()
        if not reason:
            raise ValidationError(_("Alasan penolakan wajib diisi."))
        self.order_id.action_reject(reason=reason)
        return {"type": "ir.actions.act_window_close"}
