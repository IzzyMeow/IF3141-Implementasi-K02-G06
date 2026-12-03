import base64
import csv
from datetime import datetime
import io
from math import isfinite
import re

from odoo import _, fields, models
from odoo.exceptions import AccessError, ValidationError

EXPECTED_HEADERS = [
    "id_transaksi",
    "no_item",
    "tanggal",
    "shift",
    "kode_menu",
    "jumlah_porsi",
    "total",
    "metode_bayar",
]
SHIFT_MAP = {
    "pagi": "morning",
    "sore": "afternoon",
    "subuh": "night",
}
PAYMENT_MAP = {
    "tunai": "cash",
    "qris": "qris",
    "debit": "debit",
}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
THOUSANDS_DOT_RE = re.compile(r"^\d{1,3}(\.\d{3})+$")
PLAIN_NUMBER_RE = re.compile(r"^\d+(\.\d+)?$")


class WarkopSalesImportWizard(models.TransientModel):
    _name = "warkop.sales.import.wizard"
    _description = "Wizard Impor Penjualan POS Olsera (CSV)"

    branch_id = fields.Many2one(
        "warkop.branch",
        string="Cabang",
        required=True,
    )
    csv_file = fields.Binary(
        string="Berkas CSV POS Olsera",
        required=True,
    )
    csv_filename = fields.Char(string="Nama Berkas")
    state = fields.Selection(
        [("upload", "Unggah"), ("result", "Hasil Impor")],
        string="Tahap",
        default="upload",
        required=True,
    )
    batch_id = fields.Many2one(
        "warkop.sales.import",
        string="Batch Tersimpan",
        readonly=True,
    )
    total_rows = fields.Integer(string="Total Baris", readonly=True)
    success_count = fields.Integer(string="Berhasil", readonly=True)
    duplicate_count = fields.Integer(string="Duplikat", readonly=True)
    error_count = fields.Integer(string="Perlu Diperiksa", readonly=True)
    result_summary = fields.Text(
        string="Rincian Hasil per Baris",
        readonly=True,
    )

    def _validate_headers(self, rows):
        if not rows or not any(cell.strip() for cell in rows[0]):
            raise ValidationError(
                _(
                    "Berkas CSV kosong atau tidak memiliki baris header. "
                    "Header yang diharapkan: %s."
                )
                % ", ".join(EXPECTED_HEADERS)
            )

        headers = [col.strip() for col in rows[0]]
        if headers == EXPECTED_HEADERS:
            return

        unknown = [col for col in headers if col not in EXPECTED_HEADERS]
        missing = [col for col in EXPECTED_HEADERS if col not in headers]
        details = []
        if unknown:
            details.append(_("Kolom tidak dikenali: %s") % ", ".join(unknown))
        if missing:
            details.append(_("Kolom yang hilang: %s") % ", ".join(missing))
        if not unknown and not missing:
            seen_headers = set()
            duplicate_headers = []
            for col in headers:
                if col in seen_headers and col not in duplicate_headers:
                    duplicate_headers.append(col)
                seen_headers.add(col)
            if duplicate_headers:
                details.append(
                    _("Kolom duplikat pada header: %s") % ", ".join(duplicate_headers)
                )
            else:
                details.append(
                    _("Urutan kolom tidak sesuai templat. Urutan yang diharapkan: %s")
                    % ", ".join(EXPECTED_HEADERS)
                )

        raise ValidationError(
            _(
                "Struktur header CSV tidak sesuai templat. %(details)s. "
                "Header yang diharapkan: %(expected)s."
            )
            % {
                "details": ". ".join(details),
                "expected": ", ".join(EXPECTED_HEADERS),
            }
        )

    def _decode_csv_text(self):
        if not self.csv_file:
            raise ValidationError(_("Berkas CSV wajib diunggah."))
        try:
            raw_bytes = base64.b64decode(self.csv_file)
        except (ValueError, TypeError) as exc:
            raise ValidationError(_("Berkas CSV tidak dapat dibaca.")) from exc
        try:
            return raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValidationError(
                _("Berkas CSV harus menggunakan pengodean UTF-8.")
            ) from exc

    def action_import(self):
        self.ensure_one()
        if not (self.env.su or self.env.user.has_group("warkop.group_finance_manager")):
            raise AccessError(
                _("Hanya Manajer Admin dan Keuangan yang dapat mengimpor data penjualan POS.")
            )

        text = self._decode_csv_text()
        rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=","))
        self._validate_headers(rows)

        menus = self.env["warkop.menu"].search([("pos_code", "!=", False)])
        menu_by_code = {
            menu.pos_code.strip(): menu
            for menu in menus
            if menu.pos_code and menu.pos_code.strip()
        }
        existing_refs = set(
            self.env["warkop.sales.import.line"]
            .search(
                [
                    ("import_id.branch_id", "=", self.branch_id.id),
                    ("import_id.state", "=", "processed"),
                ]
            )
            .mapped("external_ref")
        )
        seen_in_file = set()

        total_rows = 0
        duplicate_count = 0
        error_count = 0
        valid_vals = []
        log_lines = []

        for row_num, row in enumerate(rows[1:], start=2):
            if not row or all(not cell.strip() for cell in row):
                continue

            total_rows += 1
            if len(row) != len(EXPECTED_HEADERS):
                error_count += 1
                log_lines.append(
                    _(
                        "Baris %(row)d: Perlu diperiksa — jumlah kolom tidak sesuai "
                        "(ditemukan %(found)d, diharapkan %(expected)d)."
                    )
                    % {
                        "row": row_num,
                        "found": len(row),
                        "expected": len(EXPECTED_HEADERS),
                    }
                )
                continue

            (
                raw_trx,
                raw_item,
                raw_date,
                raw_shift,
                raw_menu_code,
                raw_qty,
                raw_total,
                raw_payment,
            ) = [cell.strip() for cell in row]

            ext_ref = False
            if raw_trx and raw_item:
                ext_ref = f"{raw_trx}#{raw_item}"
                if ext_ref in existing_refs or ext_ref in seen_in_file:
                    duplicate_count += 1
                    log_lines.append(
                        _(
                            "Baris %(row)d (%(ref)s): Duplikat — "
                            "transaksi sudah pernah diimpor untuk cabang ini."
                        )
                        % {"row": row_num, "ref": ext_ref}
                    )
                    continue

            row_errors = []
            if not raw_trx:
                row_errors.append(_("id_transaksi wajib diisi"))
            if not raw_item:
                row_errors.append(_("no_item wajib diisi"))

            sale_date = False
            if not raw_date:
                row_errors.append(_("tanggal wajib diisi"))
            elif not DATE_RE.fullmatch(raw_date):
                row_errors.append(
                    _("format tanggal '%s' harus YYYY-MM-DD") % raw_date
                )
            else:
                try:
                    sale_date = datetime.strptime(raw_date, "%Y-%m-%d").date()
                except ValueError:
                    row_errors.append(_("tanggal '%s' tidak valid") % raw_date)

            shift_key = SHIFT_MAP.get(raw_shift.lower())
            if not shift_key:
                row_errors.append(
                    _("shift '%s' tidak dikenali (gunakan pagi, sore, atau subuh)")
                    % raw_shift
                )

            menu = menu_by_code.get(raw_menu_code)
            if not menu:
                row_errors.append(
                    _("kode_menu '%s' tidak ditemukan pada data menu") % raw_menu_code
                )

            qty_val = 0.0
            if not raw_qty:
                row_errors.append(_("jumlah_porsi wajib diisi"))
            else:
                try:
                    if "," in raw_qty:
                        raise ValueError("comma")
                    qty_val = float(raw_qty)
                except ValueError:
                    row_errors.append(
                        _("jumlah_porsi '%s' harus berupa angka") % raw_qty
                    )
                else:
                    if not isfinite(qty_val) or qty_val <= 0:
                        row_errors.append(_("jumlah_porsi harus lebih dari nol"))

            total_val = 0.0
            if not raw_total:
                row_errors.append(_("total wajib diisi"))
            elif (
                THOUSANDS_DOT_RE.fullmatch(raw_total)
                or not PLAIN_NUMBER_RE.fullmatch(raw_total)
            ):
                row_errors.append(
                    _(
                        "total '%s' harus berupa angka tidak negatif tanpa pemisah ribuan"
                    )
                    % raw_total
                )
            else:
                total_val = float(raw_total)

            payment_key = PAYMENT_MAP.get(raw_payment.lower())
            if not payment_key:
                row_errors.append(
                    _(
                        "metode_bayar '%s' tidak dikenali (gunakan tunai, qris, atau debit)"
                    )
                    % raw_payment
                )

            if row_errors:
                error_count += 1
                log_lines.append(
                    _("Baris %(row)d: Perlu diperiksa — %(reasons)s.")
                    % {"row": row_num, "reasons": "; ".join(row_errors)}
                )
                continue

            seen_in_file.add(ext_ref)
            valid_vals.append(
                {
                    "external_ref": ext_ref,
                    "transaction_ref": raw_trx,
                    "item_no": raw_item,
                    "sale_date": sale_date,
                    "shift": shift_key,
                    "menu_id": menu.id,
                    "quantity": qty_val,
                    "total_amount": total_val,
                    "payment_method": payment_key,
                }
            )

        summary_header = _(
            "Berhasil: %(success)d | Duplikat: %(dup)d | Perlu Diperiksa: %(err)d"
        ) % {
            "success": len(valid_vals),
            "dup": duplicate_count,
            "err": error_count,
        }
        if log_lines:
            full_log = "%s\n%s" % (summary_header, "\n".join(log_lines))
        elif total_rows == 0:
            full_log = "%s\n%s" % (
                summary_header,
                _("Tidak ada baris data pada berkas CSV."),
            )
        else:
            full_log = "%s\n%s" % (
                summary_header,
                _("Seluruh baris valid berhasil diimpor tanpa duplikat atau galat."),
            )

        batch = self.env["warkop.sales.import"]
        if valid_vals:
            batch_label = self.csv_filename or str(fields.Date.context_today(self))
            batch = self.env["warkop.sales.import"].create(
                {
                    "name": _("Impor %(branch)s - %(label)s")
                    % {
                        "branch": self.branch_id.code or self.branch_id.name,
                        "label": batch_label,
                    },
                    "branch_id": self.branch_id.id,
                    "filename": self.csv_filename or False,
                    "imported_by": self.env.uid,
                    "state": "processed",
                    "total_rows": total_rows,
                    "success_count": len(valid_vals),
                    "duplicate_count": duplicate_count,
                    "error_count": error_count,
                    "import_log": full_log,
                    "line_ids": [(0, 0, vals) for vals in valid_vals],
                }
            )

        self.write(
            {
                "state": "result",
                "batch_id": batch.id if batch else False,
                "total_rows": total_rows,
                "success_count": len(valid_vals),
                "duplicate_count": duplicate_count,
                "error_count": error_count,
                "result_summary": full_log,
            }
        )
        return {
            "name": _("Hasil Impor Penjualan POS"),
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }

    def action_open_batch(self):
        self.ensure_one()
        if not self.batch_id:
            return {"type": "ir.actions.act_window_close"}
        return {
            "name": _("Batch Impor Penjualan"),
            "type": "ir.actions.act_window",
            "res_model": "warkop.sales.import",
            "res_id": self.batch_id.id,
            "view_mode": "form",
            "target": "current",
        }
