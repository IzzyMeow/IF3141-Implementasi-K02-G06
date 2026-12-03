import base64
from datetime import date, timedelta

from psycopg2 import IntegrityError

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import Form, TransactionCase
from odoo.tools import mute_logger


CSV_HEADER = (
    "id_transaksi,no_item,tanggal,shift,kode_menu,jumlah_porsi,total,metode_bayar"
)

DAGO_20261207_CSV = "\n".join(
    [
        CSV_HEADER,
        "T-D-0001,1,2026-12-07,pagi,MN001,25,550000,tunai",
        "T-D-0001,2,2026-12-07,pagi,MN005,25,300000,tunai",
        "T-D-0002,1,2026-12-07,pagi,MN001,20,440000,qris",
        "T-D-0002,2,2026-12-07,pagi,MN005,15,180000,qris",
        "T-D-0003,1,2026-12-07,pagi,MN003,9,180000,debit",
        "T-D-0004,1,2026-12-07,sore,MN001,40,880000,tunai",
        "T-D-0004,2,2026-12-07,sore,MN005,10,120000,tunai",
        "T-D-0005,1,2026-12-07,sore,MN002,30,780000,qris",
        "T-D-0005,2,2026-12-07,sore,MN005,10,120000,qris",
        "T-D-0006,1,2026-12-07,sore,MN003,8,160000,debit",
        "T-D-0006,2,2026-12-07,sore,MN006,6,90000,debit",
    ]
)

SILIWANGI_20261207_CSV = "\n".join(
    [
        CSV_HEADER,
        "T-S-0001,1,2026-12-07,pagi,MN001,25,550000,tunai",
        "T-S-0001,2,2026-12-07,pagi,MN006,10,150000,tunai",
        "T-S-0002,1,2026-12-07,pagi,MN002,10,260000,qris",
        "T-S-0002,2,2026-12-07,pagi,MN005,20,240000,qris",
        "T-S-0003,1,2026-12-07,pagi,MN003,5,100000,debit",
        "T-S-0004,1,2026-12-07,sore,MN001,30,660000,tunai",
        "T-S-0004,2,2026-12-07,sore,MN003,7,140000,tunai",
        "T-S-0005,1,2026-12-07,sore,MN005,25,300000,qris",
    ]
)


