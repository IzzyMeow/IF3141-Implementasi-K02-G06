from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


def _latest_supplierinfo_unit_cost(env, product, ref_date=None):
    """Return latest valid product.supplierinfo price normalized to product.uom_id,
    falling back to product.standard_price when no supplier price history exists."""
    if not product:
        return 0.0
    today = ref_date or fields.Date.context_today(env.user)
    domain = [
        ("product_tmpl_id", "=", product.product_tmpl_id.id),
        "|",
        ("product_id", "=", False),
        ("product_id", "=", product.id),
    ]
    candidates = env["product.supplierinfo"].sudo().search(domain)
    dated = [
        rec for rec in candidates
        if rec.date_start and rec.date_start <= today
        and (not rec.date_end or rec.date_end >= today)
    ]
    if dated:
        best = max(dated, key=lambda rec: (rec.date_start, rec.id))
    else:
        undated = [
            rec for rec in candidates
            if not rec.date_start and (not rec.date_end or rec.date_end >= today)
        ]
        best = max(undated, key=lambda rec: rec.id) if undated else False

    if best:
        from_uom = best.product_uom or product.uom_po_id or product.uom_id
        to_uom = product.uom_id
        if from_uom and to_uom and from_uom != to_uom and from_uom.category_id == to_uom.category_id:
            return from_uom._compute_price(best.price, to_uom)
        return best.price
    return product.standard_price


class WarkopMenu(models.Model):
    _name = "warkop.menu"
    _description = "Warkop Menu"
    _inherit = ["mail.thread"]

    name = fields.Char(required=True, tracking=True)
    pos_code = fields.Char(
        string="Kode Menu Olsera",
        required=True,
        copy=False,
        index=True,
        help="Kode unik menu pada POS Olsera yang digunakan untuk pencocokan impor CSV.",
    )
    sale_price = fields.Float(required=True, tracking=True)
    waste_percent = fields.Float(string="Toleransi Waste Menu (%)", default=0)
    line_ids = fields.One2many("warkop.menu.line", "menu_id", string="Komposisi Resep")
    hpp = fields.Float(string="HPP", compute="_compute_cost", store=True, tracking=True)
    margin_amount = fields.Float(string="Margin (Rp)", compute="_compute_cost", store=True, tracking=True)
    margin_percent = fields.Float(string="Margin (%)", compute="_compute_cost", store=True, tracking=True)
    last_calculated_at = fields.Datetime(string="Terakhir Dihitung", readonly=True, tracking=True)
    state = fields.Selection([
        ("incomplete", "Belum Lengkap"),
        ("needs_recalculation", "Perlu Dihitung Ulang"),
        ("calculated", "Terhitung"),
        ("inactive", "Nonaktif"),
    ], string="Status", default="incomplete", tracking=True)

    _sql_constraints = [
        ("pos_code_unique", "unique(pos_code)",
         "Kode Menu Olsera harus unik dan tidak boleh sama dengan menu lain!"),
    ]

    @api.depends(
        "line_ids.quantity",
        "line_ids.uom_id",
        "line_ids.waste_percent",
        "line_ids.product_id",
        "line_ids.unit_cost",
        "line_ids.subtotal_cost",
        "waste_percent",
        "sale_price",
    )
    def _compute_cost(self):
        for menu in self:
            base_cost = sum(line.subtotal_cost for line in menu.line_ids)
            menu.hpp = base_cost * (1 + menu.waste_percent / 100.0)
            menu.margin_amount = menu.sale_price - menu.hpp
            menu.margin_percent = (
                menu.margin_amount / menu.sale_price * 100.0 if menu.sale_price else 0.0
            )
            if not menu.line_ids or any(
                not line.product_id or line.quantity <= 0 or line.unit_cost <= 0
                for line in menu.line_ids
            ):
                if menu.state != "inactive":
                    menu.state = "incomplete"
            elif menu.state not in ("inactive", "needs_recalculation"):
                menu.state = "calculated"

    def action_recalculate(self):
        if not self.env.user.has_group("warkop.group_purchasing_manager"):
            raise AccessError(_("Hanya Manajer Purchasing yang dapat menghitung ulang HPP menu."))
        now = fields.Datetime.now()
        for menu in self:
            menu.line_ids._compute_unit_cost()
            menu.line_ids._compute_subtotal_cost()
        self._compute_cost()
        for menu in self:
            has_complete_lines = bool(menu.line_ids) and all(
                line.product_id and line.quantity > 0 and line.unit_cost > 0
                for line in menu.line_ids
            )
            vals = {"last_calculated_at": now}
            if menu.state != "inactive":
                vals["state"] = "calculated" if has_complete_lines else "incomplete"
            menu.write(vals)

    def write(self, vals):
        recalculation_fields = {"sale_price", "waste_percent", "line_ids"}
        should_mark = bool(recalculation_fields.intersection(vals)) and "state" not in vals
        result = super().write(vals)
        if should_mark:
            menus_to_mark = self.filtered(
                lambda menu: menu.state != "inactive" and menu.line_ids
            )
            if menus_to_mark:
                super(WarkopMenu, menus_to_mark).write(
                    {"state": "needs_recalculation"}
                )
        return result

    @api.constrains("sale_price", "waste_percent")
    def _check_menu_values(self):
        for menu in self:
            if menu.sale_price <= 0 or menu.waste_percent < 0:
                raise ValidationError(_("Harga jual harus lebih dari nol dan persentase waste tidak boleh negatif."))

    def action_simulate_margin(
        self, hypothetical_sale_price=None, hypothetical_unit_cost=None
    ):
        if not self.env.user.has_group("warkop.group_purchasing_manager"):
            raise AccessError(_("Hanya Manajer Purchasing yang dapat melakukan simulasi margin."))
        self.ensure_one()
        sale_price = (
            self.sale_price if hypothetical_sale_price is None else hypothetical_sale_price
        )
        hpp = self.hpp if hypothetical_unit_cost is None else hypothetical_unit_cost
        if sale_price <= 0 or hpp < 0:
            raise UserError(_("Nilai simulasi tidak valid."))
        return {
            "hpp": hpp,
            "margin_amount": sale_price - hpp,
            "margin_percent": (sale_price - hpp) / sale_price * 100,
        }

    def action_open_margin_wizard(self):
        if not self.env.user.has_group("warkop.group_purchasing_manager"):
            raise AccessError(_("Hanya Manajer Purchasing yang dapat melakukan simulasi margin."))
        self.ensure_one()
        return {
            "name": _("Simulasi Margin: %s") % self.name,
            "type": "ir.actions.act_window",
            "res_model": "warkop.margin.simulation.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_menu_id": self.id,
                "default_simulated_sale_price": self.sale_price,
                "default_simulated_hpp": self.hpp,
            },
        }


