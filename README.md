# Sistem Informasi Operasional Terintegrasi — Warkop H. Mahmud

**Tugas Besar IF3141 Sistem Informasi — Semester I 2026/2027**  
**Program Studi Teknik Informatika, STEI ITB**

## Identitas Kelompok

- **Kelompok**: Kelompok G06
- **Kelas**: K02
- **Dosen Pengampu**: Dr. Lenny Putri Yulianti, S.T., M.T.
- **Nama Sistem**: Sistem Informasi Operasional Terintegrasi Warkop H. Mahmud
- **Perusahaan**: Warkop H. Mahmud (Cabang Dago & Cabang Siliwangi, Bandung)

### Anggota Kelompok

| No | NIM | Nama Lengkap |
|---|---|---|
| 1 | `13524002` | Daniel Anindito Nugroho |
| 2 | `13524026` | Made Branenda Jordhy |
| 3 | `13524062` | Nathan Edward Christofer Marpaung |
| 4 | `13524074` | Bernhard Aprilio Pramana |
| 5 | `13524082` | Al Farabi |

---

## Deskripsi Sistem

**Sistem Informasi Operasional Terintegrasi Warkop H. Mahmud** adalah sistem informasi berbasis **Odoo 17 Community Edition** dan **PostgreSQL 16** (dijalankan dengan Docker) yang dikembangkan sebagai modul kustom `warkop` (`custom_addons/warkop`). Sistem ini dirancang untuk menyatukan pencatatan operasional harian dua cabang **Warkop H. Mahmud** yang beroperasi 24 jam — yaitu **Cabang Dago (`WH-DGO`)** dan **Cabang Siliwangi (`WH-SLW`)** — ke dalam satu basis data terpusat tanpa mengubah alur kasir **POS Olsera** yang sudah berjalan di cabang.

Sebelumnya, pencatatan stok, _waste_, pengadaan bahan baku, tutup kas _shift_, dan perhitungan biaya menu tersebar di buku tulis, lembar Excel, dan grup WhatsApp sehingga memicu selisih stok, ketergantungan pengadaan pada perkiraan manual, keterlambatan rekonsiliasi kas lintas cabang, serta ketidakpastian Harga Pokok Penjualan (HPP). Melalui modul `warkop`, seluruh proses operasional tersebut diintegrasikan dengan mekanisme verifikasi dan persetujuan berjenjang sesuai struktur organisasi Warkop H. Mahmud (JB-01 hingga JB-06), dilengkapi pembatasan akses data per cabang (_record rules_) dan jejak audit (_chatter_) pada setiap transaksi.

## Fitur Utama

Modul `warkop` mengimplementasikan 13 fitur (`F-01`–`F-13`) yang memenuhi empat kebutuhan fungsional utama (`FR-01`–`FR-04`):

- **Umum (`F-01`) — Login dan Akses Sesuai Peran**
  - Autentikasi per peran jabatan dengan pembatasan menu, aksi, dan data lintas cabang melalui _security groups_, ACL, dan _record rules_.
- **FR-01 (`F-02`–`F-05`) — Kontrol Stok, _Stock Opname_, dan _Waste_**
  - Pengelolaan saldo stok bahan baku per cabang (`WH-DGO` dan `WH-SLW`).
  - Pencatatan laporan _stock opname_ dan _waste_ beserta lampiran bukti oleh Karyawan Operasional.
  - Alur verifikasi oleh Team Leader, persetujuan penyesuaian stok oleh Manajer Operasional, serta riwayat audit penyesuaian.
- **FR-02 (`F-06`–`F-09`) — Impor Penjualan POS & Pengadaan (_Purchasing_)**
  - Pengaturan parameter pengadaan per cabang dan bahan (_safety stock_, periode perencanaan, riwayat penjualan, waktu tunggu pemasok, dan satuan beli).
  - Impor penjualan POS (Olsera) melalui berkas CSV dengan validasi dan deteksi duplikasi.
  - Wizard perhitungan rekomendasi pembelian otomatis berdasarkan saldo stok, _safety stock_, dan pemakaian historis berbasis resep.
  - Pembuatan dan alur persetujuan _Purchase Order_ (PO) oleh Manajer Purchasing dan Owner berdasarkan batas nilai transaksi.
