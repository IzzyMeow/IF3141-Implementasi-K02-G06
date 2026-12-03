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

    def test_supplierinfo_price_and_uom_conversion_and_ingredient_simulation(self):
        uom_kg = self.env.ref("uom.product_uom_kgm")
        uom_g = self.env.ref("uom.product_uom_gram")
        vendor = self.env["res.partner"].create({"name": "Pemasok Uji FR04", "supplier_rank": 1})
        product = self.env["product.product"].create({
            "name": "Beras Uji FR04",
            "uom_id": uom_g.id,
            "uom_po_id": uom_kg.id,
            "standard_price": 10,
        })
        # Supplier sells Rp15.000 / kg -> Rp15 / gram
        self.env["product.supplierinfo"].create({
            "partner_id": vendor.id,
            "product_tmpl_id": product.product_tmpl_id.id,
            "product_uom": uom_kg.id,
            "price": 15000,
            "date_start": "2026-12-01",
        })
        menu = self._create_menu("TEST004", sale_price=10000)
        line = self.env["warkop.menu.line"].create({
            "menu_id": menu.id,
            "product_id": product.id,
            "quantity": 0.2,
            "uom_id": uom_kg.id,
            "waste_percent": 5,
        })
        # 0.2 kg = 200 g; 200 * 1.05 * 15 = 3150
        self.assertAlmostEqual(line.unit_cost, 15.0)
        self.assertAlmostEqual(line.subtotal_cost, 3150.0)
        self.assertAlmostEqual(menu.hpp, 3150.0)

        manager_group = self.env.ref("warkop.group_purchasing_manager")
        manager = self.env["res.users"].create({
            "name": "FR04 Purchasing Manager",
            "login": "fr04_purchasing_mgr",
            "groups_id": [(6, 0, [manager_group.id])],
        })
        menu.with_user(manager).action_recalculate()
        self.assertEqual(menu.state, "calculated")
        self.assertTrue(menu.last_calculated_at)

        # Adding a newer supplier price marks menu needs_recalculation
        self.env["product.supplierinfo"].create({
            "partner_id": vendor.id,
            "product_tmpl_id": product.product_tmpl_id.id,
            "product_uom": uom_kg.id,
            "price": 20000,
            "date_start": "2026-12-02",
        })
        self.assertEqual(menu.state, "needs_recalculation")
        menu.with_user(manager).action_recalculate()
        self.assertAlmostEqual(menu.hpp, 4200.0)

        # Simulate hypothetical ingredient price = Rp25/g -> 200 * 1.05 * 25 = 5250
        wiz = self.env["warkop.margin.simulation.wizard"].new({
            "menu_id": menu.id,
            "simulated_sale_price": 10000,
            "simulated_hpp": menu.hpp,
            "ingredient_line_id": line.id,
            "simulated_ingredient_price": 25.0,
        })
        wiz._onchange_simulated_ingredient_price()
        self.assertAlmostEqual(wiz.simulated_hpp, 5250.0)
        self.assertAlmostEqual(wiz.projected_margin_amount, 4750.0)
        self.assertAlmostEqual(menu.hpp, 4200.0)
