# Simulator Telemetri -> Cloud Firestore (Pengganti Bagian A)

Program Python ini menghasilkan data simulasi meter listrik satu fasa dan mengirimkannya langsung ke **Cloud Firestore** (`pantau_daya_meta`, `pantau_daya_hourly`, dan `pantau_daya_daily`) sesuai skema yang dibaca oleh `web-backend/rest-api-server get-show`.

Saat pertama kali dijalankan pada Firestore yang masih kosong (atau jika riwayat kurang dari 24 jam / 7 hari), program otomatis melakukan **seeding** data historis 35 hari dan 48 jam terakhir sehingga grafik 24 jam, 7 hari, 30 hari, ringkasan hari/bulan ini, serta jam puncak di web dashboard langsung terisi.

---

## Prasyarat

- Python 3.10 atau lebih baru.
- File kunci Firebase Admin SDK (`serviceAccountKey.json`).
  - Program otomatis mencari di `./serviceAccountKey.json`, lalu fallback ke `../../web-backend/rest-api-server get-show/serviceAccountKey.json` jika belum disalin ke folder ini.

---

## Cara Menjalankan

> **Catatan Path Windows:** Nama folder ini mengandung spasi dan karakter `&`, jadi selalu apit path dengan tanda kutip (`"..."`).

### Cara 1 — Otomatis dengan `run.ps1` (Windows PowerShell)

```powershell
cd "D:\Documents\kel9-pantau-daya\simulate-data\generate data & send to firestore"
powershell -ExecutionPolicy Bypass -File .\run.ps1
```

Skrip `run.ps1` otomatis membuat `.venv`, menginstal `requirements.txt`, menyalin `.env.example` menjadi `.env`, dan menjalankan `simulate_firestore.py`. Argumen tambahan juga bisa diteruskan langsung, misalnya:

```powershell
powershell -ExecutionPolicy Bypass -File .\run.ps1 --interval 3
```

### Cara 2 — Manual dengan `.venv`

```powershell
cd "D:\Documents\kel9-pantau-daya\simulate-data\generate data & send to firestore"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
python simulate_firestore.py
```

---

## Opsi CLI (`simulate_firestore.py`)

- `--interval 5` — Interval pengiriman pembacaan terbaru ke `pantau_daya_meta/current` dalam detik (default `5`, atau nilai `SEND_INTERVAL_SECONDS` di `.env`). Dashboard menampilkan status **Aktif** selama pembaruan terakhir masih berada dalam 30 detik.
- `--flush-interval 15` — Interval penyimpanan agregat `hourly` dan `daily` ke Firestore dalam detik (default `15`, atau `AGGREGATE_FLUSH_SECONDS` di `.env`) untuk menghemat kuota write Firestore.
- `--once` — Kirim 1 pembacaan live dan simpan agregat lalu keluar.
- `--seed-only` — Hanya mengisi/melengkapi data historis dan `meta/current` lalu keluar.
- `--reseed` — Buat ulang seluruh data historis 35 hari & 48 jam di Firestore lalu lanjut mengirim live reading.
- `--no-seed` — Lewati seeding/backfill otomatis saat startup.
- `--credentials <path>` — Tentukan path manual ke `serviceAccountKey.json`.
- `--prefix pantau_daya_` — Ubah prefix koleksi Firestore (default `pantau_daya_`).