- **FR-03 (`F-03`, `F-10`–`F-11`) — Tutup Kas _Shift_ & Konsolidasi Kas Harian**
  - Laporan tutup kas per _shift_ (**Pagi**, **Sore**, **Subuh**) mencakup saldo awal, tunai dihitung, QRIS, debit, dan setoran.
  - Verifikasi atau pengembalian laporan tutup kas oleh Team Leader.
  - Konsolidasi kas harian lintas cabang oleh Manajer Admin dan Keuangan beserta perbandingan terhadap total penjualan POS dan pencatatan jurnal kas.
- **FR-04 (`F-12`–`F-13`) — Resep Menu, Harga Bahan, HPP, dan Margin**
  - Pengelolaan daftar menu (terhubung dengan kode menu POS Olsera) beserta komposisi resep (_Bill of Materials_) dan toleransi _waste_.
  - Pengelolaan harga bahan baku berbasis riwayat pemasok (`product.supplierinfo`) dengan konversi satuan (UoM) otomatis.
  - Perhitungan HPP, margin kontribusi (Rp dan %), serta simulasi dampak perubahan harga bahan terhadap margin menu.

## Aktor & Kredensial Akun Demo

Data awal di `custom_addons/warkop/data/seed.xml` menyediakan 2 cabang (**Cabang Dago / `WH-DGO`** dan **Cabang Siliwangi / `WH-SLW`**), 5 pemasok, 12 bahan baku (`RM-001` s.d. `RM-012`) dengan saldo awal, 6 menu beserta resepnya, serta akun simulasi untuk setiap peran.

Semua akun simulasi menggunakan password lokal: **`warkop2026`** (administrator Odoo default: **`admin` / `admin`**).

| Peran | Login | Password | Cakupan Cabang | Tanggung Jawab Utama |
|---|---|---|---|---|
| Owner (JB-01) | `owner` | `warkop2026` | Semua cabang | Menyetujui/menolak PO di atas batas nilai, memantau analisis HPP & margin |
| Manajer Operasional (JB-02) | `manajer.operasional` | `warkop2026` | Semua cabang | Menyetujui penyesuaian stok, memantau saldo stok cabang |
| Manajer Purchasing (JB-03) | `manajer.purchasing` | `warkop2026` | Semua cabang | Parameter pengadaan, rekomendasi pembelian, PO, resep & harga bahan, analisis HPP |
| Manajer Admin & Keuangan (JB-04) | `manajer.keuangan` | `warkop2026` | Semua cabang | Impor penjualan POS CSV, konsolidasi kas harian, analisis HPP & margin |
| Team Leader Dago (JB-05) | `tl.dago` | `warkop2026` | Cabang Dago | Verifikasi laporan stok & tutup kas _shift_ Cabang Dago |
| Team Leader Siliwangi (JB-05) | `tl.siliwangi` | `warkop2026` | Cabang Siliwangi | Verifikasi laporan stok & tutup kas _shift_ Cabang Siliwangi |
| Karyawan Operasional Dago (JB-06) | `karyawan.dago` | `warkop2026` | Cabang Dago | Membuat laporan _stock opname_/_waste_ dan tutup kas _shift_ Cabang Dago |
| Karyawan Operasional Siliwangi (JB-06) | `karyawan.siliwangi` | `warkop2026` | Cabang Siliwangi | Membuat laporan _stock opname_/_waste_ dan tutup kas _shift_ Cabang Siliwangi |

> Pembatasan data antar cabang diterapkan melalui _record rules_ di `custom_addons/warkop/security/security.xml`.

## Prasyarat

- Docker (Docker Desktop di Windows/Mac) dan Git
- Python 3.11 — opsional, hanya untuk lint/IDE (bukan untuk menjalankan Odoo)

## Cara Menjalankan Sistem (Quick Start)

