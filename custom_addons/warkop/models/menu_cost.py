from datetime import date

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
    line_ids = fields.One2many("warkop.menu.line", "menu_id", string="Komposisi Resep")
    hpp = fields.Float(string="HPP", tracking=True)
    margin_amount = fields.Float(string="Margin (Rp)", tracking=True)
    margin_percent = fields.Float(string="Margin (%)", tracking=True)
    last_calculated_at = fields.Datetime(
        string="Waktu Hitung HPP", readonly=True, tracking=True
    )
    state = fields.Selection(
        [
            ("incomplete", "Belum Lengkap"),
            ("needs_recalculation", "Perlu Dihitung Ulang"),
            ("calculated", "Terhitung"),
            ("inactive", "Nonaktif"),
        ],
        string="Status",
        default="incomplete",
        tracking=True,
    )

    _sql_constraints = [
        (
            "pos_code_unique",
            "unique(pos_code)",
            "Kode Menu Olsera harus unik dan tidak boleh sama dengan menu lain!",
        ),
    ]

    def action_recalculate(self):
        if not self.env.user.has_group("warkop.group_purchasing_manager"):
            raise AccessError(
                _("Only the Purchasing Manager can recalculate menu cost.")
            )
        for menu in self:
            complete = bool(menu.line_ids) and all(
                line.quantity > 0
                and line.uom_id
                and line.supplierinfo_id
                and line.unit_cost > 0
                for line in menu.line_ids
            )
            hpp = sum(line.subtotal_cost for line in menu.line_ids) if complete else 0.0
            menu.write(
                {
                    "hpp": hpp,
                    "margin_amount": menu.sale_price - hpp if complete else 0.0,
                    "margin_percent": (
                        (menu.sale_price - hpp) / menu.sale_price * 100.0
                        if complete and menu.sale_price
                        else 0.0
                    ),
                    "last_calculated_at": fields.Datetime.now(),
                    "state": (
                        "inactive"
                        if menu.state == "inactive"
                        else "calculated"
                        if complete
                        else "incomplete"
                    ),
                }
            )

    def write(self, vals):
        should_mark = bool({"sale_price", "line_ids"}.intersection(vals)) and (
            "state" not in vals
        )
        result = super().write(vals)
        if should_mark:
            self._mark_cost_state()
        return result

    @api.constrains("sale_price")
    def _check_menu_values(self):
        for menu in self:
            if menu.sale_price <= 0:
                raise ValidationError(_("Harga jual harus lebih dari nol."))

    def _mark_cost_state(self):
        active_menus = self.filtered(lambda menu: menu.state != "inactive")
        incomplete = active_menus.filtered(lambda menu: not menu.line_ids)
        needing_recalculation = active_menus - incomplete
        if incomplete:
            incomplete.write({"state": "incomplete"})
        if needing_recalculation:
            needing_recalculation.write({"state": "needs_recalculation"})

    def action_simulate_margin(
        self,
        hypothetical_sale_price=None,
        component_line=None,
        hypothetical_unit_cost=None,
    ):
        if not self.env.user.has_group("warkop.group_purchasing_manager"):
            raise AccessError(
                _("Only the Purchasing Manager can simulate menu margin.")
            )
        self.ensure_one()
        sale_price = (
            self.sale_price
            if hypothetical_sale_price is None
            else hypothetical_sale_price
        )
        hpp = self.hpp
        if hypothetical_unit_cost is not None and not component_line:
            raise UserError(_("Select one ingredient before simulating its price."))
        if component_line:
            component_line.ensure_one()
            if component_line.menu_id != self:
                raise UserError(_("The selected ingredient must belong to this menu."))
            if hypothetical_unit_cost is None or hypothetical_unit_cost <= 0:
                raise UserError(_("Simulation values are invalid."))
            hpp += (
                component_line.quantity
                * (1 + component_line.waste_percent / 100.0)
                * (hypothetical_unit_cost - component_line.unit_cost)
            )
        if sale_price <= 0:
            raise UserError(_("Simulation values are invalid."))
        return {
            "hpp": hpp,
            "margin_amount": sale_price - hpp,
            "margin_percent": (sale_price - hpp) / sale_price * 100.0,
        }

    def action_open_margin_wizard(self):
        if not self.env.user.has_group("warkop.group_purchasing_manager"):
            raise AccessError(
                _("Only the Purchasing Manager can simulate menu margin.")
            )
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
    uom_category_id = fields.Many2one(
        related="product_id.uom_id.category_id", readonly=True
    )
    quantity = fields.Float(required=True, string="Takaran")
    waste_percent = fields.Float(string="Waste (%)", default=0.0)
    uom_id = fields.Many2one(
        "uom.uom",
        required=True,
        string="Satuan",
        domain="[('category_id', '=', product_uom_category_id)]",
    )
    supplierinfo_id = fields.Many2one(
        "product.supplierinfo", compute="_compute_supplierinfo", string="Dasar Harga"
    )
    unit_cost = fields.Float(
        string="Harga Satuan", compute="_compute_unit_cost"
    )
    subtotal_cost = fields.Float(
        string="Subtotal HPP", compute="_compute_subtotal_cost"
    )

    @api.onchange("product_id")
    def _onchange_product_id(self):
        for line in self:
            if line.product_id:
                line.uom_id = line.product_id.uom_id

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("product_id") and not vals.get("uom_id"):
                product = self.env["product.product"].browse(vals["product_id"])
                vals["uom_id"] = product.uom_id.id
        lines = super().create(vals_list)
        lines._mark_menus_for_recalculation()
        return lines

    @api.depends("product_id", "quantity", "uom_id")
    def _compute_supplierinfo(self):
        today = fields.Date.context_today(self)
        supplierinfo_model = self.env["product.supplierinfo"].sudo()
        for line in self:
            line.supplierinfo_id = False
            if not line.product_id:
                continue
            candidates = supplierinfo_model.search(
                [
                    ("product_tmpl_id", "=", line.product_id.product_tmpl_id.id),
                    ("product_id", "in", [False, line.product_id.id]),
                    ("company_id", "in", [False, self.env.company.id]),
                ]
            )
            for candidate in sorted(
                candidates,
                key=lambda seller: (
                    seller.product_id == line.product_id,
                    seller.company_id == self.env.company,
                    seller.date_start or date.min,
                    seller.id,
                ),
                reverse=True,
            ):
                if candidate.date_start and candidate.date_start > today:
                    continue
                if candidate.date_end and candidate.date_end < today:
                    continue
                if candidate.price <= 0:
                    continue
                supplier_uom = (
                    candidate.product_uom
                    or line.product_id.uom_po_id
                    or line.product_id.uom_id
                )
                if (
                    line.uom_id
                    and supplier_uom.category_id == line.uom_id.category_id
                ):
                    line.supplierinfo_id = candidate
                    break

    @api.depends(
        "supplierinfo_id",
        "supplierinfo_id.price",
        "supplierinfo_id.currency_id",
        "supplierinfo_id.product_uom",
        "uom_id",
    )
    def _compute_unit_cost(self):
        for line in self:
            seller = line.supplierinfo_id.sudo()
            if not seller or not line.uom_id:
                line.unit_cost = 0.0
                continue
            supplier_uom = (
                seller.product_uom
                or line.product_id.uom_po_id
                or line.product_id.uom_id
            )
            company_currency = self.env.company.currency_id
            price = seller.currency_id._convert(
                seller.price,
                company_currency,
                self.env.company,
                fields.Date.context_today(line),
            )
            line.unit_cost = supplier_uom._compute_price(price, line.uom_id)

    @api.depends("quantity", "waste_percent", "unit_cost")
    def _compute_subtotal_cost(self):
        for line in self:
            effective_qty = line.quantity * (1 + line.waste_percent / 100.0)
            line.subtotal_cost = effective_qty * line.unit_cost

    @api.constrains("quantity", "waste_percent", "product_id", "uom_id")
    def _check_quantity(self):
        for line in self:
            if line.quantity <= 0:
                raise ValidationError(_("Takaran bahan pada resep harus lebih dari nol."))
            if line.waste_percent < 0:
                raise ValidationError(_("Persentase waste bahan tidak boleh negatif."))
            if line.uom_id.category_id != line.product_id.uom_id.category_id:
                raise ValidationError(
                    _(
                        "Satuan resep harus berada pada kategori satuan yang sama "
                        "dengan bahan baku."
                    )
                )

    def _mark_menus_for_recalculation(self):
        self.mapped("menu_id")._mark_cost_state()
        self.invalidate_recordset(["supplierinfo_id", "unit_cost", "subtotal_cost"])

    def write(self, vals):
        old_menus = self.mapped("menu_id")
        result = super().write(vals)
        (old_menus | self.mapped("menu_id"))._mark_cost_state()
        self.invalidate_recordset(["supplierinfo_id", "unit_cost", "subtotal_cost"])
        return result

    def unlink(self):
        menus = self.mapped("menu_id")
        result = super().unlink()
        menus._mark_cost_state()
        return result


