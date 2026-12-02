from datetime import date, timedelta
from math import ceil

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from .cash import SHIFT_SELECTION


class WarkopPurchaseParameter(models.Model):
    _name = "warkop.purchase.parameter"
    _description = "Parameter Pengadaan Cabang"
    _inherit = ["mail.thread"]

    branch_id = fields.Many2one(
        "warkop.branch",
        string="Cabang",
        required=True,
        ondelete="cascade",
        tracking=True,
    )
    product_id = fields.Many2one(
        "product.product",
        string="Bahan Baku",
        required=True,
        ondelete="restrict",
        tracking=True,
    )
    uom_id = fields.Many2one(
        related="product_id.uom_id",
        string="Satuan Stok",
        readonly=True,
    )
    safety_stock = fields.Float(
        string="Safety Stock",
        required=True,
        tracking=True,
    )
    planning_days = fields.Float(
        string="Periode Perencanaan (Hari)",
        default=3,
        required=True,
        tracking=True,
    )
    history_days = fields.Integer(
        string="Riwayat Penjualan (Hari)",
        default=7,
        required=True,
        tracking=True,
    )
    lead_time_days = fields.Float(
        string="Waktu Tunggu Pemasok (Hari)",
        default=1,
        required=True,
        tracking=True,
    )
    purchase_uom_name = fields.Char(
        string="Satuan Beli",
        default="unit",
        required=True,
        tracking=True,
    )
    purchase_uom_qty = fields.Float(
        string="Isi Satuan Beli",
        default=1,
        required=True,
        tracking=True,
    )

    _sql_constraints = [
        (
            "parameter_unique",
            "unique(branch_id, product_id)",
            "Parameter pengadaan untuk cabang dan bahan baku tersebut sudah ada.",
        ),
    ]

    @api.depends("branch_id.name", "product_id.name")
    def _compute_display_name(self):
        for parameter in self:
            if parameter.branch_id and parameter.product_id:
                parameter.display_name = (
                    f"{parameter.branch_id.name} - {parameter.product_id.display_name}"
                )
            else:
                parameter.display_name = _("Parameter Pengadaan")

    @api.constrains(
        "safety_stock",
        "planning_days",
        "history_days",
        "lead_time_days",
        "purchase_uom_qty",
    )
    def _check_positive_parameters(self):
        for parameter in self:
            if parameter.safety_stock < 0 or parameter.lead_time_days < 0:
                raise ValidationError(
                    _("Safety stock dan waktu tunggu pemasok tidak boleh negatif.")
                )
            if (
                parameter.planning_days <= 0
                or parameter.history_days <= 0
                or parameter.purchase_uom_qty <= 0
            ):
                raise ValidationError(
                    _(
                        "Periode perencanaan, riwayat penjualan, dan isi satuan beli harus lebih dari nol."
                    )
                )


class WarkopSalesImport(models.Model):
    _name = "warkop.sales.import"
    _description = "Impor Penjualan POS"
    _inherit = ["mail.thread"]
    _order = "imported_at desc, id desc"

    name = fields.Char(string="Nama Batch Impor", required=True)
    branch_id = fields.Many2one(
        "warkop.branch",
        string="Cabang",
        required=True,
        tracking=True,
    )
    filename = fields.Char(string="Nama Berkas CSV", readonly=True)
    imported_by = fields.Many2one(
        "res.users",
        string="Diunggah Oleh",
        default=lambda self: self.env.user,
        readonly=True,
        copy=False,
    )
    imported_at = fields.Datetime(
        string="Waktu Impor",
        default=fields.Datetime.now,
        readonly=True,
    )
    line_ids = fields.One2many(
        "warkop.sales.import.line",
        "import_id",
        string="Rincian Penjualan",
    )
    state = fields.Selection(
        [("draft", "Draf"), ("processed", "Diproses")],
        string="Status",
        default="draft",
        required=True,
        tracking=True,
    )
    total_rows = fields.Integer(string="Total Baris", readonly=True)
    success_count = fields.Integer(string="Berhasil", readonly=True)
    duplicate_count = fields.Integer(string="Duplikat", readonly=True)
    error_count = fields.Integer(string="Perlu Diperiksa", readonly=True)
    import_log = fields.Text(string="Catatan Hasil Impor", readonly=True)

    def action_process(self):
        if not (self.env.su or self.env.user.has_group("warkop.group_finance_manager")):
            raise AccessError(
                _("Hanya Manajer Admin dan Keuangan yang dapat memproses impor penjualan.")
            )
        for batch in self:
            if batch.state != "draft":
                raise UserError(_("Hanya batch impor berstatus Draf yang dapat diproses."))
            if not batch.line_ids:
                raise UserError(
                    _("Batch impor penjualan harus memiliki minimal satu baris.")
                )
            duplicate = self.env["warkop.sales.import.line"].search(
                [
                    ("import_id.branch_id", "=", batch.branch_id.id),
                    ("import_id.state", "=", "processed"),
                    ("import_id", "!=", batch.id),
                    ("external_ref", "in", batch.line_ids.mapped("external_ref")),
                ],
                limit=1,
            )
            if duplicate:
                raise UserError(
                    _("Baris penjualan %s sudah pernah diimpor untuk cabang ini.")
                    % duplicate.external_ref
                )
            line_count = len(batch.line_ids)
            batch.write(
                {
                    "state": "processed",
                    "success_count": line_count,
                    "total_rows": line_count,
                }
            )

    def action_open_csv_wizard(self):
        if not (self.env.su or self.env.user.has_group("warkop.group_finance_manager")):
            raise AccessError(
                _("Hanya Manajer Admin dan Keuangan yang dapat mengimpor data penjualan POS.")
            )
        context = dict(self.env.context)
        if len(self) == 1 and self.branch_id:
            context.setdefault("default_branch_id", self.branch_id.id)
        return {
            "name": _("Impor Berkas CSV Penjualan POS"),
            "type": "ir.actions.act_window",
            "res_model": "warkop.sales.import.wizard",
            "view_mode": "form",
            "target": "new",
            "context": context,
        }


