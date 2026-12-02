from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_is_zero

SHIFT_SELECTION = [
    ("morning", "Pagi"),
    ("afternoon", "Sore"),
    ("night", "Subuh"),
]


class WarkopCashClosing(models.Model):
    _name = "warkop.cash.closing"
    _description = "Shift Cash Closing"
    _inherit = ["mail.thread", "warkop.workflow.mixin"]
    _order = "closing_date desc, branch_id, shift"

    name = fields.Char(default=lambda self: _("Baru"), readonly=True, copy=False)
    branch_id = fields.Many2one("warkop.branch", required=True, tracking=True)
    closing_date = fields.Date(default=fields.Date.context_today, required=True, tracking=True)
    shift = fields.Selection(SHIFT_SELECTION, required=True, tracking=True)
    opening_balance = fields.Monetary(required=True, tracking=True)
    cash_counted = fields.Monetary(required=True, tracking=True)
    qris_amount = fields.Monetary(required=True, tracking=True)
    debit_amount = fields.Monetary(required=True, tracking=True)
    deposit_amount = fields.Monetary(required=True, tracking=True)
    cash_received = fields.Monetary(compute="_compute_total", store=True)
    expected_total = fields.Monetary(compute="_compute_total", store=True)
    currency_id = fields.Many2one("res.currency", default=lambda self: self.env.company.currency_id)
    state = fields.Selection([
        ("draft", "Draf"),
        ("submitted", "Menunggu Verifikasi"),
        ("returned", "Dikembalikan"),
        ("verified", "Terverifikasi"),
    ], default="draft", required=True, tracking=True)
    rejection_reason = fields.Text(tracking=True)
    verifier_id = fields.Many2one("res.users", readonly=True)
    verified_at = fields.Datetime(readonly=True)
    submitted_at = fields.Datetime(readonly=True)
    reported_by = fields.Many2one("res.users", default=lambda self: self.env.user,
                                  readonly=True, copy=False)

    _sql_constraints = [
        ("closing_shift_unique", "unique(branch_id, closing_date, shift)",
         "Cabang ini sudah memiliki laporan tutup kas untuk tanggal dan shift tersebut."),
    ]

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", _("Baru")) == _("Baru"):
                vals["name"] = (self.env["ir.sequence"].next_by_code("warkop.cash.closing")
                                or _("Baru"))
        return super().create(vals_list)

    @api.depends("opening_balance", "cash_counted", "qris_amount", "debit_amount")
    def _compute_total(self):
        # Saldo awal adalah modal kembalian, bukan penjualan. Setoran hanya
        # perpindahan uang tunai yang sudah termasuk dalam tunai dihitung.
        for closing in self:
            closing.cash_received = closing.cash_counted - closing.opening_balance
            closing.expected_total = (closing.cash_received + closing.qris_amount +
                                      closing.debit_amount)

    @api.constrains("opening_balance", "cash_counted", "qris_amount", "debit_amount",
                    "deposit_amount")
    def _check_non_negative(self):
        for closing in self:
            if any(value < 0 for value in (closing.opening_balance, closing.cash_counted,
                                           closing.qris_amount, closing.debit_amount,
                                           closing.deposit_amount)):
                raise ValidationError(_("Nominal kas tidak boleh negatif."))

    def action_submit(self):
        for closing in self:
            if closing.state not in ("draft", "returned"):
                raise UserError(_("Hanya laporan berstatus Draf atau Dikembalikan yang dapat diajukan."))
            closing._transition(closing.state, "submitted",
                                {"submitted_at": fields.Datetime.now()})

    def action_verify(self):
        self._require_group("warkop.group_team_leader")
        for closing in self:
            if closing.reported_by == self.env.user:
                raise UserError(_("Pencatat laporan tidak dapat memverifikasi laporannya sendiri."))
            closing._transition("submitted", "verified", {
                "verifier_id": self.env.uid,
                "verified_at": fields.Datetime.now(),
            })

    def action_return(self):
        self._require_group("warkop.group_team_leader")
        for closing in self:
            if not (closing.rejection_reason or "").strip():
                raise UserError(_("Isi alasan pengembalian sebelum menekan Kembalikan."))
            if closing.reported_by == self.env.user:
                raise UserError(_("Pencatat laporan tidak dapat memeriksa laporannya sendiri."))
            closing._transition("submitted", "returned", {"verifier_id": self.env.uid})


