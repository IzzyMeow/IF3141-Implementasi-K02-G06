from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


class WarkopMarginSimulationWizard(models.TransientModel):
    _name = "warkop.margin.simulation.wizard"
    _description = "Wizard Simulasi Margin Menu"

    menu_id = fields.Many2one(
        "warkop.menu", string="Menu", required=True, readonly=True
    )
    current_sale_price = fields.Float(
        related="menu_id.sale_price", string="Harga Jual Saat Ini", readonly=True
    )
    current_hpp = fields.Float(
        related="menu_id.hpp", string="HPP Saat Ini", readonly=True
    )
    current_margin_percent = fields.Float(
        related="menu_id.margin_percent", string="Margin Saat Ini (%)", readonly=True
    )
    simulated_sale_price = fields.Float(string="Simulasi Harga Jual", required=True)
    component_line_id = fields.Many2one(
        "warkop.menu.line", string="Bahan yang Disimulasikan"
    )
    hypothetical_unit_cost = fields.Float(string="Simulasi Harga Beli per Satuan")
    simulated_hpp = fields.Float(
        string="HPP Simulasi", compute="_compute_projection"
    )
    projected_margin_amount = fields.Float(
        string="Proyeksi Margin (Rp)", compute="_compute_projection"
    )
    projected_margin_percent = fields.Float(
        string="Proyeksi Margin (%)", compute="_compute_projection"
    )
    margin_diff_percent = fields.Float(
        string="Selisih Margin (%)", compute="_compute_projection"
    )

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.user.has_group("warkop.group_purchasing_manager"):
            raise AccessError(
                _("Only the Purchasing Manager can simulate menu margin.")
            )
        return super().create(vals_list)

    @api.constrains("menu_id", "simulated_sale_price", "component_line_id",
                    "hypothetical_unit_cost")
    def _check_simulation(self):
        for wizard in self:
            if wizard.simulated_sale_price <= 0:
                raise ValidationError(_("Simulation sale price must be positive."))
            if (
                wizard.component_line_id
                and wizard.component_line_id.menu_id != wizard.menu_id
            ):
                raise ValidationError(
                    _("The selected ingredient must belong to this menu.")
                )
            if wizard.component_line_id and wizard.hypothetical_unit_cost <= 0:
                raise ValidationError(
                    _("Simulation ingredient price must be positive.")
                )
            if not wizard.component_line_id and wizard.hypothetical_unit_cost:
                raise ValidationError(
                    _("Select one ingredient before simulating its price.")
                )

    @api.depends(
        "menu_id.hpp",
        "component_line_id.quantity",
        "component_line_id.waste_percent",
        "component_line_id.unit_cost",
        "hypothetical_unit_cost",
        "simulated_sale_price",
        "current_margin_percent",
    )
    def _compute_projection(self):
        for wizard in self:
            hpp = wizard.current_hpp
            if wizard.component_line_id:
                line = wizard.component_line_id
                hpp += (
                    line.quantity
                    * (1 + line.waste_percent / 100.0)
                    * (wizard.hypothetical_unit_cost - line.unit_cost)
                )
            margin_amount = wizard.simulated_sale_price - hpp
            margin_percent = (
                margin_amount / wizard.simulated_sale_price * 100.0
                if wizard.simulated_sale_price > 0
                else 0.0
            )
            wizard.simulated_hpp = hpp
            wizard.projected_margin_amount = margin_amount
            wizard.projected_margin_percent = margin_percent
            wizard.margin_diff_percent = margin_percent - wizard.current_margin_percent