class WarkopSalesImportLine(models.Model):
    _name = "warkop.sales.import.line"
    _description = "Rincian Impor Penjualan POS"

    import_id = fields.Many2one(
        "warkop.sales.import",
        string="Batch Impor",
        required=True,
        ondelete="cascade",
    )
    product_id = fields.Many2one(
        "product.product",
        string="Produk / Bahan",
        required=False,
    )
    menu_id = fields.Many2one(
        "warkop.menu",
        string="Menu",
        index=True,
    )
    transaction_ref = fields.Char(string="ID Transaksi")
    item_no = fields.Char(string="No. Item")
    quantity = fields.Float(string="Jumlah Porsi", required=True)
    external_ref = fields.Char(
        string="Referensi Transaksi",
        required=True,
        index=True,
    )
    sale_date = fields.Date(
        string="Tanggal Operasional",
        required=True,
        index=True,
    )
    shift = fields.Selection(SHIFT_SELECTION, string="Shift")
    total_amount = fields.Float(string="Total (Rp)", default=0, required=True)
    payment_method = fields.Selection(
        [("cash", "Tunai"), ("qris", "QRIS"), ("debit", "Debit")],
        string="Metode Bayar",
        default="cash",
        required=True,
    )

    _sql_constraints = [
        (
            "external_ref_unique",
            "unique(import_id, external_ref)",
            "Baris transaksi POS yang sama tidak dapat diimpor dua kali dalam satu batch.",
        ),
    ]

    @api.constrains("quantity", "total_amount")
    def _check_sales_values(self):
        for line in self:
            if line.quantity <= 0 or line.total_amount < 0:
                raise ValidationError(
                    _("Jumlah porsi harus lebih dari nol dan total tidak boleh negatif.")
                )