class WarkopMenuLine(models.Model):
    _name = "warkop.menu.line"
    _description = "Menu Recipe Line"
    _rec_name = "product_id"

    menu_id = fields.Many2one("warkop.menu", required=True, ondelete="cascade")
    product_id = fields.Many2one("product.product", required=True, string="Bahan Baku")
    product_uom_category_id = fields.Many2one(
        related="product_id.uom_id.category_id", readonly=True
    )
    quantity = fields.Float(required=True, string="Takaran")
    waste_percent = fields.Float(string="Waste (%)", default=0.0)
    uom_id = fields.Many2one(
        "uom.uom",
        string="Satuan",
        domain="[('category_id', '=', product_uom_category_id)]",
    )
    unit_cost = fields.Float(
        string="Harga Satuan", compute="_compute_unit_cost", store=True
    )
    subtotal_cost = fields.Float(
        string="Subtotal HPP", compute="_compute_subtotal_cost", store=True
    )

    @api.onchange("product_id")
    def _onchange_product_id(self):
        for line in self:
            if line.product_id:
                line.uom_id = line.product_id.uom_id

    @api.depends("product_id", "product_id.standard_price", "product_id.seller_ids.price", "product_id.seller_ids.date_start")
    def _compute_unit_cost(self):
        for line in self:
            line.unit_cost = _latest_supplierinfo_unit_cost(self.env, line.product_id)

    def _quantity_in_stock_uom(self):
        self.ensure_one()
        if (
            self.uom_id
            and self.product_id
            and self.product_id.uom_id
            and self.uom_id != self.product_id.uom_id
            and self.uom_id.category_id == self.product_id.uom_id.category_id
        ):
            return self.uom_id._compute_quantity(self.quantity, self.product_id.uom_id)
        return self.quantity

    @api.depends("quantity", "uom_id", "waste_percent", "unit_cost", "product_id.uom_id")
    def _compute_subtotal_cost(self):
        for line in self:
            base_qty = line._quantity_in_stock_uom()
            effective_qty = base_qty * (1 + line.waste_percent / 100.0)
            line.subtotal_cost = effective_qty * line.unit_cost

    @api.constrains("quantity", "waste_percent", "uom_id", "product_id")
    def _check_quantity(self):
        for line in self:
            if line.quantity <= 0:
                raise ValidationError(_("Takaran bahan pada resep harus lebih dari nol."))
            if line.waste_percent < 0:
                raise ValidationError(_("Persentase waste bahan tidak boleh negatif."))
            if (
                line.uom_id
                and line.product_id
                and line.uom_id.category_id != line.product_id.uom_id.category_id
            ):
                raise ValidationError(
                    _("Satuan resep harus berada pada kategori satuan yang sama dengan bahan baku.")
                )

    def _mark_menus_for_recalculation(self):
        self.mapped("menu_id").filtered(
            lambda menu: menu.state != "inactive" and menu.line_ids
        ).write({"state": "needs_recalculation"})

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("product_id") and not vals.get("uom_id"):
                product = self.env["product.product"].browse(vals["product_id"])
                vals["uom_id"] = product.uom_id.id
        lines = super().create(vals_list)
        lines._mark_menus_for_recalculation()
        return lines

    def write(self, vals):
        result = super().write(vals)
        self._mark_menus_for_recalculation()
        return result

    def unlink(self):
        menus = self.mapped("menu_id")
        result = super().unlink()
        menus.filtered(
            lambda menu: menu.state != "inactive" and menu.line_ids
        ).write(
            {"state": "needs_recalculation"}
        )
        return result