class ProductSupplierInfo(models.Model):
    _inherit = "product.supplierinfo"

    def _mark_menu_costs_for_recalculation(self):
        product_ids = self.mapped("product_id").ids
        template_ids = self.mapped("product_tmpl_id").ids
        lines = self.env["warkop.menu.line"].sudo().search(
            [
                "|",
                ("product_id", "in", product_ids),
                ("product_id.product_tmpl_id", "in", template_ids),
            ]
        )
        lines.invalidate_recordset(["supplierinfo_id", "unit_cost", "subtotal_cost"])
        lines.mapped("menu_id")._mark_cost_state()

    @api.model_create_multi
    def create(self, vals_list):
        supplierinfos = super().create(vals_list)
        supplierinfos._mark_menu_costs_for_recalculation()
        return supplierinfos

    def write(self, vals):
        self._mark_menu_costs_for_recalculation()
        result = super().write(vals)
        self._mark_menu_costs_for_recalculation()
        return result

    def unlink(self):
        lines = self.env["warkop.menu.line"].sudo().search(
            [
                "|",
                ("product_id", "in", self.mapped("product_id").ids),
                ("product_id.product_tmpl_id", "in", self.mapped("product_tmpl_id").ids),
            ]
        )
        menus = lines.mapped("menu_id")
        result = super().unlink()
        lines.invalidate_recordset(["supplierinfo_id", "unit_cost", "subtotal_cost"])
        menus._mark_cost_state()
        return result