class WarkopPurchaseRecommendation(models.Model):
    _name = "warkop.purchase.recommendation"
    _description = "Rekomendasi Pembelian"
    _order = "create_date desc, id desc"

    name = fields.Char(
        string="Rekomendasi",
        default=lambda self: _("Rekomendasi Pembelian"),
        required=True,
    )
    branch_id = fields.Many2one(
        "warkop.branch",
        string="Cabang",
        required=True,
    )
    product_id = fields.Many2one(
        "product.product",
        string="Bahan Baku",
        required=True,
    )
    uom_id = fields.Many2one(
        related="product_id.uom_id",
        string="Satuan Stok",
        readonly=True,
    )
    purchase_uom_name = fields.Char(
        string="Satuan Beli",
        readonly=True,
    )
    purchase_uom_qty = fields.Float(
        string="Isi Satuan Beli",
        default=1.0,
        readonly=True,
    )
    reference_date = fields.Date(
        string="Tanggal Acuan",
        readonly=True,
    )
    history_days = fields.Integer(
        string="Periode Riwayat (Hari)",
        readonly=True,
    )
    planning_days = fields.Float(
        string="Periode Perencanaan (Hari)",
        readonly=True,
    )
    projected_usage = fields.Float(
        string="Proyeksi Pemakaian",
        readonly=True,
    )
    safety_stock = fields.Float(
        string="Safety Stock",
        readonly=True,
    )
    available_stock = fields.Float(
        string="Stok Tersedia",
        readonly=True,
    )
    open_orders = fields.Float(
        string="Pesanan Terbuka",
        readonly=True,
    )
    recommended_qty = fields.Float(
        string="Kuantitas Rekomendasi (Q)",
        readonly=True,
    )
    recommended_stock_qty = fields.Float(
        string="Kuantitas Dibulatkan (Satuan Stok)",
        readonly=True,
    )
    purchase_qty = fields.Float(
        string="Kuantitas Beli (Satuan Beli)",
        readonly=True,
    )
    last_import_at = fields.Datetime(
        string="Waktu Impor Terakhir",
        readonly=True,
    )
    ignored = fields.Boolean(
        string="Diabaikan",
        default=False,
        readonly=True,
    )
    ignore_reason = fields.Text(
        string="Alasan Diabaikan",
        readonly=True,
    )
    purchase_order_id = fields.Many2one(
        "warkop.purchase.order",
        string="Draf PO Terkait",
        readonly=True,
        ondelete="set null",
    )

    @api.model
    def _check_purchasing_manager_access(self, message):
        if not (
            self.env.su or self.env.user.has_group("warkop.group_purchasing_manager")
        ):
            raise AccessError(message)

    def action_open_calculate_wizard(self):
        self._check_purchasing_manager_access(
            _("Hanya Manajer Purchasing yang dapat menghitung rekomendasi pembelian.")
        )
        context = dict(self.env.context)
        if len(self) == 1 and self.branch_id:
            context.setdefault("default_branch_id", self.branch_id.id)
        return {
            "name": _("Hitung Rekomendasi Pembelian"),
            "type": "ir.actions.act_window",
            "res_model": "warkop.recommendation.calculate.wizard",
            "view_mode": "form",
            "target": "new",
            "context": context,
        }

    def action_open_create_po_wizard(self):
        self.ensure_one()
        self._check_purchasing_manager_access(
            _("Hanya Manajer Purchasing yang dapat membuat Draf PO.")
        )
        if self.ignored:
            raise UserError(
                _(
                    "Rekomendasi yang sudah diabaikan tidak dapat dibuat menjadi Draf PO."
                )
            )
        if self.purchase_order_id:
            raise UserError(
                _("Rekomendasi ini sudah memiliki Draf PO terkait (%s).")
                % self.purchase_order_id.name
            )
        supplierinfo = self.env["warkop.purchase.order"]._get_latest_supplierinfo(
            self.product_id
        )
        context = {
            "default_recommendation_id": self.id,
            "default_quantity": self.purchase_qty,
        }
        if supplierinfo:
            context["default_vendor_id"] = supplierinfo.partner_id.id
            context["default_unit_price"] = supplierinfo.price
        return {
            "name": _("Buat Draf PO dari Rekomendasi"),
            "type": "ir.actions.act_window",
            "res_model": "warkop.recommendation.create.po.wizard",
            "view_mode": "form",
            "target": "new",
            "context": context,
        }

    def action_open_ignore_wizard(self):
        self.ensure_one()
        self._check_purchasing_manager_access(
            _("Hanya Manajer Purchasing yang dapat mengabaikan rekomendasi pembelian.")
        )
        if self.ignored:
            raise UserError(_("Rekomendasi ini sudah diabaikan."))
        if self.purchase_order_id:
            raise UserError(
                _("Rekomendasi yang sudah memiliki Draf PO tidak dapat diabaikan.")
            )
        return {
            "name": _("Abaikan Rekomendasi Pembelian"),
            "type": "ir.actions.act_window",
            "res_model": "warkop.recommendation.ignore.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_recommendation_id": self.id},
        }

    def action_ignore(self, reason):
        self._check_purchasing_manager_access(
            _("Hanya Manajer Purchasing yang dapat mengabaikan rekomendasi pembelian.")
        )
        clean_reason = (reason or "").strip()
        if not clean_reason:
            raise ValidationError(_("Alasan pengabaian wajib diisi."))
        for rec in self:
            if rec.purchase_order_id:
                raise UserError(
                    _("Rekomendasi yang sudah memiliki Draf PO tidak dapat diabaikan.")
                )
            if rec.ignored:
                raise UserError(_("Rekomendasi ini sudah diabaikan."))
        self.write({"ignored": True, "ignore_reason": clean_reason})

    @api.model
    def action_calculate(self, branch, products=None, reference_date=None):
        self._check_purchasing_manager_access(
            _("Hanya Manajer Purchasing yang dapat menghitung rekomendasi pembelian.")
        )
        if reference_date:
            ref_date = fields.Date.to_date(reference_date)
        else:
            latest_line = self.env["warkop.sales.import.line"].search(
                [
                    ("import_id.branch_id", "=", branch.id),
                    ("import_id.state", "=", "processed"),
                ],
                order="sale_date desc, id desc",
                limit=1,
            )
            ref_date = (
                latest_line.sale_date
                if latest_line
                else fields.Date.context_today(self)
            )

        param_domain = [("branch_id", "=", branch.id)]
        unlink_domain = [("branch_id", "=", branch.id)]
        if products:
            param_domain.append(("product_id", "in", products.ids))
            unlink_domain.append(("product_id", "in", products.ids))

        parameters = self.env["warkop.purchase.parameter"].search(param_domain)
        self.search(unlink_domain).unlink()

        result = self.env[self._name]
        branch_code = branch.code or branch.name
        for parameter in parameters:
            hist_days = max(int(parameter.history_days or 7), 1)
            start_date = ref_date - timedelta(days=hist_days - 1)
            sales_lines = self.env["warkop.sales.import.line"].search(
                [
                    ("import_id.branch_id", "=", branch.id),
                    ("import_id.state", "=", "processed"),
                    ("sale_date", ">=", start_date),
                    ("sale_date", "<=", ref_date),
                ]
            )
            recipe_lines = self.env["warkop.menu.line"].search(
                [("product_id", "=", parameter.product_id.id)]
            )
            recipe_qty_by_menu = {}
            target_uom = parameter.product_id.uom_id
            for rline in recipe_lines:
                qty = rline.quantity
                if rline.uom_id and target_uom and rline.uom_id != target_uom:
                    qty = rline.uom_id._compute_quantity(qty, target_uom)
                recipe_qty_by_menu[rline.menu_id.id] = (
                    recipe_qty_by_menu.get(rline.menu_id.id, 0.0) + qty
                )

            total_usage = 0.0
            for sline in sales_lines:
                if sline.menu_id:
                    total_usage += sline.quantity * recipe_qty_by_menu.get(
                        sline.menu_id.id, 0.0
                    )
                elif sline.product_id == parameter.product_id:
                    total_usage += sline.quantity

            projected = (total_usage / hist_days) * parameter.planning_days
            balance = self.env["warkop.stock.balance"].search(
                [
                    ("branch_id", "=", branch.id),
                    ("product_id", "=", parameter.product_id.id),
                ],
                limit=1,
            )
            available = balance.quantity if balance else 0.0
            open_pos = self.env["warkop.purchase.order"].search(
                [
                    ("branch_id", "=", branch.id),
                    ("product_id", "=", parameter.product_id.id),
                    ("state", "=", "issued"),
                ]
            )
            open_orders = sum(
                po.quantity * (po.purchase_uom_qty or 1.0) for po in open_pos
            )
            recommended = projected + parameter.safety_stock - available - open_orders
            if recommended <= 1e-9:
                continue

            uom_pack = parameter.purchase_uom_qty or 1.0
            purchase_units = ceil(round(recommended / uom_pack, 9))
            rounded_stock_qty = purchase_units * uom_pack
            imported_dates = [
                dt for dt in sales_lines.mapped("import_id.imported_at") if dt
            ]
            latest_import = max(imported_dates) if imported_dates else False

            result |= self.create(
                {
                    "name": f"REK/{branch_code}/{parameter.product_id.name}",
                    "branch_id": branch.id,
                    "product_id": parameter.product_id.id,
                    "purchase_uom_name": parameter.purchase_uom_name,
                    "purchase_uom_qty": uom_pack,
                    "reference_date": ref_date,
                    "history_days": hist_days,
                    "planning_days": parameter.planning_days,
                    "projected_usage": projected,
                    "safety_stock": parameter.safety_stock,
                    "available_stock": available,
                    "open_orders": open_orders,
                    "recommended_qty": recommended,
                    "recommended_stock_qty": rounded_stock_qty,
                    "purchase_qty": purchase_units,
                    "last_import_at": latest_import,
                }
            )
        return result


