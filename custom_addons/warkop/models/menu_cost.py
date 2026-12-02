from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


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
    hpp = fields.Float(string="HPP", compute="_compute_cost", store=True)
    margin_amount = fields.Float(string="Margin (Rp)", compute="_compute_cost", store=True)
    margin_percent = fields.Float(string="Margin (%)", compute="_compute_cost", store=True)
    state = fields.Selection([
        ("incomplete", "Incomplete"), ("needs_recalculation", "Needs Recalculation"),
        ("calculated", "Calculated"), ("inactive", "Inactive"),
    ], default="incomplete", tracking=True)

    _sql_constraints = [
        ("pos_code_unique", "unique(pos_code)",
         "Kode Menu Olsera harus unik dan tidak boleh sama dengan menu lain!"),
    ]

    @api.depends(
        "line_ids.quantity",
        "line_ids.waste_percent",
        "line_ids.product_id",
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
                not line.product_id or line.quantity <= 0 for line in menu.line_ids
            ):
                menu.state = "incomplete"
            elif menu.state not in ("inactive", "needs_recalculation"):
                menu.state = "calculated"

    def action_recalculate(self):
        if not self.env.user.has_group("warkop.group_purchasing_manager"):
            raise AccessError(_("Only the Purchasing Manager can recalculate menu cost."))
        self._compute_cost()
        for menu in self:
            if menu.state == "needs_recalculation":
                menu.state = "calculated" if menu.line_ids else "incomplete"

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
                raise ValidationError(_("Sale price must be positive and waste cannot be negative."))

    def action_simulate_margin(
        self, hypothetical_sale_price=None, hypothetical_unit_cost=None
    ):
        if not self.env.user.has_group("warkop.group_purchasing_manager"):
            raise AccessError(_("Only the Purchasing Manager can simulate menu margin."))
        self.ensure_one()
        sale_price = (
            self.sale_price if hypothetical_sale_price is None else hypothetical_sale_price
        )
        hpp = self.hpp if hypothetical_unit_cost is None else hypothetical_unit_cost
        if sale_price <= 0 or hpp < 0:
            raise UserError(_("Simulation values are invalid."))
        return {
            "hpp": hpp,
            "margin_amount": sale_price - hpp,
            "margin_percent": (sale_price - hpp) / sale_price * 100,
        }

    def action_open_margin_wizard(self):
        if not self.env.user.has_group("warkop.group_purchasing_manager"):
            raise AccessError(_("Only the Purchasing Manager can simulate menu margin."))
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

    menu_id = fields.Many2one("warkop.menu", required=True, ondelete="cascade")
    product_id = fields.Many2one("product.product", required=True, string="Bahan Baku")
    quantity = fields.Float(required=True, string="Takaran")
    waste_percent = fields.Float(string="Waste (%)", default=0.0)
    uom_id = fields.Many2one(related="product_id.uom_id", readonly=True, string="Satuan")
    unit_cost = fields.Float(
        related="product_id.standard_price", readonly=True, string="Harga Satuan"
    )
    subtotal_cost = fields.Float(
        string="Subtotal HPP", compute="_compute_subtotal_cost", store=True
    )

    @api.depends("quantity", "waste_percent", "product_id.standard_price")
    def _compute_subtotal_cost(self):
        for line in self:
            effective_qty = line.quantity * (1 + line.waste_percent / 100.0)
            line.subtotal_cost = effective_qty * line.product_id.standard_price

    @api.constrains("quantity", "waste_percent")
    def _check_quantity(self):
        for line in self:
            if line.quantity <= 0:
                raise ValidationError(_("Recipe quantity must be positive."))
            if line.waste_percent < 0:
                raise ValidationError(_("Recipe line waste cannot be negative."))

    def _mark_menus_for_recalculation(self):
        self.mapped("menu_id").filtered(
            lambda menu: menu.state != "inactive" and menu.line_ids
        ).write({"state": "needs_recalculation"})

    @api.model_create_multi
    def create(self, vals_list):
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
