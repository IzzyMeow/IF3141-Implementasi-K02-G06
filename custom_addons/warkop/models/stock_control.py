from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class WarkopStockBalance(models.Model):
    _name = "warkop.stock.balance"
    _description = "Branch Stock Balance"
    _rec_name = "product_id"

    branch_id = fields.Many2one("warkop.branch", string="Cabang", required=True, ondelete="cascade")
    product_id = fields.Many2one("product.product", string="Bahan", required=True, ondelete="restrict")
    quantity = fields.Float(string="Saldo", default=0, required=True)
    uom_id = fields.Many2one(related="product_id.uom_id", string="Satuan", readonly=True)
    last_updated = fields.Datetime(string="Terakhir Diperbarui", readonly=True)

    _sql_constraints = [
        ("branch_product_unique", "unique(branch_id, product_id)",
         "Satu bahan hanya dapat memiliki satu saldo per cabang."),
    ]

    def adjust(self, delta):
        for balance in self:
            balance.write({"quantity": balance.quantity + delta,
                           "last_updated": fields.Datetime.now()})


class WarkopStockReportLine(models.Model):
    _name = "warkop.stock.report.line"
    _description = "Stock Report Line"

    report_id = fields.Many2one("warkop.stock.report", required=True, ondelete="cascade")
    product_id = fields.Many2one("product.product", string="Bahan", required=True)
    quantity = fields.Float(string="Kuantitas Fisik/Waste", required=True)
    recorded_quantity = fields.Float(string="Saldo Saat Pengajuan", readonly=True)
    difference = fields.Float(string="Selisih Pengajuan", compute="_compute_difference", store=True)
    approved_delta = fields.Float(string="Penyesuaian Diterapkan", readonly=True)

    @api.depends("quantity", "recorded_quantity")
    def _compute_difference(self):
        for line in self:
            line.difference = line.quantity - line.recorded_quantity

    @api.constrains("quantity")
    def _check_quantity(self):
        for line in self:
            if line.quantity < 0:
                raise ValidationError(_("Kuantitas tidak boleh negatif."))


