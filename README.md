<div align="center">

<h1>Warkop H. Mahmud ERP</h1>

<p>
  <strong>Sistem Informasi Operasional Terintegrasi</strong>: Kontrol stok &amp; <em>waste</em>, pengadaan berbasis POS Olsera, tutup kas <em>shift</em> lintas cabang, serta analisis HPP &amp; margin menu dalam satu platform Odoo 17.
</p>

<p>
  <a href="#deskripsi-sistem">Deskripsi</a> &nbsp;|&nbsp;
  <a href="#fitur-utama">Fitur Utama</a> &nbsp;|&nbsp;
  <a href="#aktor--kredensial-akun-demo">Akun Demo</a> &nbsp;|&nbsp;
  <a href="#cara-menjalankan-sistem">Cara Menjalankan</a> &nbsp;|&nbsp;
  <a href="#pengujian">Pengujian</a> &nbsp;|&nbsp;
  <a href="#tim-pengembang">Tim (K02-G06)</a>
</p>

<p>
  <img src="https://img.shields.io/badge/Odoo-17.0-714B67?style=flat&logo=odoo&logoColor=white" alt="Odoo 17.0" />
  <img src="https://img.shields.io/badge/PostgreSQL-16-4169E1?style=flat&logo=postgresql&logoColor=white" alt="PostgreSQL 16" />
  <img src="https://img.shields.io/badge/Docker-Compose-2496ED?style=flat&logo=docker&logoColor=white" alt="Docker Compose" />
  <img src="https://img.shields.io/badge/license-LGPL--3-007EC6?style=flat" alt="License LGPL-3" />
  <img src="https://img.shields.io/badge/IF3141-K02--G06-2EA043?style=flat" alt="IF3141 K02-G06" />
</p>

<br />

<img src="docs/screenshots/fr03-cash-consolidation.png" alt="Konsolidasi Kas Harian Lintas Cabang Warkop H. Mahmud" width="90%" />

<p><em>Konsolidasi Kas Harian lintas cabang (Dago &amp; Siliwangi) dengan deteksi otomatis selisih terhadap penjualan POS Olsera.</em></p>

</div>

---

## Deskripsi Sistem

**Sistem Informasi Operasional Terintegrasi Warkop H. Mahmud** adalah aplikasi berbasis **Odoo 17 Community Edition** dan **PostgreSQL 16** (dijalankan dengan Docker) yang dikembangkan sebagai modul kustom `warkop` (`custom_addons/warkop`). Sistem ini dibangun untuk menyatukan pencatatan operasional harian dua cabang **Warkop H. Mahmud** yang beroperasi 24 jam — **Cabang Dago (`WH-DGO`)** dan **Cabang Siliwangi (`WH-SLW`)** — ke dalam satu basis data terpusat tanpa mengubah alur kasir **POS Olsera** yang sudah berjalan di cabang.

Sebelumnya, pencatatan stok, _waste_, pengadaan bahan baku, tutup kas _shift_, dan perhitungan biaya menu tersebar di buku tulis, lembar Excel, dan grup WhatsApp sehingga memicu selisih stok, ketergantungan pengadaan pada perkiraan manual, keterlambatan rekonsiliasi kas lintas cabang, serta ketidakpastian Harga Pokok Penjualan (HPP). Melalui modul `warkop`, seluruh proses operasional tersebut diintegrasikan dengan mekanisme verifikasi dan persetujuan berjenjang sesuai struktur organisasi Warkop H. Mahmud (JB-01 hingga JB-06), dilengkapi pembatasan akses data per cabang (_record rules_) dan jejak audit (_chatter_) pada setiap transaksi.

## Fitur Utama

Modul `warkop` mengimplementasikan 13 fitur (`F-01`–`F-13`) dengan kontrol akses berbasis peran (`F-01`) untuk memenuhi empat kebutuhan fungsional utama (`FR-01`–`FR-04`):

### 1. Kontrol Stok, _Stock Opname_, dan _Waste_ (`FR-01` · `F-02`–`F-05`)

- Pencatatan saldo stok bahan baku per cabang (`WH-DGO` dan `WH-SLW`).
- Pembuatan laporan _stock opname_ dan _waste_ oleh Karyawan Operasional dengan perhitungan selisih otomatis dan lampiran bukti.
- Alur verifikasi oleh Team Leader, persetujuan penyesuaian stok oleh Manajer Operasional, dan riwayat audit pada _chatter_.

<p align="center">
  <img src="docs/screenshots/fr01-stock-opname.png" alt="FR-01 Laporan Stock Opname dan Waste" width="88%" />
</p>

### 2. Impor Penjualan POS &amp; Pengadaan Bahan Baku (`FR-02` · `F-06`–`F-09`)