class ProductProduct(models.Model):
    _inherit = "product.product"

    def write(self, vals):
        menus_to_mark = self.env["warkop.menu"]
        if "standard_price" in vals:
            menus_to_mark = self.env["warkop.menu"].sudo().search([
                ("line_ids.product_id", "in", self.ids),
                ("state", "!=", "inactive"),
            ])

        result = super().write(vals)
        if menus_to_mark:
            menus_to_mark.write({"state": "needs_recalculation"})
        return result


class ProductSupplierinfo(models.Model):
    _inherit = "product.supplierinfo"

    def _mark_affected_menus(self):
        tmpl_ids = self.mapped("product_tmpl_id").ids
        if not tmpl_ids:
            return
        menus = self.env["warkop.menu"].sudo().search([
            ("line_ids.product_id.product_tmpl_id", "in", tmpl_ids),
            ("state", "!=", "inactive"),
        ])
        if menus:
            menus.write({"state": "needs_recalculation"})

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._mark_affected_menus()
        return records

    def write(self, vals):
        result = super().write(vals)
        if any(k in vals for k in ("price", "date_start", "date_end", "product_uom", "product_tmpl_id", "product_id")):
            self._mark_affected_menus()
        return result

    def unlink(self):
        tmpl_ids = self.mapped("product_tmpl_id").ids
        result = super().unlink()
        if tmpl_ids:
            menus = self.env["warkop.menu"].sudo().search([
                ("line_ids.product_id.product_tmpl_id", "in", tmpl_ids),
                ("state", "!=", "inactive"),
            ])
            if menus:
                menus.write({"state": "needs_recalculation"})
        return result


class WarkopMarginSimulationWizard(models.TransientModel):
    _name = "warkop.margin.simulation.wizard"
    _description = "Wizard Simulasi Margin Menu"

    menu_id = fields.Many2one("warkop.menu", string="Menu", required=True, readonly=True)
    current_sale_price = fields.Float(
        related="menu_id.sale_price", string="Harga Jual Saat Ini", readonly=True
    )
    current_hpp = fields.Float(related="menu_id.hpp", string="HPP Saat Ini", readonly=True)
    current_margin_percent = fields.Float(
        related="menu_id.margin_percent", string="Margin Saat Ini (%)", readonly=True
    )
    ingredient_line_id = fields.Many2one(
        "warkop.menu.line",
        string="Bahan Disimulasikan (Opsional)",
        domain="[('menu_id', '=', menu_id)]",
    )
    simulated_ingredient_price = fields.Float(
        string="Harga Beli Hipotetis Bahan",
        help="Harga beli hipotetis dalam satuan stok bahan terpilih.",
    )
    simulated_sale_price = fields.Float(string="Simulasi Harga Jual", required=True)
    simulated_hpp = fields.Float(string="Simulasi HPP", required=True)
    projected_margin_amount = fields.Float(
        string="Proyeksi Margin (Rp)", compute="_compute_projection"
    )
    projected_margin_percent = fields.Float(
        string="Proyeksi Margin (%)", compute="_compute_projection"
    )
    margin_diff_percent = fields.Float(
        string="Selisih Margin (%)", compute="_compute_projection"
    )

    @api.onchange("ingredient_line_id")
    def _onchange_ingredient_line_id(self):
        for wizard in self:
            if wizard.ingredient_line_id:
                wizard.simulated_ingredient_price = wizard.ingredient_line_id.unit_cost
            else:
                wizard.simulated_ingredient_price = 0.0
                wizard.simulated_hpp = wizard.menu_id.hpp

    @api.onchange("ingredient_line_id", "simulated_ingredient_price")
    def _onchange_simulated_ingredient_price(self):
        for wizard in self:
            if not wizard.menu_id or not wizard.ingredient_line_id:
                continue
            if wizard.simulated_ingredient_price < 0:
                continue
            base_cost = 0.0
            for line in wizard.menu_id.line_ids:
                qty = line._quantity_in_stock_uom() * (1 + line.waste_percent / 100.0)
                unit_price = (
                    wizard.simulated_ingredient_price
                    if line.id == wizard.ingredient_line_id.id
                    else line.unit_cost
                )
                base_cost += qty * unit_price
            wizard.simulated_hpp = base_cost * (1 + wizard.menu_id.waste_percent / 100.0)

    @api.depends("simulated_sale_price", "simulated_hpp", "current_margin_percent")
    def _compute_projection(self):
        for wizard in self:
            if wizard.simulated_sale_price <= 0 or wizard.simulated_hpp < 0:
                wizard.projected_margin_amount = 0.0
                wizard.projected_margin_percent = 0.0
                wizard.margin_diff_percent = 0.0
                continue
            margin_amount = wizard.simulated_sale_price - wizard.simulated_hpp
            margin_percent = margin_amount / wizard.simulated_sale_price * 100.0
            wizard.projected_margin_amount = margin_amount
            wizard.projected_margin_percent = margin_percent
            wizard.margin_diff_percent = margin_percent - wizard.current_margin_percent
