from psycopg2 import IntegrityError

from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase


class TestMenuCost(TransactionCase):
    def setUp(self):
        super().setUp()
        self.manager = self.env["res.users"].create({
            "name": "Menu Cost Manager",
            "login": "menu_cost_manager",
            "groups_id": [(6, 0, [
                self.env.ref("warkop.group_purchasing_manager").id,
            ])],
        })

    def _create_menu(self, pos_code, sale_price=10000):
        return self.env["warkop.menu"].create({
            "name": "Menu " + pos_code,
            "pos_code": pos_code,
            "sale_price": sale_price,
        })

    def _create_product(self, name, uom=None, purchase_uom=None, standard_price=0):
        unit = uom or self.env.ref("uom.product_uom_unit")
        template = self.env["product.template"].create({
            "name": name,
            "type": "consu",
            "uom_id": unit.id,
            "uom_po_id": (purchase_uom or unit).id,
            "standard_price": standard_price,
        })
        return template.product_variant_id

    def _create_supplier_price(self, product, price, uom=None):
        vendor = self.env["res.partner"].create({
            "name": "Vendor " + product.name,
            "supplier_rank": 1,
        })
        return self.env["product.supplierinfo"].create({
            "partner_id": vendor.id,
            "product_tmpl_id": product.product_tmpl_id.id,
            "product_id": product.id,
            "product_uom": (uom or product.uom_id).id,
            "price": price,
            "currency_id": self.env.company.currency_id.id,
        })

    def test_pos_code_must_be_unique_and_seed_contains_all_codes(self):
        for number in range(1, 8):
            self.assertTrue(self.env.ref("warkop.mn%03d" % number))

        self._create_menu("TEST001")
        with self.assertRaises(IntegrityError):
            with self.cr.savepoint():
                self._create_menu("TEST001")

    def test_cost_uses_supplier_price_and_waste_per_ingredient(self):
        noodle = self._create_product("Noodles")
        other = self._create_product("Other ingredient")
        self._create_supplier_price(noodle, 1000)
        self._create_supplier_price(other, 3500)
        menu = self._create_menu("TEST002")
        noodle_line = self.env["warkop.menu.line"].create({
            "menu_id": menu.id,
            "product_id": noodle.id,
            "quantity": 1,
            "waste_percent": 2,
        })
        self.env["warkop.menu.line"].create({
            "menu_id": menu.id,
            "product_id": other.id,
            "quantity": 1,
        })

        self.assertAlmostEqual(noodle_line.subtotal_cost, 1020)
        menu.with_user(self.manager).action_recalculate()
        self.assertAlmostEqual(menu.hpp, 4520)
        self.assertAlmostEqual(menu.margin_amount, 5480)
        self.assertAlmostEqual(menu.margin_percent, 54.8)
        self.assertTrue(menu.last_calculated_at)
        self.assertEqual(menu.state, "calculated")
        tracked_fields = menu.message_ids.mapped("tracking_value_ids.field.name")
        self.assertIn("hpp", tracked_fields)
        self.assertIn("last_calculated_at", tracked_fields)

    def test_each_recipe_ingredient_uses_its_own_waste_percentage(self):
        noodles = self._create_product("Waste test noodles")
        eggs = self._create_product("Waste test eggs")
        self._create_supplier_price(noodles, 1000)
        self._create_supplier_price(eggs, 500)
        menu = self._create_menu("TEST006", sale_price=5000)
        self.env["warkop.menu.line"].create({
            "menu_id": menu.id,
            "product_id": noodles.id,
            "quantity": 2,
            "waste_percent": 0,
        })
        self.env["warkop.menu.line"].create({
            "menu_id": menu.id,
            "product_id": eggs.id,
            "quantity": 1,
            "waste_percent": 10,
        })

        menu.with_user(self.manager).action_recalculate()
        self.assertAlmostEqual(menu.hpp, 2550)

    def test_recipe_uom_converts_supplier_price_and_rejects_other_categories(self):
        gram = self.env.ref("uom.product_uom_gram")
        kilogram = self.env.ref("uom.product_uom_kgm")
        product = self._create_product(
            "Rice", uom=gram, purchase_uom=kilogram
        )
        self._create_supplier_price(product, 10000, uom=kilogram)
        menu = self._create_menu("TEST003")
        line = self.env["warkop.menu.line"].create({
            "menu_id": menu.id,
            "product_id": product.id,
            "quantity": 250,
        })
        self.assertAlmostEqual(line.unit_cost, 10)
        self.assertAlmostEqual(line.subtotal_cost, 2500)

        with self.assertRaises(ValidationError):
            with self.cr.savepoint():
                self.env["warkop.menu.line"].create({
                    "menu_id": menu.id,
                    "product_id": product.id,
                    "quantity": 1,
                    "uom_id": self.env.ref("uom.product_uom_unit").id,
                })

    def test_missing_price_is_incomplete_and_new_price_requires_recalculation(self):
        product = self._create_product("Ingredient", standard_price=500)
        menu = self._create_menu("TEST004")
        self.env["warkop.menu.line"].create({
            "menu_id": menu.id,
            "product_id": product.id,
            "quantity": 2,
        })
        self.assertEqual(menu.with_user(self.manager).line_ids.unit_cost, 0)
        menu.with_user(self.manager).action_recalculate()
        self.assertEqual(menu.state, "incomplete")
        self.assertEqual(menu.hpp, 0)
        self.assertTrue(menu.last_calculated_at)

        supplier_price = self._create_supplier_price(product, 300)
        self.assertEqual(menu.state, "needs_recalculation")
        menu.with_user(self.manager).action_recalculate()
        self.assertEqual(menu.state, "calculated")
        self.assertAlmostEqual(menu.hpp, 600)

        supplier_price.write({"price": 350})
        self.assertEqual(menu.state, "needs_recalculation")
        self.assertAlmostEqual(menu.with_user(self.manager).line_ids.unit_cost, 350)

    def test_simulation_changes_one_ingredient_without_saving_menu_values(self):
        product = self._create_product("Ingredient")
        self._create_supplier_price(product, 100)
        menu = self._create_menu("TEST005", sale_price=1000)
        line = self.env["warkop.menu.line"].create({
            "menu_id": menu.id,
            "product_id": product.id,
            "quantity": 2,
            "waste_percent": 2,
        })
        manager_menu = menu.with_user(self.manager)
        manager_menu.action_recalculate()
        values_before = (menu.hpp, menu.sale_price, menu.margin_percent)
        wizard = self.env["warkop.margin.simulation.wizard"].with_user(
            self.manager
        ).create({
            "menu_id": menu.id,
            "simulated_sale_price": 1200,
            "component_line_id": line.id,
            "hypothetical_unit_cost": 150,
        })

        self.assertAlmostEqual(wizard.simulated_hpp, 306)
        self.assertAlmostEqual(wizard.projected_margin_amount, 894)
        self.assertAlmostEqual(wizard.projected_margin_percent, 74.5)
        self.assertEqual(
            (menu.hpp, menu.sale_price, menu.margin_percent), values_before
        )

    def test_owner_and_finance_can_read_menu_models_but_cannot_simulate(self):
        owner = self.env["res.users"].create({
            "name": "Menu Cost Owner",
            "login": "menu_cost_owner",
            "groups_id": [(6, 0, [self.env.ref("warkop.group_owner").id])],
        })
        finance = self.env["res.users"].create({
            "name": "Menu Cost Finance",
            "login": "menu_cost_finance",
            "groups_id": [(6, 0, [self.env.ref("warkop.group_finance_manager").id])],
        })
        for user in (owner, finance):
            self.assertTrue(
                self.env["warkop.menu"].with_user(user).check_access_rights(
                    "read", raise_exception=False
                )
            )
            self.assertTrue(
                self.env["warkop.menu.line"].with_user(user).check_access_rights(
                    "read", raise_exception=False
                )
            )
            with self.assertRaises(AccessError):
                self._create_menu("SIM-" + user.login).with_user(
                    user
                ).action_open_margin_wizard()