- Impor berkas CSV penjualan POS Olsera dengan validasi format dan deteksi duplikasi per baris.
- Pengaturan parameter pengadaan per cabang (_safety stock_, periode perencanaan, riwayat penjualan, waktu tunggu pemasok, dan satuan beli) serta wizard perhitungan rekomendasi pembelian berbasis resep.
- Pembuatan _Purchase Order_ (PO) dengan persetujuan berjenjang: PO di atas batas nilai memerlukan persetujuan Owner beserta catatan alasan bila ditolak.

<p align="center">
  <img src="docs/screenshots/fr02-purchase-order.png" alt="FR-02 Rekomendasi Pembelian dan Persetujuan Purchase Order" width="88%" />
</p>

### 3. Tutup Kas _Shift_ &amp; Konsolidasi Kas Harian (`FR-03` · `F-03`, `F-10`–`F-11`)

- Pencatatan tutup kas per _shift_ (**Pagi**, **Sore**, **Subuh**) mencakup saldo awal, tunai dihitung, QRIS, debit, setoran, dan lampiran bukti.
- Verifikasi atau pengembalian laporan tutup kas oleh Team Leader di masing-masing cabang.
- Konsolidasi kas harian lintas cabang oleh Manajer Admin dan Keuangan dengan pembandingan langsung terhadap penjualan POS serta pencatatan jurnal kas.

<p align="center">
  <img src="docs/screenshots/fr03-cash-closing.png" alt="FR-03 Laporan Tutup Kas Shift" width="88%" />
</p>

### 4. Resep Menu, Harga Bahan, HPP, dan Simulasi Margin (`FR-04` · `F-12`–`F-13`)

- Pengelolaan daftar menu (terhubung dengan kode menu POS Olsera), komposisi resep (_Bill of Materials_), dan toleransi _waste_.
- Pencatatan riwayat harga pemasok (`product.supplierinfo`) dengan konversi satuan ukur (UoM) otomatis ke satuan resep.
- Perhitungan otomatis HPP, margin kontribusi (Rp dan %), serta simulasi dampak kenaikan harga bahan terhadap margin menu.

<p align="center">
  <img src="docs/screenshots/fr04-hpp-margin.png" alt="FR-04 Analisis HPP dan Margin Menu" width="88%" />
</p>

## Aktor &amp; Kredensial Akun Demo

Data awal di [`custom_addons/warkop/data/seed.xml`](custom_addons/warkop/data/seed.xml) menyediakan 2 cabang (**Cabang Dago / `WH-DGO`** dan **Cabang Siliwangi / `WH-SLW`**), 5 pemasok, 12 bahan baku (`RM-001`–`RM-012`) dengan saldo awal, 6 menu beserta resepnya, serta akun simulasi untuk seluruh peran.

Semua akun simulasi menggunakan password lokal: **`warkop2026`** (administrator Odoo default: **`admin` / `admin`**).

| Peran | Login | Password | Cakupan Cabang | Tanggung Jawab Utama |
|---|---|---|---|---|
| Owner (JB-01) | `owner` | `warkop2026` | Semua cabang | Menyetujui/menolak PO di atas batas nilai, memantau analisis HPP &amp; margin |
| Manajer Operasional (JB-02) | `manajer.operasional` | `warkop2026` | Semua cabang | Menyetujui penyesuaian stok, memantau saldo stok cabang |
| Manajer Purchasing (JB-03) | `manajer.purchasing` | `warkop2026` | Semua cabang | Parameter pengadaan, rekomendasi pembelian, PO, resep &amp; harga bahan, analisis HPP |
| Manajer Admin &amp; Keuangan (JB-04) | `manajer.keuangan` | `warkop2026` | Semua cabang | Impor penjualan POS CSV, konsolidasi kas harian, analisis HPP &amp; margin |
| Team Leader Dago (JB-05) | `tl.dago` | `warkop2026` | Cabang Dago | Verifikasi laporan stok &amp; tutup kas _shift_ Cabang Dago |
| Team Leader Siliwangi (JB-05) | `tl.siliwangi` | `warkop2026` | Cabang Siliwangi | Verifikasi laporan stok &amp; tutup kas _shift_ Cabang Siliwangi |
| Karyawan Operasional Dago (JB-06) | `karyawan.dago` | `warkop2026` | Cabang Dago | Membuat laporan _stock opname_/_waste_ dan tutup kas _shift_ Cabang Dago |
| Karyawan Operasional Siliwangi (JB-06) | `karyawan.siliwangi` | `warkop2026` | Cabang Siliwangi | Membuat laporan _stock opname_/_waste_ dan tutup kas _shift_ Cabang Siliwangi |

