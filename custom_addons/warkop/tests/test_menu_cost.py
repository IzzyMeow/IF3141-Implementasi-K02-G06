from psycopg2 import IntegrityError

from odoo.tests.common import TransactionCase


class TestMenuCost(TransactionCase):
    def _create_menu(self, pos_code, sale_price=1000):
        return self.env["warkop.menu"].create({
            "name": "Menu " + pos_code,
            "pos_code": pos_code,
            "sale_price": sale_price,
        })

    def test_pos_code_must_be_unique(self):
        self._create_menu("TEST001")

        with self.assertRaises(IntegrityError):
            with self.cr.savepoint():
                self._create_menu("TEST001")

    def test_recipe_waste_is_included_and_state_waits_for_recalculation(self):
        product = self.env["product.product"].create({
            "name": "Test ingredient",
            "standard_price": 100,
        })
        menu = self._create_menu("TEST002")
        self.env["warkop.menu.line"].create({
            "menu_id": menu.id,
            "product_id": product.id,
            "quantity": 2,
            "waste_percent": 10,
        })

        self.assertAlmostEqual(menu.line_ids.subtotal_cost, 220)
        self.assertAlmostEqual(menu.hpp, 220)
        self.assertEqual(menu.state, "needs_recalculation")

        manager_group = self.env.ref("warkop.group_purchasing_manager")
        manager = self.env["res.users"].create({
            "name": "Menu Cost Manager",
            "login": "menu_cost_manager",
            "groups_id": [(6, 0, [manager_group.id])],
        })
        manager_menu = menu.with_user(manager)
        manager_menu.action_recalculate()
        self.assertEqual(manager_menu.state, "calculated")

        simulation = manager_menu.action_simulate_margin(hypothetical_unit_cost=0)
        self.assertEqual(simulation["hpp"], 0)

        manager_menu.write({"sale_price": 1200})
        self.assertEqual(manager_menu.state, "needs_recalculation")

        manager_menu.action_recalculate()
        product.write({"standard_price": 200})
        self.assertEqual(manager_menu.state, "needs_recalculation")
        self.assertAlmostEqual(menu.hpp, 440)

    def test_margin_simulation_does_not_change_menu_values(self):
        menu = self._create_menu("TEST003", sale_price=1000)
        wizard = self.env["warkop.margin.simulation.wizard"].create({
            "menu_id": menu.id,
            "simulated_sale_price": 1200,
            "simulated_hpp": 600,
        })

        self.assertEqual(wizard.projected_margin_amount, 600)
        self.assertEqual(wizard.projected_margin_percent, 50)
        self.assertEqual(menu.sale_price, 1000)