class WarkopCashConsolidation(models.Model):
    _name = "warkop.cash.consolidation"
    _description = "Daily Cash Consolidation"
    _inherit = ["mail.thread"]
    _order = "consolidation_date desc"

    name = fields.Char(compute="_compute_name", store=True)
    consolidation_date = fields.Date(required=True, tracking=True)
    line_ids = fields.One2many("warkop.cash.consolidation.line", "consolidation_id",
                               readonly=True)
    closing_ids = fields.Many2many("warkop.cash.closing", readonly=True)
    total_cash = fields.Monetary(compute="_compute_totals", store=True)
    total_qris = fields.Monetary(compute="_compute_totals", store=True)
    total_debit = fields.Monetary(compute="_compute_totals", store=True)
    total_deposit = fields.Monetary(compute="_compute_totals", store=True)
    total_received = fields.Monetary(compute="_compute_totals", store=True)
    pos_total = fields.Monetary(compute="_compute_totals", store=True)
    variance = fields.Monetary(compute="_compute_totals", store=True)
    currency_id = fields.Many2one("res.currency", default=lambda self: self.env.company.currency_id)
    state = fields.Selection([
        ("draft", "Draf"),
        ("needs_review", "Belum Cocok"),
        ("reconciled", "Direkonsiliasi"),
    ], default="draft", required=True, tracking=True)
    warning_note = fields.Text(readonly=True)
    reconciliation_note = fields.Text(tracking=True)
    move_id = fields.Many2one("account.move", readonly=True, copy=False)
    move_name = fields.Char(related="move_id.name", string="Nomor Jurnal")

    _sql_constraints = [
        ("consolidation_date_unique", "unique(consolidation_date)",
         "Tanggal operasional ini sudah memiliki konsolidasi kas."),
    ]

    def _accounting_setup(self):
        """Jurnal dan akun diambil otomatis agar tidak ada kode akun yang ditulis langsung."""
        company = self.env.company
        journal_model = self.env["account.journal"].sudo()

        def journal(journal_type):
            return journal_model.search([("type", "=", journal_type),
                                         ("company_id", "=", company.id)], limit=1)

        setup = {
            "general": journal("general"),
            "cash": journal("cash"),
            "bank": journal("bank"),
            "income": self.env["account.account"].sudo().search([
                ("account_type", "=", "income"), ("company_id", "=", company.id),
            ], limit=1),
        }
        labels = {"general": _("Jurnal Umum"), "cash": _("Jurnal Kas"),
                  "bank": _("Jurnal Bank"), "income": _("Akun Pendapatan")}
        missing = [labels[key] for key, record in setup.items() if not record]
        if setup["cash"] and not setup["cash"].default_account_id:
            missing.append(_("akun bawaan Jurnal Kas"))
        if setup["bank"] and not setup["bank"].default_account_id:
            missing.append(_("akun bawaan Jurnal Bank"))
        if missing:
            raise UserError(_("Konfigurasi Accounting belum lengkap: %s.") % ", ".join(missing))
        return setup

    @api.depends("consolidation_date")
    def _compute_name(self):
        for consolidation in self:
            consolidation.name = (_("Konsolidasi %s") % consolidation.consolidation_date
                                  if consolidation.consolidation_date else _("Baru"))

    @api.depends("line_ids.status", "line_ids.cash_received", "line_ids.qris_amount",
                 "line_ids.debit_amount", "line_ids.deposit_amount", "line_ids.pos_total")
    def _compute_totals(self):
        for consolidation in self:
            lines = consolidation.line_ids.filtered(lambda line: line.status == "included")
            consolidation.total_cash = sum(lines.mapped("cash_received"))
            consolidation.total_qris = sum(lines.mapped("qris_amount"))
            consolidation.total_debit = sum(lines.mapped("debit_amount"))
            consolidation.total_deposit = sum(lines.mapped("deposit_amount"))
            consolidation.total_received = (consolidation.total_cash + consolidation.total_qris +
                                            consolidation.total_debit)
            consolidation.pos_total = sum(lines.mapped("pos_total"))
            consolidation.variance = consolidation.total_received - consolidation.pos_total

    def _check_finance(self):
        if not self.env.user.has_group("warkop.group_finance_manager"):
            raise UserError(_("Hanya Manajer Admin dan Keuangan yang dapat mengonsolidasikan kas."))

    def _pos_amounts(self, branch, shift):
        """Total penjualan POS per metode bayar untuk cabang, tanggal, dan shift."""
        line_model = self.env["warkop.sales.import.line"]
        domain = [
            ("import_id.state", "=", "processed"),
            ("import_id.branch_id", "=", branch.id),
            ("sale_date", "=", self.consolidation_date),
        ]
        if "shift" not in line_model._fields:
            return None
        sales = line_model.search(domain + [("shift", "=", shift)])
        amounts = {"cash": 0.0, "qris": 0.0, "debit": 0.0}
        for sale in sales:
            amounts[sale.payment_method] += sale.total_amount
        return amounts

    def _build_lines(self):
        self.ensure_one()
        closings = self.env["warkop.cash.closing"].search([
            ("closing_date", "=", self.consolidation_date),
        ])
        keys = {(closing.branch_id, closing.shift) for closing in closings}
        if "shift" in self.env["warkop.sales.import.line"]._fields:
            sales = self.env["warkop.sales.import.line"].search([
                ("import_id.state", "=", "processed"),
                ("sale_date", "=", self.consolidation_date),
            ])
            keys |= {(sale.import_id.branch_id, sale.shift) for sale in sales if sale.shift}
        values = []
        warnings = []
        shift_label = dict(SHIFT_SELECTION)
        shift_order = [key for key, _label in SHIFT_SELECTION]
        for branch, shift in sorted(keys, key=lambda key: (key[0].name, shift_order.index(key[1]))):
            closing = closings.filtered(
                lambda record: record.branch_id == branch and record.shift == shift)
            amounts = self._pos_amounts(branch, shift)
            label = "%s, %s" % (branch.name, shift_label.get(shift, shift))
            if not closing:
                status = "missing"
                warnings.append(_("%s: belum ada laporan tutup kas.") % label)
            elif closing.state != "verified":
                status = "unverified"
                warnings.append(_("%s: laporan belum terverifikasi dan tidak dihitung.") % label)
            else:
                status = "included"
            values.append({
                "branch_id": branch.id,
                "shift": shift,
                "closing_id": closing.id if closing else False,
                "status": status,
                "cash_received": closing.cash_received if closing else 0.0,
                "qris_amount": closing.qris_amount if closing else 0.0,
                "debit_amount": closing.debit_amount if closing else 0.0,
                "deposit_amount": closing.deposit_amount if closing else 0.0,
                "pos_cash": amounts["cash"] if amounts else 0.0,
                "pos_qris": amounts["qris"] if amounts else 0.0,
                "pos_debit": amounts["debit"] if amounts else 0.0,
            })
        if "shift" not in self.env["warkop.sales.import.line"]._fields:
            warnings.append(_("Data impor penjualan belum memiliki shift, sehingga "
                              "pembanding POS belum dapat dihitung."))
        return values, warnings

    def _create_move(self):
        self.ensure_one()
        setup = self._accounting_setup()
        cash_account = setup["cash"].default_account_id
        bank_account = setup["bank"].default_account_id

        def line(account, amount, label):
            return (0, 0, {
                "account_id": account.id,
                "name": label,
                "debit": amount if amount > 0 else 0.0,
                "credit": -amount if amount < 0 else 0.0,
            })

        rounding = self.currency_id.rounding
        move_lines = []
        if not float_is_zero(self.total_cash, precision_rounding=rounding):
            move_lines.append(line(cash_account, self.total_cash, _("Penerimaan tunai")))
        bank_amount = self.total_qris + self.total_debit
        if not float_is_zero(bank_amount, precision_rounding=rounding):
            move_lines.append(line(bank_account, bank_amount, _("Penerimaan QRIS dan debit")))
        if not float_is_zero(self.total_received, precision_rounding=rounding):
            move_lines.append(line(setup["income"], -self.total_received,
                                   _("Penerimaan penjualan")))
        if not move_lines:
            return self.env["account.move"]
        # Hak akuntansi tidak diberikan kepada Manajer Admin dan Keuangan secara
        # langsung; pemeriksaan grup dilakukan sebelum jurnal dibuat.
        move = self.env["account.move"].sudo().create({
            "move_type": "entry",
            "journal_id": setup["general"].id,
            "date": self.consolidation_date,
            "ref": self.name,
            "line_ids": move_lines,
        })
        move.action_post()
        return move

    def action_post(self):
        self._check_finance()
        for consolidation in self:
            if consolidation.move_id or consolidation.state != "draft":
                raise UserError(_("Konsolidasi tanggal ini sudah diproses dan dijurnal."))
            values, warnings = consolidation._build_lines()
            if not any(value["status"] == "included" for value in values):
                raise UserError(_("Belum ada laporan tutup kas terverifikasi pada tanggal ini."))
            consolidation.write({
                "line_ids": [(5, 0, 0)] + [(0, 0, value) for value in values],
                "warning_note": "\n".join(warnings) or False,
            })
            consolidation.closing_ids = [(6, 0, consolidation.line_ids.filtered(
                lambda line: line.status == "included").mapped("closing_id").ids)]
            move = consolidation._create_move()
            has_variance = not float_is_zero(
                consolidation.variance, precision_rounding=consolidation.currency_id.rounding)
            pos_unknown = "shift" not in self.env["warkop.sales.import.line"]._fields
            consolidation.write({
                "move_id": move.id,
                "state": "needs_review" if has_variance or pos_unknown else "reconciled",
            })

    def action_reconcile(self):
        self._check_finance()
        for consolidation in self:
            if consolidation.state != "needs_review":
                raise UserError(_("Hanya konsolidasi berstatus Belum Cocok yang dapat direkonsiliasi."))
            if not (consolidation.reconciliation_note or "").strip():
                raise UserError(_("Isi penjelasan selisih sebelum merekonsiliasi."))
            consolidation.state = "reconciled"