> Pembatasan data antar cabang diterapkan melalui _record rules_ di [`custom_addons/warkop/security/security.xml`](custom_addons/warkop/security/security.xml).

## Cara Menjalankan Sistem

### Prasyarat

- **Docker** (Docker Desktop di Windows/Mac) dan **Git**
- **Python 3.11** — opsional, hanya untuk lint/IDE (bukan untuk menjalankan Odoo)

### Quick Start

1. **Clone repository** dan masuk ke direktori proyek:

```bash
git clone https://github.com/IzzyMeow/IF3141-odoo-K02-G06.git
cd IF3141-odoo-K02-G06
```

2. **Konfigurasi environment** — salin `.env.example` dan isi `POSTGRES_PASSWORD`:

```bash
cp .env.example .env        # Windows: copy .env.example .env
# ubah POSTGRES_PASSWORD di .env
```

3. **Jalankan layanan** Odoo 17 dan PostgreSQL 16:

```bash
docker compose up -d
```

4. **Install modul `warkop`** ke database `odoo_app`:

```bash
docker compose run --rm web odoo -d odoo_app -i warkop --stop-after-init
```

5. **Akses aplikasi** di `http://localhost:8069`:
   - Halaman login Odoo tampil dengan database `odoo_app` aktif.
   - Masuk menggunakan salah satu akun demo pada tabel kredensial di atas (atau `admin` / `admin`, lalu ganti password admin).
   - Pilih menu **Warkop H. Mahmud** untuk mulai menggunakan fitur sesuai peran.

### Perintah Penting

| Keperluan | Perintah |
|---|---|
| Mulai layanan | `docker compose up -d` |
| Lihat log | `docker compose logs -f web` |
| Berhenti (data tetap) | `docker compose down` |
| Berhenti dan **MENGHAPUS data** | `docker compose down -v` |
| Restart setelah ubah Python | `docker compose restart web` |
| Install modul `warkop` | `docker compose run --rm web odoo -d odoo_app -i warkop --stop-after-init` |
| Upgrade modul `warkop` | `docker compose run --rm web odoo -d odoo_app -u warkop --stop-after-init` |
| Jalankan test `warkop` | `docker compose run --rm web odoo -d odoo_test -i warkop --test-enable --test-tags /warkop --stop-after-init --without-demo=all` |
| Backup database | `./scripts/export_db.sh` (Windows: `scripts\export_db.cmd`) |
| Restore database | `./scripts/import_db.sh` (Windows: `scripts\import_db.cmd`) |

<details>
<summary>Catatan operasional Docker, Backup/Restore, IDE, Lint, Troubleshooting, &amp; Keamanan</summary>

#### Catatan Docker &amp; Data
- Gunakan `docker compose run --rm web odoo ...`, bukan `exec`, karena hanya `run` yang melewati entrypoint untuk memasang koneksi database dari `.env`.
- Perubahan file XML dan Python dimuat ulang otomatis (`--dev=reload,xml`); perubahan skema model (field baru, _constraint_, atau data XML) tetap memerlukan **Upgrade modul**.
- Untuk menjalankan test berikutnya pada database `odoo_test` yang sudah ada, ganti `-i` menjadi `-u`.
- Data awal bersama tim disimpan sebagai XML di `custom_addons/warkop/data/seed.xml` (`noupdate="1"`) dan `sequence.xml`. Dump database (`scripts/export_db`) hanya untuk backup pribadi dan tidak di-commit ke git.

#### IDE &amp; Lint
Salin source Odoo agar editor mendukung autocomplete (±70 MB; folder di-ignore git):
```bash
mkdir .odoo-src
docker compose run --rm -T --no-deps --entrypoint tar web cf - -C /usr/lib/python3/dist-packages --exclude=static --exclude=i18n --exclude=i18n_extra --exclude='l10n_*' --exclude='*.po' --exclude='*.pot' --exclude=demo --exclude=__pycache__ odoo | tar xf - -C .odoo-src
```
Tambahkan ke settings VS Code: `{ "python.analysis.extraPaths": ["./.odoo-src"] }`.

Lint (opsional, Python 3.11):
```bash
python3.11 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pylint --rcfile=.pylintrc custom_addons/warkop
```

#### Troubleshooting
- **Port 8069 terpakai**: ubah `ODOO_PORT` di `.env`, lalu `docker compose up -d`.
- **Docker belum menyala**: jalankan Docker Desktop / daemon terlebih dahulu.
- **`variable is missing a value`**: `.env` belum dibuat atau variabel wajib belum diisi.
- **Skrip `.sh` error `Permission denied` atau `\r`**: jalankan `chmod +x scripts/*.sh`; pastikan berkas memakai LF.
- **Modul `warkop` tidak muncul di Apps**: aktifkan Developer Mode, lalu pilih **Apps → Update Apps List**.

