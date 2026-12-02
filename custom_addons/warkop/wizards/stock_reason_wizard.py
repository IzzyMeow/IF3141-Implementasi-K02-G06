from odoo import _, fields, models
from odoo.exceptions import ValidationError


class WarkopStockReasonWizard(models.TransientModel):
    _name = "warkop.stock.reason.wizard"
    _description = "Alasan Pengembalian atau Penolakan Laporan Stok"

    report_id = fields.Many2one(
        "warkop.stock.report",
        string="Laporan Stok",
        required=True,
        readonly=True,
    )
    action_type = fields.Selection(
        [
            ("return", "Kembalikan"),
            ("reject", "Tolak Penyesuaian"),
        ],
        string="Tindakan",
        required=True,
        readonly=True,
    )
    reason = fields.Text(string="Alasan", required=True)

    def action_confirm(self):
        self.ensure_one()
        reason = (self.reason or "").strip()
        if not reason:
            raise ValidationError(_("Alasan wajib diisi."))
        if self.action_type == "return":
            self.report_id.action_return(reason=reason)
        elif self.action_type == "reject":
            self.report_id.action_reject_adjustment(reason=reason)
        return {"type": "ir.actions.act_window_close"}