class WarkopCashConsolidationLine(models.Model):
    _name = "warkop.cash.consolidation.line"
    _description = "Daily Cash Consolidation Line"
    _order = "id"

    consolidation_id = fields.Many2one("warkop.cash.consolidation", required=True,
                                       ondelete="cascade")
    currency_id = fields.Many2one(related="consolidation_id.currency_id")
    branch_id = fields.Many2one("warkop.branch", required=True)
    shift = fields.Selection(SHIFT_SELECTION, required=True)
    closing_id = fields.Many2one("warkop.cash.closing")
    status = fields.Selection([
        ("included", "Dihitung"),
        ("unverified", "Belum Terverifikasi"),
        ("missing", "Tanpa Laporan"),
    ], required=True)
    cash_received = fields.Monetary()
    qris_amount = fields.Monetary()
    debit_amount = fields.Monetary()
    deposit_amount = fields.Monetary()
    received_total = fields.Monetary(compute="_compute_variance", store=True)
    pos_cash = fields.Monetary()
    pos_qris = fields.Monetary()
    pos_debit = fields.Monetary()
    pos_total = fields.Monetary(compute="_compute_variance", store=True)
    variance = fields.Monetary(compute="_compute_variance", store=True)

    @api.depends("cash_received", "qris_amount", "debit_amount",
                 "pos_cash", "pos_qris", "pos_debit", "status")
    def _compute_variance(self):
        for line in self:
            line.received_total = line.cash_received + line.qris_amount + line.debit_amount
            line.pos_total = line.pos_cash + line.pos_qris + line.pos_debit
            line.variance = (line.received_total - line.pos_total
                             if line.status == "included" else 0.0)