class TestPurchasingFR02(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.branch_dago = cls.env.ref("warkop.branch_dago")
        cls.branch_siliwangi = cls.env.ref("warkop.branch_siliwangi")
        cls.owner = cls.env.ref("warkop.user_owner")
        cls.purchasing_manager = cls.env.ref("warkop.user_manajer_purchasing")
        cls.finance_manager = cls.env.ref("warkop.user_manajer_keuangan")
        cls.vendor_telur = cls.env.ref("warkop.vendor_vnd03")
        cls.vendor_daging = cls.env.ref("warkop.vendor_vnd01")
        cls.rm_telur = cls.env.ref("warkop.rm002").product_variant_id
        cls.menu_mn001 = cls.env.ref("warkop.mn001")

    def _run_csv_wizard(self, branch, content, filename="pos.csv", user=None):
        user = user or self.finance_manager
        raw_bytes = content.encode("utf-8") if isinstance(content, str) else content
        wizard = (
            self.env["warkop.sales.import.wizard"]
            .with_user(user)
            .create(
                {
                    "branch_id": branch.id,
                    "csv_file": base64.b64encode(raw_bytes),
                    "csv_filename": filename,
                }
            )
        )
        action = wizard.action_import()
        return wizard, action

    def _set_stock_balance(self, branch, product, qty):
        balance_model = self.env["warkop.stock.balance"]
        balance = balance_model.search(
            [("branch_id", "=", branch.id), ("product_id", "=", product.id)],
            limit=1,
        )
        if balance:
            balance.write({"quantity": qty})
            return balance
        return balance_model.create(
            {"branch_id": branch.id, "product_id": product.id, "quantity": qty}
        )

    def test_purchase_parameter_validations_and_audit(self):
        product = self.env["product.product"].create(
            {"name": "Bahan Uji Parameter FR02", "type": "consu"}
        )
        param_model = self.env["warkop.purchase.parameter"].with_user(
            self.purchasing_manager
        )

        with self.assertRaises(ValidationError):
            param_model.create(
                {
                    "branch_id": self.branch_siliwangi.id,
                    "product_id": product.id,
                    "safety_stock": -1,
                }
            )

        with self.assertRaises(ValidationError):
            param_model.create(
                {
                    "branch_id": self.branch_siliwangi.id,
                    "product_id": product.id,
                    "safety_stock": 10,
                    "lead_time_days": -0.5,
                }
            )

        for bad_vals in (
            {"planning_days": 0},
            {"planning_days": -2},
            {"history_days": 0},
            {"history_days": -7},
            {"purchase_uom_qty": 0},
            {"purchase_uom_qty": -1},
        ):
            vals = {
                "branch_id": self.branch_siliwangi.id,
                "product_id": product.id,
                "safety_stock": 10,
            }
            vals.update(bad_vals)
            with self.assertRaises(ValidationError):
                param_model.create(vals)

        param = param_model.with_context(tracking_disable=False).create(
            {
                "branch_id": self.branch_siliwangi.id,
                "product_id": product.id,
                "safety_stock": 15,
            }
        )
        self.assertEqual(param.history_days, 7)
        self.assertEqual(param.purchase_uom_name, "unit")
        self.assertEqual(param.planning_days, 3)
        self.assertEqual(param.lead_time_days, 1)
        self.assertEqual(param.purchase_uom_qty, 1)
        self.assertEqual(param.uom_id, product.uom_id)
        self.assertIn(product.name, param.display_name)

        # Verify chatter audit trail records parameter modifications
        self.env.cr.precommit.run()
        msg_count_before = len(param.sudo().message_ids)
        param.with_context(tracking_disable=False).write({"safety_stock": 25})
        self.env.cr.precommit.run()
        self.assertGreater(len(param.sudo().message_ids), msg_count_before)
        latest_tracking = param.sudo().message_ids[0].tracking_value_ids
        self.assertTrue(
            any(
                tv.field_id.name == "safety_stock"
                and tv.old_value_float == 15
                and tv.new_value_float == 25
                for tv in latest_tracking
            )
        )
        self.assertEqual(param.safety_stock, 25)

        # Duplicate (branch_id, product_id) must violate SQL unique constraint
        with self.assertRaises(IntegrityError):
            with self.cr.savepoint(), mute_logger("odoo.sql_db"):
                param_model.create(
                    {
                        "branch_id": self.branch_siliwangi.id,
                        "product_id": product.id,
                        "safety_stock": 20,
                    }
                )

    def test_csv_import_valid_duplicates_errors_and_invalid_header(self):
        batch_model = self.env["warkop.sales.import"]
        line_model = self.env["warkop.sales.import.line"]

        # 1. Non-UTF-8 encoding rejected
        with self.assertRaises(ValidationError):
            self._run_csv_wizard(
                self.branch_dago,
                b"\xff\xfe\x80invalid-encoding",
                filename="bad-encoding.csv",
            )

        # 2. UTF-8 with BOM (\ufeff) succeeds
        bom_csv = (
            "\ufeff"
            + CSV_HEADER
            + "\nT-BOM-01,1,2026-12-09,pagi,MN001,2,44000,tunai\n"
        )
        bom_wizard, bom_action = self._run_csv_wizard(
            self.branch_dago, bom_csv, filename="bom.csv"
        )
        self.assertEqual(bom_wizard.state, "result")
        self.assertEqual(bom_wizard.success_count, 1)
        self.assertEqual(bom_wizard.duplicate_count, 0)
        self.assertEqual(bom_wizard.error_count, 0)
        self.assertEqual(bom_wizard.batch_id.state, "processed")
        self.assertEqual(bom_action["res_model"], "warkop.sales.import.wizard")
        self.assertEqual(bom_action["res_id"], bom_wizard.id)

        # 3. Invalid headers (empty, unknown column, missing column, wrong order)
        batches_before = batch_model.search_count([])
        lines_before = line_model.search_count([])
        bad_headers = [
            "",
            "\n",
            CSV_HEADER + ",kolom_asing\nT-X,1,2026-12-08,pagi,MN001,1,22000,tunai,x",
            "id_transaksi,no_item,tanggal,shift,kode_menu,jumlah_porsi,total\n"
            "T-X,1,2026-12-08,pagi,MN001,1,22000",
            "no_item,id_transaksi,tanggal,shift,kode_menu,jumlah_porsi,total,metode_bayar\n"
            "1,T-X,2026-12-08,pagi,MN001,1,22000,tunai",
        ]
        for bad_csv in bad_headers:
            with self.assertRaises(ValidationError):
                self._run_csv_wizard(
                    self.branch_dago, bad_csv, filename="bad-header.csv"
                )
        self.assertEqual(batch_model.search_count([]), batches_before)
        self.assertEqual(line_model.search_count([]), lines_before)

        # 4. Mixed CSV: valid rows + various per-row errors + intra-file duplicate
        mixed_csv = "\n".join(
            [
                CSV_HEADER,
                "T-MIX-01,1,2026-12-08,pagi,MN001,2,44000,tunai",
                "T-MIX-02,1,2026-12-08,subuh,MN005,3,36000,qris",
                "T-MIX-03,1,2026-12-08,pagi,MN999,1,10000,tunai",
                "T-MIX-04,1,2026-12-08,pagi,MN001,0,22000,tunai",
                "T-MIX-05,1,2026-12-08,pagi,MN001,25,550.000,tunai",
                "T-MIX-06,1,2026-12-08,pagi,MN001,50,1.200.000,tunai",
                'T-MIX-07,1,2026-12-08,pagi,MN001,25,"550,000",tunai',
                "T-MIX-08,1,2026-12-08,pagi,MN001,1,-100,tunai",
                "T-MIX-09,1,2026-12-08,malam,MN001,1,22000,tunai",
                "T-MIX-10,1,2026-12-08,pagi,MN001,1,22000,transfer",
                "T-MIX-11,1,08-12-2026,pagi,MN001,1,22000,tunai",
                "T-MIX-12,1,2026-12-08,pagi,MN001,1,22000",
                "T-MIX-01,1,2026-12-08,pagi,MN001,2,44000,tunai",
            ]
        )
        mixed_wizard, _action = self._run_csv_wizard(
            self.branch_dago, mixed_csv, filename="mixed.csv"
        )
        self.assertEqual(mixed_wizard.state, "result")
        self.assertEqual(mixed_wizard.total_rows, 13)
        self.assertEqual(mixed_wizard.success_count, 2)
        self.assertEqual(mixed_wizard.duplicate_count, 1)
        self.assertEqual(mixed_wizard.error_count, 10)
        self.assertEqual(mixed_wizard.batch_id.state, "processed")
        self.assertEqual(len(mixed_wizard.batch_id.line_ids), 2)
        self.assertEqual(
            set(mixed_wizard.batch_id.line_ids.mapped("shift")),
            {"morning", "night"},
        )
        for expected_snippet in (
            "Baris 4",
            "MN999",
            "Baris 5",
            "Baris 6",
            "550.000",
            "Baris 7",
            "1.200.000",
            "Baris 8",
            "550,000",
            "Baris 9",
            "-100",
            "Baris 10",
            "malam",
            "Baris 11",
            "transfer",
            "Baris 12",
            "08-12-2026",
            "Baris 13",
            "Baris 14",
            "Duplikat",
        ):
            self.assertIn(expected_snippet, mixed_wizard.result_summary)

        # 5. Section 5.6 Dago CSV (exact 11 rows) + re-import duplicate handling
        dago_wiz1, _ = self._run_csv_wizard(
            self.branch_dago,
            DAGO_20261207_CSV,
            filename="penjualan-dago-20261207.csv",
        )
        self.assertEqual(dago_wiz1.success_count, 11)
        self.assertEqual(dago_wiz1.duplicate_count, 0)
        self.assertEqual(dago_wiz1.error_count, 0)
        self.assertEqual(dago_wiz1.batch_id.state, "processed")
        self.assertEqual(len(dago_wiz1.batch_id.line_ids), 11)

        dago_wiz2, _ = self._run_csv_wizard(
            self.branch_dago,
            DAGO_20261207_CSV,
            filename="penjualan-dago-20261207.csv",
        )
        self.assertEqual(dago_wiz2.state, "result")
        self.assertEqual(dago_wiz2.success_count, 0)
        self.assertEqual(dago_wiz2.duplicate_count, 11)
        self.assertEqual(dago_wiz2.error_count, 0)
        self.assertFalse(dago_wiz2.batch_id)

        # 6. Section 5.6 Siliwangi CSV (exact 8 rows) + FR-03 cash consolidation compatibility
        slw_wiz, _ = self._run_csv_wizard(
            self.branch_siliwangi,
            SILIWANGI_20261207_CSV,
            filename="penjualan-siliwangi-20261207.csv",
        )
        self.assertEqual(slw_wiz.success_count, 8)
        self.assertEqual(slw_wiz.duplicate_count, 0)
        self.assertEqual(slw_wiz.error_count, 0)
        self.assertEqual(slw_wiz.batch_id.state, "processed")

        consolidation = (
            self.env["warkop.cash.consolidation"]
            .with_user(self.finance_manager)
            .create({"consolidation_date": "2026-12-07"})
        )
        self.assertEqual(
            consolidation._pos_amounts(self.branch_dago, "morning"),
            {"cash": 850000.0, "qris": 620000.0, "debit": 180000.0},
        )
        self.assertEqual(
            consolidation._pos_amounts(self.branch_dago, "afternoon"),
            {"cash": 1000000.0, "qris": 900000.0, "debit": 250000.0},
        )
        self.assertEqual(
            consolidation._pos_amounts(self.branch_siliwangi, "morning"),
            {"cash": 700000.0, "qris": 500000.0, "debit": 100000.0},
        )
        self.assertEqual(
            consolidation._pos_amounts(self.branch_siliwangi, "afternoon"),
            {"cash": 800000.0, "qris": 300000.0, "debit": 0.0},
        )

    def test_csv_import_rbac(self):
        sample_csv = (
            CSV_HEADER + "\nT-RBAC-01,1,2026-12-06,pagi,MN001,5,110000,tunai\n"
        )
        wiz, _ = self._run_csv_wizard(
            self.branch_dago,
            sample_csv,
            filename="rbac.csv",
            user=self.finance_manager,
        )
        self.assertEqual(wiz.success_count, 1)
        batch = wiz.batch_id

        # Purchasing manager (JB-03) can search & read sales imports and lines
        found_batches = (
            self.env["warkop.sales.import"]
            .with_user(self.purchasing_manager)
            .search([("id", "=", batch.id)])
        )
        self.assertEqual(found_batches.read(["name", "state"])[0]["state"], "processed")
        found_lines = (
            self.env["warkop.sales.import.line"]
            .with_user(self.purchasing_manager)
            .search([("import_id", "=", batch.id)])
        )
        self.assertEqual(len(found_lines), 1)
        self.assertEqual(
            found_lines.read(["external_ref"])[0]["external_ref"], "T-RBAC-01#1"
        )

        # Purchasing manager (JB-03) cannot create batch, process batch, or use CSV wizard
        with self.assertRaises(AccessError):
            self.env["warkop.sales.import"].with_user(self.purchasing_manager).create(
                {"name": "Illegal Batch", "branch_id": self.branch_dago.id}
            )

        manual_draft = (
            self.env["warkop.sales.import"]
            .with_user(self.finance_manager)
            .create(
                {
                    "name": "Manual Draft Batch",
                    "branch_id": self.branch_dago.id,
                    "line_ids": [
                        (
                            0,
                            0,
                            {
                                "external_ref": "T-MANUAL-01#1",
                                "menu_id": self.menu_mn001.id,
                                "sale_date": "2026-12-06",
                                "shift": "morning",
                                "quantity": 3,
                                "total_amount": 66000,
                                "payment_method": "cash",
                            },
                        )
                    ],
                }
            )
        )
        with self.assertRaises(AccessError):
            manual_draft.with_user(self.purchasing_manager).action_process()

        with self.assertRaises(AccessError):
            self.env["warkop.sales.import"].with_user(
                self.purchasing_manager
            ).action_open_csv_wizard()

        with self.assertRaises(AccessError):
            self._run_csv_wizard(
                self.branch_dago,
                sample_csv,
                filename="illegal.csv",
                user=self.purchasing_manager,
            )

        with self.assertRaises(AccessError):
            wiz.with_user(self.purchasing_manager).action_import()

        # Finance manager (JB-04) can process manual draft batch
        manual_draft.with_user(self.finance_manager).action_process()
        self.assertEqual(manual_draft.state, "processed")
        self.assertEqual(manual_draft.success_count, 1)
        self.assertEqual(manual_draft.total_rows, 1)

        # Cross-batch duplicate in manual draft is rejected with UserError
        dup_draft = (
            self.env["warkop.sales.import"]
            .with_user(self.finance_manager)
            .create(
                {
                    "name": "Manual Duplicate Batch",
                    "branch_id": self.branch_dago.id,
                    "line_ids": [
                        (
                            0,
                            0,
                            {
                                "external_ref": "T-MANUAL-01#1",
                                "menu_id": self.menu_mn001.id,
                                "sale_date": "2026-12-06",
                                "shift": "morning",
                                "quantity": 2,
                                "total_amount": 44000,
                                "payment_method": "cash",
                            },
                        )
                    ],
                }
            )
        )
        with self.assertRaises(UserError):
            dup_draft.with_user(self.finance_manager).action_process()

    def test_u_fr02_full_end_to_end_steps_1_to_10(self):
        uom_kg = self.env.ref("uom.product_uom_kgm")
        daging = self.env["product.product"].create(
            {
                "name": "Daging Sapi Giling",
                "type": "consu",
                "uom_id": uom_kg.id,
                "uom_po_id": uom_kg.id,
                "standard_price": 130000,
            }
        )
        kopi = self.env["product.product"].create(
            {
                "name": "Kopi Bubuk",
                "type": "consu",
                "uom_id": uom_kg.id,
                "uom_po_id": uom_kg.id,
                "standard_price": 120000,
            }
        )

        # Menus for Daging Sapi Giling and Kopi Bubuk; MN001 already has 1 butir Telur/porsi
        menu_daging = self.env["warkop.menu"].create(
            {
                "name": "Menu Daging Simulasi FR02",
                "pos_code": "SIM-DAGING",
                "sale_price": 35000,
                "line_ids": [(0, 0, {"product_id": daging.id, "quantity": 1.0})],
            }
        )
        menu_kopi = self.env["warkop.menu"].create(
            {
                "name": "Menu Kopi Simulasi FR02",
                "pos_code": "SIM-KOPI",
                "sale_price": 18000,
                "line_ids": [(0, 0, {"product_id": kopi.id, "quantity": 0.5})],
            }
        )
        self.assertTrue(menu_daging.exists() and menu_kopi.exists())

        # Supplier prices
        supplierinfo_model = self.env["product.supplierinfo"]
        supplierinfo_model.create(
            {
                "partner_id": self.vendor_telur.id,
                "product_tmpl_id": self.rm_telur.product_tmpl_id.id,
                "product_id": self.rm_telur.id,
                "min_qty": 1,
                "price": 55000,
                "date_start": date(2026, 12, 1),
            }
        )
        supplierinfo_model.create(
            {
                "partner_id": self.vendor_daging.id,
                "product_tmpl_id": daging.product_tmpl_id.id,
                "product_id": daging.id,
                "min_qty": 1,
                "price": 130000,
                "date_start": date(2026, 12, 1),
            }
        )

        # Branch Siliwangi stock balances
        self._set_stock_balance(self.branch_siliwangi, self.rm_telur, 75)
        self._set_stock_balance(self.branch_siliwangi, daging, 4)
        self._set_stock_balance(self.branch_siliwangi, kopi, 4)

        # Existing open PO for Telur Ayam Negeri: 1 tray x 30 = 30 butir (issued)
        initial_po = self.env["warkop.purchase.order"].create(
            {
                "branch_id": self.branch_siliwangi.id,
                "product_id": self.rm_telur.id,
                "vendor_id": self.vendor_telur.id,
                "quantity": 1,
                "purchase_uom_name": "tray",
                "purchase_uom_qty": 30,
                "unit_price": 55000,
                "approval_limit": 1000000,
                "state": "issued",
                "approved_by": self.purchasing_manager.id,
                "approved_at": fields.Datetime.now(),
            }
        )
        self.assertEqual(initial_po.stock_qty, 30)

        # Step 1: Purchasing Manager sets parameters for Cabang Siliwangi
        param_model = self.env["warkop.purchase.parameter"].with_user(
            self.purchasing_manager
        )
        param_model.create(
            {
                "branch_id": self.branch_siliwangi.id,
                "product_id": self.rm_telur.id,
                "safety_stock": 60,
                "planning_days": 3,
                "history_days": 7,
                "purchase_uom_name": "tray",
                "purchase_uom_qty": 30,
            }
        )
        param_model.create(
            {
                "branch_id": self.branch_siliwangi.id,
                "product_id": daging.id,
                "safety_stock": 6,
                "planning_days": 3,
                "history_days": 7,
                "purchase_uom_name": "kg",
                "purchase_uom_qty": 1,
            }
        )
        param_model.create(
            {
                "branch_id": self.branch_siliwangi.id,
                "product_id": kopi.id,
                "safety_stock": 1,
                "planning_days": 3,
                "history_days": 7,
                "purchase_uom_name": "kg",
                "purchase_uom_qty": 1,
            }
        )

        # Step 2: Finance Manager imports 7-day sales CSV (2026-12-01..2026-12-07)
        # Totals over 7 days: Telur 280 butir (40/day), Daging 42 kg (6/day), Kopi 3.5 kg (0.5/day)
        csv_rows = [CSV_HEADER]
        start_day = date(2026, 12, 1)
        for offset in range(7):
            day_str = (start_day + timedelta(days=offset)).isoformat()
            csv_rows.append(
                f"T-SLW-D{offset + 1},1,{day_str},pagi,MN001,40,880000,tunai"
            )
            csv_rows.append(
                f"T-SLW-D{offset + 1},2,{day_str},pagi,SIM-DAGING,6,210000,qris"
            )
            csv_rows.append(
                f"T-SLW-D{offset + 1},3,{day_str},sore,SIM-KOPI,1,18000,debit"
            )
        seven_day_csv = "\n".join(csv_rows)

        imp_wizard, _ = self._run_csv_wizard(
            self.branch_siliwangi,
            seven_day_csv,
            filename="siliwangi-7hari.csv",
            user=self.finance_manager,
        )
        self.assertEqual(imp_wizard.success_count, 21)
        self.assertEqual(imp_wizard.duplicate_count, 0)
        self.assertEqual(imp_wizard.error_count, 0)

        # Step 3: Purchasing Manager runs Hitung Rekomendasi wizard
        calc_wiz = (
            self.env["warkop.recommendation.calculate.wizard"]
            .with_user(self.purchasing_manager)
            .create({"branch_id": self.branch_siliwangi.id})
        )
        calc_action = calc_wiz.action_calculate()
        self.assertEqual(calc_action["res_model"], "warkop.purchase.recommendation")

        recs = (
            self.env["warkop.purchase.recommendation"]
            .with_user(self.purchasing_manager)
            .search([("branch_id", "=", self.branch_siliwangi.id)])
        )
        self.assertEqual(len(recs), 2)
        self.assertNotIn(kopi, recs.mapped("product_id"))

        rec_telur = recs.filtered(lambda r: r.product_id == self.rm_telur)
        rec_daging = recs.filtered(lambda r: r.product_id == daging)
        self.assertEqual(len(rec_telur), 1)
        self.assertEqual(len(rec_daging), 1)

        self.assertEqual(rec_telur.reference_date, date(2026, 12, 7))
        self.assertAlmostEqual(rec_telur.projected_usage, 120.0)
        self.assertAlmostEqual(rec_telur.open_orders, 30.0)
        self.assertAlmostEqual(rec_telur.recommended_qty, 75.0)
        self.assertAlmostEqual(rec_telur.purchase_qty, 3.0)
        self.assertAlmostEqual(rec_telur.recommended_stock_qty, 90.0)
        self.assertEqual(rec_telur.purchase_uom_name, "tray")
        self.assertAlmostEqual(rec_telur.purchase_uom_qty, 30.0)

        self.assertAlmostEqual(rec_daging.projected_usage, 18.0)
        self.assertAlmostEqual(rec_daging.open_orders, 0.0)
        self.assertAlmostEqual(rec_daging.recommended_qty, 20.0)
        self.assertAlmostEqual(rec_daging.purchase_qty, 20.0)
        self.assertAlmostEqual(rec_daging.recommended_stock_qty, 20.0)

        # Step 4: Create Draft PO for Telur Ayam via wizard & verify pre-fill (both open action & default_get)
        open_telur_action = rec_telur.with_user(
            self.purchasing_manager
        ).action_open_create_po_wizard()
        self.assertEqual(
            open_telur_action["context"]["default_vendor_id"], self.vendor_telur.id
        )
        self.assertEqual(open_telur_action["context"]["default_unit_price"], 55000)
        self.assertEqual(open_telur_action["context"]["default_quantity"], 3.0)

        # Also verify default_get auto-fills vendor, unit_price, and quantity from recommendation_id alone
        po_wiz_model = self.env["warkop.recommendation.create.po.wizard"].with_user(
            self.purchasing_manager
        )
        defaults = po_wiz_model.with_context(
            default_recommendation_id=rec_telur.id
        ).default_get(["recommendation_id", "vendor_id", "unit_price", "quantity"])
        self.assertEqual(defaults["vendor_id"], self.vendor_telur.id)
        self.assertEqual(defaults["unit_price"], 55000)
        self.assertEqual(defaults["quantity"], 3.0)

        telur_po_wiz = po_wiz_model.with_context(open_telur_action["context"]).create(
            {}
        )
        self.assertEqual(telur_po_wiz.vendor_id, self.vendor_telur)
        self.assertEqual(telur_po_wiz.unit_price, 55000)
        self.assertEqual(telur_po_wiz.quantity, 3.0)
        self.assertEqual(telur_po_wiz.estimated_amount, 165000)

        telur_po_action = telur_po_wiz.action_create_draft_po()
        po_telur = self.env["warkop.purchase.order"].browse(telur_po_action["res_id"])
        self.assertTrue(po_telur.name.startswith("PO/"))
        self.assertEqual(po_telur.amount, 165000)
        self.assertEqual(po_telur.stock_qty, 90)
        self.assertEqual(po_telur.state, "draft")
        self.assertTrue(po_telur.recommendation_basis)
        self.assertEqual(rec_telur.purchase_order_id, po_telur)

        # Confirm Telur PO (< Rp1.000.000) -> directly issued + supplierinfo recorded
        telur_history_before = supplierinfo_model.search_count(
            [("product_id", "=", self.rm_telur.id), ("partner_id", "=", self.vendor_telur.id)]
        )
        po_telur.with_user(self.purchasing_manager).action_confirm()
        self.assertEqual(po_telur.state, "issued")
        self.assertEqual(po_telur.approved_by, self.purchasing_manager)
        self.assertTrue(po_telur.approved_at)
        telur_history_after = supplierinfo_model.search_count(
            [("product_id", "=", self.rm_telur.id), ("partner_id", "=", self.vendor_telur.id)]
        )
        self.assertEqual(telur_history_after, telur_history_before + 1)

        # Step 5: Create Draft PO for Daging Sapi Giling (20 kg x Rp130.000 = Rp2.600.000)
        open_daging_action = rec_daging.with_user(
            self.purchasing_manager
        ).action_open_create_po_wizard()
        daging_po_wiz = po_wiz_model.with_context(open_daging_action["context"]).create(
            {}
        )
        self.assertEqual(daging_po_wiz.vendor_id, self.vendor_daging)
        self.assertEqual(daging_po_wiz.unit_price, 130000)
        self.assertEqual(daging_po_wiz.quantity, 20.0)
        self.assertEqual(daging_po_wiz.estimated_amount, 2600000)

        daging_po_action = daging_po_wiz.action_create_draft_po()
        po_daging = self.env["warkop.purchase.order"].browse(
            daging_po_action["res_id"]
        )
        self.assertTrue(po_daging.name.startswith("PO/"))
        self.assertEqual(po_daging.amount, 2600000)
        self.assertEqual(po_daging.state, "draft")

        # JB-04 (Finance Manager) cannot confirm PO
        with self.assertRaises(AccessError):
            po_daging.with_user(self.finance_manager).action_confirm()

        # JB-03 confirms -> waiting_approval (>= Rp1.000.000)
        po_daging.with_user(self.purchasing_manager).action_confirm()
        self.assertEqual(po_daging.state, "waiting_approval")

        # Step 6: JB-03 cannot approve PO
        with self.assertRaises(AccessError):
            po_daging.with_user(self.purchasing_manager).action_approve()

        # Step 7: Owner rejection requires non-empty reason
        with self.assertRaises(ValidationError):
            po_daging.with_user(self.owner).action_reject(reason="")
        with self.assertRaises(ValidationError):
            po_daging.with_user(self.owner).action_reject(reason="   ")

        reject_action = po_daging.with_user(self.owner).action_open_reject_wizard()
        reject_wiz = (
            self.env["warkop.purchase.order.reject.wizard"]
            .with_user(self.owner)
            .with_context(reject_action["context"])
            .create({"reason": "Mohon cek ulang harga pemasok"})
        )
        reject_wiz.action_confirm()
        self.assertEqual(po_daging.state, "draft")
        self.assertEqual(po_daging.rejection_reason, "Mohon cek ulang harga pemasok")

        # Step 8: JB-03 resubmits -> waiting_approval; Owner approves -> issued + supplierinfo
        po_daging.with_user(self.purchasing_manager).action_confirm()
        self.assertEqual(po_daging.state, "waiting_approval")

        daging_history_before = supplierinfo_model.search_count(
            [("product_id", "=", daging.id), ("partner_id", "=", self.vendor_daging.id)]
        )
        po_daging.with_user(self.owner).action_approve()
        self.assertEqual(po_daging.state, "issued")
        self.assertEqual(po_daging.approved_by, self.owner)
        self.assertTrue(po_daging.approved_at)
        daging_history_after = supplierinfo_model.search_count(
            [("product_id", "=", daging.id), ("partner_id", "=", self.vendor_daging.id)]
        )
        self.assertEqual(daging_history_after, daging_history_before + 1)

        # Step 9: JB-03 recalculates -> 0 recommendations & display_notification
        recalc_wiz = (
            self.env["warkop.recommendation.calculate.wizard"]
            .with_user(self.purchasing_manager)
            .create({"branch_id": self.branch_siliwangi.id})
        )
        recalc_action = recalc_wiz.action_calculate()
        self.assertEqual(recalc_action["type"], "ir.actions.client")
        self.assertEqual(recalc_action["tag"], "display_notification")
        self.assertEqual(
            self.env["warkop.purchase.recommendation"].search_count(
                [("branch_id", "=", self.branch_siliwangi.id)]
            ),
            0,
        )

        # Step 10: JB-04 re-imports identical 7-day CSV -> 0 saved, 21 duplicates, no projection change
        lines_before_reimport = self.env["warkop.sales.import.line"].search_count(
            [("import_id.branch_id", "=", self.branch_siliwangi.id)]
        )
        reimport_wiz, _ = self._run_csv_wizard(
            self.branch_siliwangi,
            seven_day_csv,
            filename="siliwangi-7hari.csv",
            user=self.finance_manager,
        )
        self.assertEqual(reimport_wiz.success_count, 0)
        self.assertEqual(reimport_wiz.duplicate_count, 21)
        self.assertFalse(reimport_wiz.batch_id)
        lines_after_reimport = self.env["warkop.sales.import.line"].search_count(
            [("import_id.branch_id", "=", self.branch_siliwangi.id)]
        )
        self.assertEqual(lines_after_reimport, lines_before_reimport)

        recalc_after_reimport = (
            self.env["warkop.recommendation.calculate.wizard"]
            .with_user(self.purchasing_manager)
            .create({"branch_id": self.branch_siliwangi.id})
            .action_calculate()
        )
        self.assertEqual(recalc_after_reimport["tag"], "display_notification")
        self.assertEqual(
            self.env["warkop.purchase.recommendation"].search_count(
                [("branch_id", "=", self.branch_siliwangi.id)]
            ),
            0,
        )

    def test_recommendation_ignore_and_po_cancel(self):
        product = self.env["product.product"].create(
            {"name": "Bahan Uji Abaikan & Batal", "type": "consu"}
        )
        self._set_stock_balance(self.branch_dago, product, 2)
        self.env["warkop.purchase.parameter"].with_user(
            self.purchasing_manager
        ).create(
            {
                "branch_id": self.branch_dago.id,
                "product_id": product.id,
                "safety_stock": 10,
                "planning_days": 3,
                "history_days": 7,
                "purchase_uom_name": "pack",
                "purchase_uom_qty": 5,
            }
        )

        recs = (
            self.env["warkop.purchase.recommendation"]
            .with_user(self.purchasing_manager)
            .action_calculate(branch=self.branch_dago, products=product)
        )
        self.assertEqual(len(recs), 1)
        rec = recs[0]
        self.assertAlmostEqual(rec.recommended_qty, 8.0)
        self.assertAlmostEqual(rec.purchase_qty, 2.0)

        # Ignore without reason -> ValidationError
        with self.assertRaises(ValidationError):
            rec.with_user(self.purchasing_manager).action_ignore("")
        with self.assertRaises(ValidationError):
            rec.with_user(self.purchasing_manager).action_ignore("   ")

        # Ignore via wizard with reason
        ignore_action = rec.with_user(
            self.purchasing_manager
        ).action_open_ignore_wizard()
        ignore_wiz = (
            self.env["warkop.recommendation.ignore.wizard"]
            .with_user(self.purchasing_manager)
            .with_context(ignore_action["context"])
            .create({"reason": "Akan dipenuhi dari transfer stok cabang lain"})
        )
        ignore_wiz.action_confirm()
        self.assertTrue(rec.ignored)
        self.assertEqual(
            rec.ignore_reason, "Akan dipenuhi dari transfer stok cabang lain"
        )

        # Creating Draft PO from ignored recommendation -> UserError
        with self.assertRaises(UserError):
            rec.with_user(self.purchasing_manager).action_open_create_po_wizard()

        create_po_wiz = (
            self.env["warkop.recommendation.create.po.wizard"]
            .with_user(self.purchasing_manager)
            .create(
                {
                    "recommendation_id": rec.id,
                    "vendor_id": self.vendor_telur.id,
                    "quantity": 2,
                    "unit_price": 25000,
                }
            )
        )
        with self.assertRaises(UserError):
            create_po_wiz.action_create_draft_po()

        # Draft PO cancel: non-JB-03 denied, JB-03 succeeds
        po_model = self.env["warkop.purchase.order"]
        draft_po = po_model.with_user(self.purchasing_manager).create(
            {
                "branch_id": self.branch_dago.id,
                "product_id": product.id,
                "vendor_id": self.vendor_telur.id,
                "quantity": 2,
                "unit_price": 25000,
                "approval_limit": 1000000,
            }
        )
        with self.assertRaises(AccessError):
            draft_po.with_user(self.owner).action_cancel()
        with self.assertRaises(AccessError):
            draft_po.with_user(self.finance_manager).action_cancel()

        draft_po.with_user(self.purchasing_manager).action_cancel()
        self.assertEqual(draft_po.state, "cancelled")

        # Non-draft POs (issued and waiting_approval) cannot be cancelled
        issued_po = po_model.with_user(self.purchasing_manager).create(
            {
                "branch_id": self.branch_dago.id,
                "product_id": product.id,
                "vendor_id": self.vendor_telur.id,
                "quantity": 2,
                "unit_price": 25000,
                "approval_limit": 1000000,
            }
        )
        issued_po.with_user(self.purchasing_manager).action_confirm()
        self.assertEqual(issued_po.state, "issued")
        with self.assertRaises(UserError):
            issued_po.with_user(self.purchasing_manager).action_cancel()

        waiting_po = po_model.with_user(self.purchasing_manager).create(
            {
                "branch_id": self.branch_dago.id,
                "product_id": product.id,
                "vendor_id": self.vendor_telur.id,
                "quantity": 10,
                "unit_price": 200000,
                "approval_limit": 1000000,
            }
        )
        waiting_po.with_user(self.purchasing_manager).action_confirm()
        self.assertEqual(waiting_po.state, "waiting_approval")
        with self.assertRaises(UserError):
            waiting_po.with_user(self.purchasing_manager).action_cancel()

    def test_supplierinfo_latest_price_ignores_null_date_first(self):
        product = self.env["product.product"].create(
            {"name": "Bahan Uji Urutan Harga Pemasok", "type": "consu"}
        )
        supplierinfo = self.env["product.supplierinfo"]
        po_model = self.env["warkop.purchase.order"]

        # Create dated records first, then a record with date_start=False (highest id)
        supplierinfo.create(
            {
                "partner_id": self.vendor_telur.id,
                "product_tmpl_id": product.product_tmpl_id.id,
                "product_id": product.id,
                "price": 45000,
                "date_start": date(2026, 10, 1),
            }
        )
        latest_dated = supplierinfo.create(
            {
                "partner_id": self.vendor_telur.id,
                "product_tmpl_id": product.product_tmpl_id.id,
                "product_id": product.id,
                "price": 55000,
                "date_start": date(2026, 12, 1),
            }
        )
        supplierinfo.create(
            {
                "partner_id": self.vendor_telur.id,
                "product_tmpl_id": product.product_tmpl_id.id,
                "product_id": product.id,
                "price": 50000,
                "date_start": date(2026, 11, 15),
            }
        )
        supplierinfo.create(
            {
                "partner_id": self.vendor_telur.id,
                "product_tmpl_id": product.product_tmpl_id.id,
                "product_id": product.id,
                "price": 99999,
                "date_start": False,
            }
        )

        picked = po_model._get_latest_supplierinfo(product)
        self.assertEqual(picked, latest_dated)
        self.assertEqual(picked.price, 55000)

        # Same latest date_start: higher id wins
        newer_same_day = supplierinfo.create(
            {
                "partner_id": self.vendor_telur.id,
                "product_tmpl_id": product.product_tmpl_id.id,
                "product_id": product.id,
                "price": 58000,
                "date_start": date(2026, 12, 1),
            }
        )
        picked_same_day = po_model._get_latest_supplierinfo(product)
        self.assertEqual(picked_same_day, newer_same_day)
        self.assertEqual(picked_same_day.price, 58000)

        # Vendor filtering works independently
        other_vendor_info = supplierinfo.create(
            {
                "partner_id": self.vendor_daging.id,
                "product_tmpl_id": product.product_tmpl_id.id,
                "product_id": False,
                "price": 62000,
                "date_start": date(2026, 11, 20),
            }
        )
        picked_other_vendor = po_model._get_latest_supplierinfo(
            product, vendor=self.vendor_daging
        )
        self.assertEqual(picked_other_vendor, other_vendor_info)
        self.assertEqual(picked_other_vendor.price, 62000)

        # Product with only undated supplierinfo falls back to highest id
        undated_product = self.env["product.product"].create(
            {"name": "Bahan Uji Harga Tanpa Tanggal", "type": "consu"}
        )
        supplierinfo.create(
            {
                "partner_id": self.vendor_telur.id,
                "product_tmpl_id": undated_product.product_tmpl_id.id,
                "product_id": undated_product.id,
                "price": 30000,
                "date_start": False,
            }
        )
        second_undated = supplierinfo.create(
            {
                "partner_id": self.vendor_telur.id,
                "product_tmpl_id": undated_product.product_tmpl_id.id,
                "product_id": undated_product.id,
                "price": 32000,
                "date_start": False,
            }
        )
        self.assertEqual(
            po_model._get_latest_supplierinfo(undated_product), second_undated
        )

    def test_views_and_onchanges_via_form(self):
        """Exercise XML form views, readonly modifiers, and @api.onchange hooks."""
        product = self.env["product.product"].create(
            {"name": "Bahan Uji Form FR02", "type": "consu"}
        )
        self._set_stock_balance(self.branch_siliwangi, product, 5)
        self.env["product.supplierinfo"].create(
            {
                "partner_id": self.vendor_telur.id,
                "product_tmpl_id": product.product_tmpl_id.id,
                "product_id": product.id,
                "price": 40000,
                "date_start": date(2026, 12, 1),
            }
        )
        self.env["product.supplierinfo"].create(
            {
                "partner_id": self.vendor_daging.id,
                "product_tmpl_id": product.product_tmpl_id.id,
                "product_id": product.id,
                "price": 47500,
                "date_start": date(2026, 12, 2),
            }
        )

        # Form: Parameter Pengadaan (JB-03)
        with Form(
            self.env["warkop.purchase.parameter"].with_user(self.purchasing_manager)
        ) as param_form:
            param_form.branch_id = self.branch_siliwangi
            param_form.product_id = product
            param_form.safety_stock = 25
            param_form.purchase_uom_name = "dus"
            param_form.purchase_uom_qty = 10
        param = param_form.save()
        self.assertEqual(param.history_days, 7)

        # Form: Manual PO (JB-03) triggers _onchange_branch_product & _onchange_product_vendor
        with Form(
            self.env["warkop.purchase.order"].with_user(self.purchasing_manager)
        ) as po_form:
            po_form.branch_id = self.branch_siliwangi
            po_form.product_id = product
            self.assertEqual(po_form.purchase_uom_name, "dus")
            self.assertEqual(po_form.purchase_uom_qty, 10)
            self.assertEqual(po_form.vendor_id, self.vendor_daging)
            self.assertEqual(po_form.unit_price, 47500)
            po_form.vendor_id = self.vendor_telur
            self.assertEqual(po_form.unit_price, 40000)
            po_form.quantity = 30
        manual_po = po_form.save()
        self.assertEqual(manual_po.amount, 1200000)
        self.assertEqual(manual_po.stock_qty, 300)
        manual_po.with_user(self.purchasing_manager).action_confirm()
        self.assertEqual(manual_po.state, "waiting_approval")

        # Form: Owner opens waiting_approval PO & Reject Wizard form saves cleanly
        with Form(manual_po.with_user(self.owner)) as owner_po_form:
            self.assertEqual(owner_po_form.state, "waiting_approval")
        reject_ctx = manual_po.with_user(self.owner).action_open_reject_wizard()[
            "context"
        ]
        with Form(
            self.env["warkop.purchase.order.reject.wizard"]
            .with_user(self.owner)
            .with_context(reject_ctx)
        ) as reject_form:
            reject_form.reason = "Revisi jumlah dus"
        reject_wiz = reject_form.save()
        reject_wiz.action_confirm()
        self.assertEqual(manual_po.state, "draft")
        self.assertEqual(manual_po.rejection_reason, "Revisi jumlah dus")

        # Form: Calculate Recommendation Wizard (JB-03)
        with Form(
            self.env["warkop.recommendation.calculate.wizard"].with_user(
                self.purchasing_manager
            )
        ) as calc_form:
            calc_form.branch_id = self.branch_siliwangi
        calc_wiz = calc_form.save()
        calc_wiz.action_calculate()

        # Form: Recommendation -> Create PO Wizard onchange vendor_id
        recs = (
            self.env["warkop.purchase.recommendation"]
            .with_user(self.purchasing_manager)
            .search(
                [
                    ("branch_id", "=", self.branch_siliwangi.id),
                    ("product_id", "=", product.id),
                ]
            )
        )
        self.assertEqual(len(recs), 1)
        rec = recs[0]
        with Form(rec.with_user(self.purchasing_manager)) as rec_form:
            self.assertEqual(rec_form.purchase_qty, 2)

        create_ctx = rec.with_user(
            self.purchasing_manager
        ).action_open_create_po_wizard()["context"]
        with Form(
            self.env["warkop.recommendation.create.po.wizard"]
            .with_user(self.purchasing_manager)
            .with_context(create_ctx)
        ) as po_wiz_form:
            self.assertEqual(po_wiz_form.vendor_id, self.vendor_daging)
            self.assertEqual(po_wiz_form.unit_price, 47500)
            po_wiz_form.vendor_id = self.vendor_telur
            self.assertEqual(po_wiz_form.unit_price, 40000)
        po_wiz = po_wiz_form.save()
        po_wiz.action_create_draft_po()
        self.assertTrue(rec.purchase_order_id)
        self.assertEqual(rec.purchase_order_id.unit_price, 40000)

        # Form: Ignore Recommendation Wizard (JB-03) on a fresh recommendation
        fresh_recs = (
            self.env["warkop.purchase.recommendation"]
            .with_user(self.purchasing_manager)
            .action_calculate(branch=self.branch_siliwangi, products=product)
        )
        ignore_ctx = fresh_recs[0].with_user(
            self.purchasing_manager
        ).action_open_ignore_wizard()["context"]
        with Form(
            self.env["warkop.recommendation.ignore.wizard"]
            .with_user(self.purchasing_manager)
            .with_context(ignore_ctx)
        ) as ignore_form:
            ignore_form.reason = "Ditunda sementara"
        ignore_wiz = ignore_form.save()
        ignore_wiz.action_confirm()
        self.assertTrue(fresh_recs[0].ignored)

        # Form: Sales Import Wizard (JB-04) & Sales Import Form (JB-04 + JB-03 read)
        csv_bytes = (
            CSV_HEADER + "\nT-FORM-01,1,2026-12-10,pagi,MN001,2,44000,tunai\n"
        ).encode("utf-8")
        with Form(
            self.env["warkop.sales.import.wizard"].with_user(self.finance_manager)
        ) as imp_form:
            imp_form.branch_id = self.branch_dago
            imp_form.csv_file = base64.b64encode(csv_bytes)
        imp_wiz = imp_form.save()
        imp_wiz.action_import()
        self.assertEqual(imp_wiz.state, "result")
        self.assertEqual(imp_wiz.success_count, 1)
        with Form(imp_wiz.with_user(self.finance_manager)) as result_form:
            self.assertEqual(result_form.success_count, 1)
        with Form(imp_wiz.batch_id.with_user(self.finance_manager)) as batch_form:
            self.assertEqual(batch_form.state, "processed")
        with Form(imp_wiz.batch_id.with_user(self.purchasing_manager)) as pm_batch_form:
            self.assertEqual(pm_batch_form.state, "processed")

    def test_fr02_nolabel_text_fields_full_width_in_groups(self):
        """Regression test: nolabel Text fields inside 2-column groups must span full width."""
        import xml.etree.ElementTree as ET

        checks = [
            ("warkop.view_warkop_purchase_order_form", "recommendation_basis"),
            ("warkop.view_warkop_sales_import_wizard_form", "result_summary"),
        ]
        for xmlid, field_name in checks:
            view = self.env.ref(xmlid)
            root = ET.fromstring(view.arch_db)
            nodes = root.findall(f".//group/field[@name='{field_name}']")
            self.assertTrue(
                nodes,
                f"Expected field '{field_name}' inside a <group> in {xmlid}",
            )
            for node in nodes:
                self.assertEqual(
                    node.attrib.get("nolabel"),
                    "1",
                    f"Expected nolabel='1' on {field_name} in {xmlid}",
                )
                self.assertEqual(
                    node.attrib.get("colspan"),
                    "2",
                    f"Field '{field_name}' in {xmlid} must set colspan='2' to avoid narrow label-column wrapping",
                )


