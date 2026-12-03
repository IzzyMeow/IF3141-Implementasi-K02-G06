from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


class WarkopRecommendationCalculateWizard(models.TransientModel):
    _name = "warkop.recommendation.calculate.wizard"
    _description = "Wizard Hitung Rekomendasi Pembelian"

    branch_id = fields.Many2one(
        "warkop.branch",
        string="Cabang",
        required=True,
    )
    reference_date = fields.Date(
        string="Tanggal Acuan",
        help="Kosongkan untuk memakai tanggal penjualan terakhir cabang.",
    )

    def action_calculate(self):
        self.ensure_one()
        if not (
            self.env.su or self.env.user.has_group("warkop.group_purchasing_manager")
        ):
            raise AccessError(
                _(
                    "Hanya Manajer Purchasing yang dapat menghitung rekomendasi pembelian."
                )
            )
        recommendations = self.env["warkop.purchase.recommendation"].action_calculate(
            branch=self.branch_id,
            reference_date=self.reference_date,
        )
        if not recommendations:
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "title": _("Tidak Ada Rekomendasi Pembelian"),
                    "message": _(
                        "Tidak ada bahan baku dengan kuantitas rekomendasi positif (Q > 0) "
                        "untuk cabang %s."
                    )
                    % self.branch_id.name,
                    "type": "info",
                    "sticky": False,
                    "next": {"type": "ir.actions.act_window_close"},
                },
            }
        action = self.env["ir.actions.actions"]._for_xml_id(
            "warkop.action_warkop_purchase_recommendation"
        )
        action["domain"] = [("branch_id", "=", self.branch_id.id)]
        return action