#### Keamanan: Development vs Deployment
Konfigurasi di repository ini ditujukan untuk development lokal (kredensial dari `.env`, database tidak membuka port ke host, `admin_passwd` belum diset). Untuk deployment produksi, gunakan `config/odoo.prod.conf.example` (set `admin_passwd`, `list_db = False`, `proxy_mode`, worker, batas memori) dan jangan memakai `--dev`.

</details>

## Pengujian

Suite pengujian otomatis berada di [`custom_addons/warkop/tests/`](custom_addons/warkop/tests/):

| Berkas Test | Cakupan Pengujian |
|---|---|
| `test_purchasing_fr02.py` | Impor penjualan POS CSV, deteksi duplikasi, parameter pengadaan, rekomendasi pembelian, dan persetujuan PO (FR-02) |
| `test_menu_cost.py` | Resep menu, perhitungan HPP, toleransi _waste_, margin kontribusi, dan simulasi margin (FR-04) |
| `test_supplier_price_history.py` | Riwayat harga pemasok (`product.supplierinfo`) dan konversi UoM terhadap HPP |

## Struktur Folder

| Path | Isi |
|---|---|
| `custom_addons/warkop/` | Modul utama Odoo **Warkop H. Mahmud** (di-mount ke `/mnt/extras-addons`) |
| `custom_addons/warkop/models/` | Model domain: `branch.py`, `stock_control.py`, `purchasing.py`, `cash.py`, `menu_cost.py`, `mixins.py` |
| `custom_addons/warkop/wizards/` | Wizard interaktif: alasan stok, impor penjualan CSV, hitung rekomendasi pembelian, penolakan PO |
| `custom_addons/warkop/views/` | Definisi tampilan (`warkop_views.xml`) dan struktur menu (`menus.xml`) |
| `custom_addons/warkop/security/` | Grup peran, _record rules_ (`security.xml`), dan ACL (`ir.model.access.csv`) |
| `custom_addons/warkop/data/` | Data awal (`seed.xml`) dan _sequence_ nomor dokumen (`sequence.xml`) |
| `custom_addons/warkop/tests/` | Suite unit &amp; integration test Odoo |
| `docs/screenshots/` | Tangkapan layar fitur utama untuk dokumentasi README |
| `config/` | Konfigurasi Odoo development (`odoo.conf`) dan contoh produksi (`odoo.prod.conf.example`) |
| `scripts/` | Skrip backup &amp; restore database (`.sh` dan `.cmd`) |

## Tim Pengembang

**Tugas Besar IF3141 Sistem Informasi — Semester I 2026/2027**  
**Kelompok G06 · Kelas K02** · Program Studi Teknik Informatika, STEI ITB  
**Dosen Pengampu:** Dr. Lenny Putri Yulianti, S.T., M.T.

| No | NIM | Nama Lengkap |
|---|---|---|
| 1 | `13524002` | Daniel Anindito Nugroho |
| 2 | `13524026` | Made Branenda Jordhy |
| 3 | `13524062` | Nathan Edward Christofer Marpaung |
| 4 | `13524074` | Bernhard Aprilio Pramana |
| 5 | `13524082` | Al Farabi |

## Kesimpulan dan Saran

### Kesimpulan

Implementasi **Sistem Informasi Operasional Terintegrasi Warkop H. Mahmud** melalui modul kustom `warkop` pada Odoo 17 Community Edition berhasil menyatukan pengelolaan stok dan _waste_ (FR-01), pengadaan berbasis data penjualan POS (FR-02), tutup kas _shift_ dan konsolidasi kas harian lintas cabang (FR-03), serta perhitungan HPP dan simulasi margin menu (FR-04) dalam satu basis data terpusat. Penerapan hak akses berbasis peran dan aturan pembatasan cabang memastikan alur kerja operasional dan verifikasi berjenjang berjalan tertib dari Karyawan Operasional hingga Owner.

### Saran

1. **Integrasi API POS Olsera**: Impor berkas CSV penjualan POS dapat ditingkatkan menjadi sinkronisasi otomatis terjadwal melalui API POS Olsera agar data penjualan masuk secara _real-time_.
2. **Pengembangan Modul SDM &amp; Penggajian**: Kebutuhan pengelolaan kehadiran _fingerprint_, evaluasi kinerja, dan perhitungan gaji/insentif (RQ-06) dapat diimplementasikan pada iterasi lanjutan menggunakan modul _Employees_ dan _Attendances_ Odoo.
3. **Deployment Produksi**: Sebelum digunakan langsung di cabang, lakukan konfigurasi server produksi dengan HTTPS (_reverse proxy_ Nginx), backup otomatis harian, dan penggantian seluruh kredensial demo.