1. Clone repository dan masuk ke direktori proyek:

```bash
git clone https://github.com/IzzyMeow/IF3141-odoo-K02-G06.git
cd IF3141-odoo-K02-G06
```

2. Salin berkas environment dan isi `POSTGRES_PASSWORD`:

```bash
cp .env.example .env        # Windows: copy .env.example .env
# ubah POSTGRES_PASSWORD di .env
```

3. Jalankan layanan Odoo 17 dan PostgreSQL 16:

```bash
docker compose up -d
```

4. Pasang modul `warkop` ke database `odoo_app`:

```bash
docker compose run --rm web odoo -d odoo_app -i warkop --stop-after-init
```

5. Buka `http://localhost:8069` pada peramban.
   - **Expected result**: Halaman login Odoo muncul dan database `odoo_app` aktif.
   - Masuk menggunakan salah satu akun demo pada tabel kredensial di atas (atau `admin` / `admin`, lalu ganti password admin).
   - Setelah login, pilih aplikasi **Warkop H. Mahmud** dari menu utama untuk mengakses fitur sesuai peran.

## Perintah Penting (Commands)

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

Catatan:

- Gunakan `docker compose run --rm web odoo ...`, bukan `exec`, karena hanya `run` yang melewati entrypoint untuk memasang koneksi database dari `.env`.
- Perubahan file XML dan Python dimuat ulang otomatis (`--dev=reload,xml`); perubahan skema model (field baru, _constraint_, atau data XML) tetap memerlukan **Upgrade modul**.
- Untuk menjalankan test berikutnya pada database `odoo_test` yang sudah ada, ganti `-i` menjadi `-u`.
- Backup menyimpan dump database dan filestore ke `dump/` (tidak di-commit). Restore **menimpa** database `ODOO_DB_NAME` dan harus dipulihkan ke nama database yang sama dengan saat di-export.

## Pengujian

Suite pengujian otomatis berada di `custom_addons/warkop/tests/`:

- `test_purchasing_fr02.py` — pengujian alur impor penjualan POS CSV, parameter pengadaan, rekomendasi pembelian, dan persetujuan PO (FR-02).
- `test_menu_cost.py` — pengujian resep menu, perhitungan HPP, toleransi _waste_, margin, dan simulasi margin (FR-04).
- `test_supplier_price_history.py` — pengujian riwayat harga pemasok (`product.supplierinfo`) dan konversi UoM terhadap HPP.

## Data: XML untuk Tim, Dump untuk Pribadi

- Data awal dan referensi bersama tim (akun demo, cabang, pemasok, bahan baku, stok awal, menu, dan nomor urutan) ditulis sebagai **XML** di `custom_addons/warkop/data/seed.xml` (`noupdate="1"`) dan `custom_addons/warkop/data/sequence.xml`.
- **Dump database** (`scripts/export_db`) hanya digunakan untuk backup pribadi atau memindahkan state sementara. Dump tidak di-commit ke git.

## Struktur Folder

| Path | Isi |
|---|---|
| `custom_addons/warkop/` | Modul utama Odoo **Warkop H. Mahmud** (di-mount ke `/mnt/extras-addons`) |
| `custom_addons/warkop/models/` | Model domain: `branch.py`, `stock_control.py`, `purchasing.py`, `cash.py`, `menu_cost.py`, `mixins.py` |
| `custom_addons/warkop/wizards/` | Wizard interaktif: alasan stok, impor penjualan CSV, hitung rekomendasi pembelian, penolakan PO |
| `custom_addons/warkop/views/` | Definisi tampilan (`warkop_views.xml`) dan struktur menu (`menus.xml`) |
| `custom_addons/warkop/security/` | Grup peran, _record rules_ (`security.xml`), dan ACL (`ir.model.access.csv`) |
| `custom_addons/warkop/data/` | Data awal (`seed.xml`) dan _sequence_ nomor dokumen (`sequence.xml`) |
| `custom_addons/warkop/tests/` | Suite unit & integration test Odoo |
| `config/odoo.conf` | Konfigurasi Odoo untuk development |
| `config/odoo.prod.conf.example` | Contoh konfigurasi deployment (tidak dipakai compose) |
| `dump/` | Hasil backup database (di-ignore git) |
| `scripts/` | Skrip backup/restore (`.sh` dan `.cmd`) |
| `docs/` | Dokumentasi referensi template |
| `.env.example` | Contoh variabel lingkungan; salin ke `.env` |