class WarkopRecommendationCreatePoWizard(models.TransientModel):
    _name = "warkop.recommendation.create.po.wizard"
    _description = "Wizard Buat Draf PO dari Rekomendasi"

    recommendation_id = fields.Many2one(
        "warkop.purchase.recommendation",
        string="Rekomendasi",
        required=True,
        readonly=True,
    )
    branch_id = fields.Many2one(
        related="recommendation_id.branch_id",
        string="Cabang",
        readonly=True,
    )
    product_id = fields.Many2one(
        related="recommendation_id.product_id",
        string="Bahan Baku",
        readonly=True,
    )
    vendor_id = fields.Many2one(
        "res.partner",
        string="Pemasok",
        required=True,
        domain=[("supplier_rank", ">", 0)],
    )
    quantity = fields.Float(
        string="Kuantitas Beli",
        required=True,
    )
    purchase_uom_name = fields.Char(
        related="recommendation_id.purchase_uom_name",
        string="Satuan Beli",
        readonly=True,
    )
    purchase_uom_qty = fields.Float(
        related="recommendation_id.purchase_uom_qty",
        string="Isi Satuan Beli",
        readonly=True,
    )
    unit_price = fields.Float(
        string="Harga Satuan Beli",
        required=True,
    )
    currency_id = fields.Many2one(
        "res.currency",
        string="Mata Uang",
        default=lambda self: self.env.company.currency_id,
        readonly=True,
    )
    approval_limit = fields.Monetary(
        string="Batas Persetujuan",
        currency_field="currency_id",
        default=1000000,
        required=True,
    )
    estimated_amount = fields.Monetary(
        string="Estimasi Nilai PO",
        currency_field="currency_id",
        compute="_compute_estimated_amount",
    )

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        rec_id = res.get("recommendation_id")
        if rec_id:
            rec = self.env["warkop.purchase.recommendation"].browse(rec_id)
            if rec.exists():
                if not res.get("quantity"):
                    res["quantity"] = rec.purchase_qty
                if not res.get("vendor_id") or not res.get("unit_price"):
                    vendor = (
                        self.env["res.partner"].browse(res["vendor_id"])
                        if res.get("vendor_id")
                        else None
                    )
                    supplierinfo = self.env[
                        "warkop.purchase.order"
                    ]._get_latest_supplierinfo(rec.product_id, vendor=vendor)
                    if supplierinfo:
                        if not res.get("vendor_id"):
                            res["vendor_id"] = supplierinfo.partner_id.id
                        if not res.get("unit_price"):
                            res["unit_price"] = supplierinfo.price
        return res

    @api.depends("quantity", "unit_price")
    def _compute_estimated_amount(self):
        for wizard in self:
            wizard.estimated_amount = wizard.quantity * wizard.unit_price

    @api.onchange("vendor_id")
    def _onchange_vendor_id(self):
        if self.product_id and self.vendor_id:
            supplierinfo = self.env["warkop.purchase.order"]._get_latest_supplierinfo(
                self.product_id,
                vendor=self.vendor_id,
            )
            if supplierinfo:
                self.unit_price = supplierinfo.price

    def action_create_draft_po(self):
        self.ensure_one()
        if not (
            self.env.su or self.env.user.has_group("warkop.group_purchasing_manager")
        ):
            raise AccessError(
                _("Hanya Manajer Purchasing yang dapat membuat Draf PO.")
            )
        rec = self.recommendation_id
        if rec.ignored:
            raise UserError(
                _(
                    "Rekomendasi yang sudah diabaikan tidak dapat dibuat menjadi Draf PO."
                )
            )
        if rec.purchase_order_id:
            raise UserError(
                _("Rekomendasi ini sudah memiliki Draf PO terkait (%s).")
                % rec.purchase_order_id.name
            )
        if self.quantity <= 0 or self.unit_price <= 0:
            raise ValidationError(
                _("Kuantitas beli dan harga satuan beli harus lebih dari nol.")
            )
        if self.approval_limit < 0:
            raise ValidationError(_("Batas persetujuan tidak boleh negatif."))

        last_import_str = (
            fields.Datetime.to_string(rec.last_import_at)
            if rec.last_import_at
            else "-"
        )
        uom_name = rec.uom_id.name if rec.uom_id else ""
        buy_uom = rec.purchase_uom_name or "unit"
        basis_lines = [
            _("Tanggal Acuan: %s") % (rec.reference_date or "-"),
            _("Periode Riwayat: %(hist)d hari | Periode Perencanaan: %(plan)g hari")
            % {"hist": rec.history_days or 0, "plan": rec.planning_days or 0.0},
            _("Proyeksi Pemakaian: %(val)g %(uom)s")
            % {"val": rec.projected_usage, "uom": uom_name},
            _("Safety Stock: %(val)g %(uom)s")
            % {"val": rec.safety_stock, "uom": uom_name},
            _("Stok Tersedia: %(val)g %(uom)s")
            % {"val": rec.available_stock, "uom": uom_name},
            _("Pesanan Terbuka: %(val)g %(uom)s")
            % {"val": rec.open_orders, "uom": uom_name},
            _(
                "Kuantitas Rekomendasi (Q): %(q)g %(uom)s | "
                "Dibulatkan: %(rounded)g %(uom)s (%(buy)g %(buy_uom)s)"
            )
            % {
                "q": rec.recommended_qty,
                "uom": uom_name,
                "rounded": rec.recommended_stock_qty,
                "buy": rec.purchase_qty,
                "buy_uom": buy_uom,
            },
            _("Waktu Impor Terakhir: %s") % last_import_str,
        ]
        po = self.env["warkop.purchase.order"].create(
            {
                "branch_id": rec.branch_id.id,
                "product_id": rec.product_id.id,
                "vendor_id": self.vendor_id.id,
                "quantity": self.quantity,
                "purchase_uom_name": buy_uom,
                "purchase_uom_qty": rec.purchase_uom_qty or 1.0,
                "unit_price": self.unit_price,
                "currency_id": self.currency_id.id,
                "approval_limit": self.approval_limit,
                "state": "draft",
                "recommendation_basis": "\n".join(basis_lines),
            }
        )
        rec.write({"purchase_order_id": po.id})
        return {
            "name": _("Purchase Order"),
            "type": "ir.actions.act_window",
            "res_model": "warkop.purchase.order",
            "res_id": po.id,
            "view_mode": "form",
            "target": "current",
        }


class WarkopRecommendationIgnoreWizard(models.TransientModel):
    _name = "warkop.recommendation.ignore.wizard"
    _description = "Wizard Abaikan Rekomendasi Pembelian"

    recommendation_id = fields.Many2one(
        "warkop.purchase.recommendation",
        string="Rekomendasi",
        required=True,
        readonly=True,
    )
    reason = fields.Text(
        string="Alasan Pengabaian",
        required=True,
    )

    def action_confirm(self):
        self.ensure_one()
        self.recommendation_id.action_ignore(self.reason)
        return {"type": "ir.actions.act_window_close"}