class WarkopPurchaseOrder(models.Model):
    _name = "warkop.purchase.order"
    _description = "Purchase Order Warkop"
    _inherit = ["mail.thread", "warkop.workflow.mixin"]
    _order = "id desc"

    name = fields.Char(
        string="Nomor PO",
        default=lambda self: _("Baru"),
        readonly=True,
        copy=False,
    )
    branch_id = fields.Many2one(
        "warkop.branch",
        string="Cabang",
        required=True,
        tracking=True,
    )
    product_id = fields.Many2one(
        "product.product",
        string="Bahan Baku",
        required=True,
        tracking=True,
    )
    uom_id = fields.Many2one(
        related="product_id.uom_id",
        string="Satuan Stok",
        readonly=True,
    )
    vendor_id = fields.Many2one(
        "res.partner",
        string="Pemasok",
        required=True,
        domain=[("supplier_rank", ">", 0)],
        tracking=True,
    )
    quantity = fields.Float(
        string="Kuantitas Beli",
        required=True,
        tracking=True,
    )
    purchase_uom_name = fields.Char(
        string="Satuan Beli",
        default="unit",
        tracking=True,
    )
    purchase_uom_qty = fields.Float(
        string="Isi Satuan Beli",
        default=1.0,
        required=True,
        tracking=True,
    )
    stock_qty = fields.Float(
        string="Total (Satuan Stok)",
        compute="_compute_stock_qty",
        store=True,
    )
    unit_price = fields.Float(
        string="Harga Satuan Beli",
        required=True,
        tracking=True,
    )
    amount = fields.Monetary(
        string="Total Nilai PO",
        compute="_compute_amount",
        store=True,
        tracking=True,
    )
    currency_id = fields.Many2one(
        "res.currency",
        string="Mata Uang",
        default=lambda self: self.env.company.currency_id,
    )
    approval_limit = fields.Monetary(
        string="Batas Persetujuan",
        default=1000000,
        required=True,
        tracking=True,
    )
    state = fields.Selection(
        [
            ("draft", "Draf PO"),
            ("waiting_approval", "Menunggu Persetujuan"),
            ("issued", "Diterbitkan"),
            ("rejected", "Ditolak"),
            ("cancelled", "Dibatalkan"),
        ],
        string="Status",
        default="draft",
        required=True,
        tracking=True,
    )
    recommendation_basis = fields.Text(
        string="Dasar Rekomendasi",
        readonly=True,
    )
    rejection_reason = fields.Text(
        string="Alasan Penolakan",
        readonly=True,
        tracking=True,
    )
    approved_by = fields.Many2one(
        "res.users",
        string="Disetujui Oleh",
        readonly=True,
        tracking=True,
    )
    approved_at = fields.Datetime(
        string="Waktu Persetujuan",
        readonly=True,
        tracking=True,
    )

    @api.model
    def _get_latest_supplierinfo(self, product, vendor=None):
        if not product:
            return self.env["product.supplierinfo"]
        domain = [
            "|",
            ("product_id", "=", product.id),
            "&",
            ("product_id", "=", False),
            ("product_tmpl_id", "=", product.product_tmpl_id.id),
        ]
        if vendor:
            domain = ["&", ("partner_id", "=", vendor.id)] + domain
        infos = self.env["product.supplierinfo"].search(domain)
        if not infos:
            return self.env["product.supplierinfo"]
        return max(infos, key=lambda rec: (rec.date_start or date.min, rec.id))

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env["ir.sequence"]
        placeholder_names = {False, "", "Baru", "New", _("Baru"), _("New")}
        for vals in vals_list:
            if not vals.get("name") or vals.get("name") in placeholder_names:
                vals["name"] = (
                    seq.next_by_code("warkop.purchase.order") or _("Baru")
                )
        return super().create(vals_list)

    @api.depends("quantity", "purchase_uom_qty")
    def _compute_stock_qty(self):
        for order in self:
            order.stock_qty = order.quantity * (order.purchase_uom_qty or 1.0)

    @api.depends("quantity", "unit_price")
    def _compute_amount(self):
        for order in self:
            order.amount = order.quantity * order.unit_price

    @api.onchange("branch_id", "product_id")
    def _onchange_branch_product(self):
        if self.branch_id and self.product_id:
            parameter = self.env["warkop.purchase.parameter"].search(
                [
                    ("branch_id", "=", self.branch_id.id),
                    ("product_id", "=", self.product_id.id),
                ],
                limit=1,
            )
            if parameter:
                self.purchase_uom_name = parameter.purchase_uom_name
                self.purchase_uom_qty = parameter.purchase_uom_qty

    @api.onchange("product_id", "vendor_id")
    def _onchange_product_vendor(self):
        if self.product_id:
            supplierinfo = self._get_latest_supplierinfo(
                self.product_id, vendor=self.vendor_id or None
            )
            if supplierinfo:
                if not self.vendor_id:
                    self.vendor_id = supplierinfo.partner_id
                self.unit_price = supplierinfo.price

    @api.constrains("quantity", "unit_price", "purchase_uom_qty", "approval_limit")
    def _check_order_values(self):
        for order in self:
            if order.quantity <= 0 or order.purchase_uom_qty <= 0:
                raise ValidationError(
                    _("Kuantitas beli dan isi satuan beli harus lebih dari nol.")
                )
            if order.unit_price < 0 or order.approval_limit < 0:
                raise ValidationError(
                    _("Harga satuan beli dan batas persetujuan tidak boleh negatif.")
                )

    def _record_supplier_price_history(self):
        supplierinfo_model = self.env["product.supplierinfo"]
        for order in self:
            if order.state != "issued" or not order.approved_at:
                continue
            supplierinfo_model.create({
                "partner_id": order.vendor_id.id,
                "product_tmpl_id": order.product_id.product_tmpl_id.id,
                "product_id": order.product_id.id,
                "min_qty": order.quantity,
                "price": order.unit_price,
                "currency_id": order.currency_id.id,
                "company_id": order.env.company.id,
                "date_start": fields.Date.to_date(order.approved_at),
            })

    def action_confirm(self):
        if not (
            self.env.su or self.env.user.has_group("warkop.group_purchasing_manager")
        ):
            raise AccessError(
                _("Hanya Manajer Purchasing yang dapat mengonfirmasi PO.")
            )
        for order in self:
            if order.state not in ("draft", "rejected"):
                raise UserError(
                    _("Hanya PO berstatus Draf PO atau Ditolak yang dapat dikonfirmasi.")
                )
            if order.quantity <= 0 or order.unit_price <= 0:
                raise ValidationError(
                    _("Kuantitas beli dan harga satuan beli harus lebih dari nol.")
                )
            if order.amount >= order.approval_limit:
                order._transition(order.state, "waiting_approval")
            else:
                order._transition(
                    order.state,
                    "issued",
                    {
                        "approved_by": self.env.uid,
                        "approved_at": fields.Datetime.now(),
                    },
                )
                order._record_supplier_price_history()

    def action_approve(self):
        self._require_group("warkop.group_owner")
        for order in self:
            if order.state != "waiting_approval":
                raise UserError(
                    _("Hanya PO berstatus Menunggu Persetujuan yang dapat disetujui.")
                )
            order._transition(
                "waiting_approval",
                "issued",
                {
                    "approved_by": self.env.uid,
                    "approved_at": fields.Datetime.now(),
                },
            )
            order._record_supplier_price_history()

    def action_open_reject_wizard(self):
        self.ensure_one()
        self._require_group("warkop.group_owner")
        if self.state != "waiting_approval":
            raise UserError(
                _("Hanya PO berstatus Menunggu Persetujuan yang dapat ditolak.")
            )
        return {
            "name": _("Alasan Penolakan Purchase Order"),
            "type": "ir.actions.act_window",
            "res_model": "warkop.purchase.order.reject.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_order_id": self.id},
        }

    def action_reject(self, reason=None):
        self._require_group("warkop.group_owner")
        for order in self:
            if order.state != "waiting_approval":
                raise UserError(
                    _("Hanya PO berstatus Menunggu Persetujuan yang dapat ditolak.")
                )
            final_reason = (
                reason if reason is not None else (order.rejection_reason or "")
            ).strip()
            if not final_reason:
                raise ValidationError(_("Alasan penolakan wajib diisi."))
            order._transition(
                "waiting_approval",
                "draft",
                {"rejection_reason": final_reason},
            )

    def action_cancel(self):
        if not (
            self.env.su or self.env.user.has_group("warkop.group_purchasing_manager")
        ):
            raise AccessError(
                _("Hanya Manajer Purchasing yang dapat membatalkan PO.")
            )
        for order in self:
            if order.state != "draft":
                raise UserError(
                    _("Hanya PO berstatus Draf PO yang dapat dibatalkan.")
                )
            order._transition("draft", "cancelled")
