from psycopg2 import IntegrityError

from odoo.tests.common import TransactionCase


class TestMenuPosCode(TransactionCase):
    def test_pos_code_must_be_unique(self):
        menu_model = self.env["warkop.menu"]
        menu_model.create({
            "name": "Menu with Olsera code",
            "pos_code": "TEST001",
            "sale_price": 1000,
        })

        with self.assertRaises(IntegrityError):
            with self.cr.savepoint():
                menu_model.create({
                    "name": "Duplicate Olsera code",
                    "pos_code": "TEST001",
                    "sale_price": 1000,
                })
