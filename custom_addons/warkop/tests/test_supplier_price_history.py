from odoo.tests.common import TransactionCase


class TestSupplierPriceHistory(TransactionCase):
    def test_supplier_prices_are_appended_only_when_purchase_order_is_issued(self):
        product = self.env["product.product"].create({
            "name": "Supplier history ingredient",
        })
        vendor = self.env["res.partner"].create({
            "name": "Supplier history vendor",
            "supplier_rank": 1,
        })
        branch = self.env.ref("warkop.branch_dago")
        manager_group = self.env.ref("warkop.group_purchasing_manager")
        manager = self.env["res.users"].create({
            "name": "Supplier History Manager",
            "login": "supplier_history_manager",
            "groups_id": [(6, 0, [manager_group.id])],
        })
        order_model = self.env["warkop.purchase.order"]
        supplierinfo_model = self.env["product.supplierinfo"]

        first_order = order_model.create({
            "branch_id": branch.id,
            "product_id": product.id,
            "vendor_id": vendor.id,
            "quantity": 2,
            "unit_price": 100,
            "approval_limit": 1000,
        })
        first_order.with_user(manager).action_confirm()

        history = supplierinfo_model.search([
            ("product_id", "=", product.id),
            ("partner_id", "=", vendor.id),
        ])
        self.assertEqual(len(history), 1)
        self.assertEqual(history.price, 100)
        self.assertEqual(history.min_qty, 2)
        self.assertEqual(history.create_uid, manager)

        second_order = order_model.create({
            "branch_id": branch.id,
            "product_id": product.id,
            "vendor_id": vendor.id,
            "quantity": 3,
            "unit_price": 125,
            "approval_limit": 200,
        })
        second_order.action_confirm()
        self.assertEqual(second_order.state, "waiting_approval")
        self.assertEqual(len(history), 1)

        owner_group = self.env.ref("warkop.group_owner")
        owner = self.env["res.users"].create({
            "name": "Supplier History Owner",
            "login": "supplier_history_owner",
            "groups_id": [(6, 0, [owner_group.id])],
        })
        second_order.with_user(owner).action_approve()

        history = supplierinfo_model.search([
            ("product_id", "=", product.id),
            ("partner_id", "=", vendor.id),
        ], order="date_start, id")
        self.assertEqual(len(history), 2)
        self.assertEqual(history[-1].price, 125)
        self.assertEqual(history[-1].create_uid, owner)