class WarkopStockReport(models.Model):
    _name = "warkop.stock.report"
    _description = "Stock Opname and Waste Report"
    _inherit = ["mail.thread", "warkop.workflow.mixin"]
    _order = "report_date desc, id desc"

    name = fields.Char(string="Nomor Laporan", default=lambda self: _("Baru"), readonly=True, copy=False)
    branch_id = fields.Many2one("warkop.branch", string="Cabang", required=True, tracking=True)
    report_date = fields.Date(string="Tanggal Laporan", default=fields.Date.context_today, required=True, tracking=True)
    report_type = fields.Selection(
        [("opname", "Stock Opname"), ("waste", "Waste")],
        string="Jenis Laporan",
        required=True, default="opname", tracking=True,
    )
    reason = fields.Char(string="Alasan")
    evidence = fields.Binary(string="Bukti", attachment=True)
    state = fields.Selection([
        ("draft", "Draf"),
        ("submitted", "Menunggu Verifikasi"),
        ("returned", "Dikembalikan"),
        ("verified", "Terverifikasi"),
        ("waiting_approval", "Menunggu Persetujuan"),
        ("applied", "Penyesuaian Diterapkan"),
        ("closed", "Ditutup"),
    ], string="Status", default="draft", required=True, tracking=True)
    rejection_reason = fields.Text(string="Alasan Pengembalian/Penolakan", readonly=True, tracking=True)
    line_ids = fields.One2many("warkop.stock.report.line", "report_id", string="Rincian Bahan", required=True)
    verifier_id = fields.Many2one("res.users", string="Pemeriksa", readonly=True)
    approver_id = fields.Many2one("res.users", string="Penyetuju", readonly=True)
    reported_by = fields.Many2one("res.users", string="Pencatat", default=lambda self: self.env.user, readonly=True, copy=False)
    submitted_at = fields.Datetime(string="Waktu Pengajuan", readonly=True)
    approved_at = fields.Datetime(string="Waktu Persetujuan", readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", _("Baru")) in (_("Baru"), _("New")):
                vals["name"] = self.env["ir.sequence"].next_by_code("warkop.stock.report") or _("Baru")
        return super().create(vals_list)

    def action_submit(self):
        for report in self:
            if report.state not in ("draft", "returned"):
                raise UserError(_("Hanya laporan berstatus Draf atau Dikembalikan yang dapat diajukan."))
            if not report.line_ids:
                raise ValidationError(_("Minimal satu baris bahan harus diisi."))
            for line in report.line_ids:
                balance = self.env["warkop.stock.balance"].search([
                    ("branch_id", "=", report.branch_id.id),
                    ("product_id", "=", line.product_id.id),
                ], limit=1)
                line.recorded_quantity = balance.quantity if balance else 0
            report._transition(
                report.state, "submitted",
                {"submitted_at": fields.Datetime.now(), "rejection_reason": False},
            )

    def action_verify(self):
        self._require_group("warkop.group_team_leader")
        for report in self:
            if report.state != "submitted":
                raise UserError(_("Hanya laporan berstatus Menunggu Verifikasi yang dapat diverifikasi."))
            if report.reported_by == self.env.user:
                raise UserError(_("Pencatat laporan tidak dapat memverifikasi laporannya sendiri."))
            report._transition("submitted", "verified", {"verifier_id": self.env.uid})
            if report.report_type == "waste" or any(line.difference for line in report.line_ids):
                report.state = "waiting_approval"
            else:
                report.state = "closed"

    def action_open_return_wizard(self):
        self.ensure_one()
        self._require_group("warkop.group_team_leader")
        if self.state != "submitted":
            raise UserError(_("Hanya laporan berstatus Menunggu Verifikasi yang dapat dikembalikan."))
        if self.reported_by == self.env.user:
            raise UserError(_("Pencatat laporan tidak dapat mengembalikan laporannya sendiri."))
        return {
            "name": _("Alasan Pengembalian Laporan"),
            "type": "ir.actions.act_window",
            "res_model": "warkop.stock.reason.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_report_id": self.id,
                "default_action_type": "return",
            },
        }

    def action_return(self, reason=None):
        self._require_group("warkop.group_team_leader")
        for report in self:
            if report.state != "submitted":
                raise UserError(_("Hanya laporan berstatus Menunggu Verifikasi yang dapat dikembalikan."))
            if report.reported_by == self.env.user:
                raise UserError(_("Pencatat laporan tidak dapat mengembalikan laporannya sendiri."))
            final_reason = (reason if reason is not None else (report.rejection_reason or "")).strip()
            if not final_reason:
                raise ValidationError(_("Alasan pengembalian wajib diisi."))
            report._transition(
                "submitted", "returned",
                {"verifier_id": self.env.uid, "rejection_reason": final_reason},
            )

    def action_approve_adjustment(self):
        self._require_group("warkop.group_operations_manager")
        for report in self:
            if report.state != "waiting_approval":
                raise UserError(_("Hanya laporan berstatus Menunggu Persetujuan yang dapat disetujui."))
            for line in report.line_ids:
                balance = self.env["warkop.stock.balance"].search([
                    ("branch_id", "=", report.branch_id.id),
                    ("product_id", "=", line.product_id.id),
                ], limit=1)
                if not balance:
                    balance = self.env["warkop.stock.balance"].create({
                        "branch_id": report.branch_id.id,
                        "product_id": line.product_id.id,
                        "quantity": 0,
                    })
                # Selisih opname dihitung ulang terhadap saldo cabang saat persetujuan
                delta = -line.quantity if report.report_type == "waste" else (line.quantity - balance.quantity)
                line.approved_delta = delta
                self.env["warkop.stock.adjustment"].create({
                    "report_id": report.id, "branch_id": report.branch_id.id,
                    "product_id": line.product_id.id, "delta": delta,
                    "approved_by": self.env.uid,
                })
                balance.adjust(delta)
            report._transition(
                "waiting_approval", "applied",
                {"approver_id": self.env.uid, "approved_at": fields.Datetime.now()},
            )

    def action_open_reject_wizard(self):
        self.ensure_one()
        self._require_group("warkop.group_operations_manager")
        if self.state != "waiting_approval":
            raise UserError(_("Hanya laporan berstatus Menunggu Persetujuan yang dapat ditolak."))
        return {
            "name": _("Alasan Penolakan Penyesuaian Stok"),
            "type": "ir.actions.act_window",
            "res_model": "warkop.stock.reason.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_report_id": self.id,
                "default_action_type": "reject",
            },
        }

    def action_reject_adjustment(self, reason=None):
        self._require_group("warkop.group_operations_manager")
        for report in self:
            if report.state != "waiting_approval":
                raise UserError(_("Hanya laporan berstatus Menunggu Persetujuan yang dapat ditolak."))
            final_reason = (reason if reason is not None else (report.rejection_reason or "")).strip()
            if not final_reason:
                raise ValidationError(_("Alasan penolakan wajib diisi."))
            report._transition(
                "waiting_approval", "returned",
                {"approver_id": self.env.uid, "rejection_reason": final_reason},
            )


class WarkopStockAdjustment(models.Model):
    _name = "warkop.stock.adjustment"
    _description = "Stock Adjustment Audit"
    _order = "approved_at desc"

    report_id = fields.Many2one("warkop.stock.report", required=True, ondelete="restrict")
    branch_id = fields.Many2one("warkop.branch", required=True)
    product_id = fields.Many2one("product.product", required=True)
    delta = fields.Float(required=True)
    approved_by = fields.Many2one("res.users", required=True, readonly=True)
    approved_at = fields.Datetime(default=fields.Datetime.now, readonly=True)