## IDE dan Lint

Salin source Odoo agar editor mendukung autocomplete (±70 MB; folder di-ignore git):

```bash
mkdir .odoo-src
docker compose run --rm -T --no-deps --entrypoint tar web cf - -C /usr/lib/python3/dist-packages --exclude=static --exclude=i18n --exclude=i18n_extra --exclude='l10n_*' --exclude='*.po' --exclude='*.pot' --exclude=demo --exclude=__pycache__ odoo | tar xf - -C .odoo-src
```

Tambahkan path tersebut ke konfigurasi editor (misalnya VS Code):

```json
{ "python.analysis.extraPaths": ["./.odoo-src"] }
```

Lint (opsional, memerlukan Python 3.11):

```bash
python3.11 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pylint --rcfile=.pylintrc custom_addons/warkop
```

## Troubleshooting

- **Port 8069 terpakai**: ubah `ODOO_PORT` di `.env`, lalu `docker compose up -d`.
- **Docker belum menyala**: jalankan Docker Desktop / daemon terlebih dahulu.
- **`variable is missing a value`**: `.env` belum dibuat atau variabel wajib belum diisi.
- **Skrip `.sh` error `Permission denied` atau `\r`**: jalankan `chmod +x scripts/*.sh`; pastikan berkas memakai LF.
- **Windows**: gunakan skrip `.cmd` dari Command Prompt, atau jalankan `.sh` di WSL.
- **Modul `warkop` tidak muncul di Apps**: aktifkan Developer Mode, lalu pilih **Apps → Update Apps List**.

## Keamanan: Development vs Deployment

Konfigurasi di repository ini ditujukan untuk development lokal: kredensial diambil dari `.env`, database tidak membuka port ke host, dan `admin_passwd` (master password database manager) sengaja tidak diset. Untuk deployment produksi, gunakan `config/odoo.prod.conf.example` (set `admin_passwd`, `list_db = False`, `proxy_mode`, worker, batas memori) dan jangan memakai `--dev`.

## Kesimpulan dan Saran

### Kesimpulan

Implementasi **Sistem Informasi Operasional Terintegrasi Warkop H. Mahmud** menggunakan modul kustom `warkop` pada Odoo 17 Community Edition berhasil menyatukan pengelolaan stok dan _waste_ (FR-01), pengadaan berbasis data penjualan POS (FR-02), tutup kas _shift_ dan konsolidasi kas harian lintas cabang (FR-03), serta perhitungan HPP dan simulasi margin menu (FR-04) dalam satu basis data terpusat. Penerapan hak akses berbasis peran dan aturan pembatasan cabang memastikan alur kerja operasional dan verifikasi berjenjang berjalan tertib dari Karyawan Operasional hingga Owner.

### Saran

1. **Integrasi API POS Olsera**: Untuk pengembangan berikutnya, impor berkas CSV penjualan POS dapat ditingkatkan menjadi sinkronisasi otomatis terjadwal melalui API POS Olsera agar data penjualan masuk secara _real-time_.
2. **Pengembangan Modul SDM & Penggajian**: Kebutuhan pengelolaan kehadiran _fingerprint_, evaluasi kinerja, dan perhitungan gaji/insentif (RQ-06) dapat diimplementasikan pada iterasi lanjutan menggunakan modul _Employees_ dan _Attendances_ Odoo.
3. **Deployment Produksi**: Sebelum digunakan langsung di cabang, lakukan konfigurasi server produksi dengan HTTPS (reverse proxy Nginx), backup otomatis harian, dan penggantian seluruh kredensial demo.
