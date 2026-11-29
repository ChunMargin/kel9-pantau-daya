# Pantau Daya - Kelompok 9

Telemetri dan Jaringan Komunikasi  
Anggota Kelompok: Noe, Nasikhul Amin, Rangga

Dashboard monitoring konsumsi energi listrik satu fasa berbasis React, TypeScript, dan Vite. Data pengukuran yang ditampilkan meliputi tegangan (V), arus (A), daya aktif (kW), energi kumulatif (kWh), dan faktor daya, disertai grafik konsumsi 24 jam, rekap 7 hari/30 hari, serta jam konsumsi tertinggi.

Status perangkat pada dashboard tampil **Aktif** apabila timestamp pengukuran terakhir masih berada dalam **30 detik** terakhir; jika tidak ada pembaruan baru melewati batas tersebut, status berubah menjadi **Tidak aktif**.

---

## Arsitektur Sistem (Modular Non-Monolit)

Aplikasi web ini dirancang agar **tidak mengakses database secara langsung** dari browser. Seluruh alur pengambilan data (**Bagian B: Database sampai Web Dashboard**) berjalan secara modular dan berurutan:

```text
[Cloud Firestore] ──▶ [rest-api-server (:8000)] ──▶ [websocket-server / Web Bridge (:8001)] ──▶ [Web Dashboard]
```

- **Bagian A** (akuisisi data dari PLC/sensor melalui Modbus TCP Bridge dan penulisan ke Cloud Firestore) berjalan terpisah di luar folder frontend dan `web-backend/`.
- **`web-backend/`** berisi dua server Python terpisah khusus untuk **Bagian B** (membaca data dari Firestore melalui REST API, lalu meneruskannya via HTTP & WebSocket ke Web Dashboard).
- **`simulate-data/`** adalah simulator lokal berbasis data acak di memori RAM untuk keperluan pengembangan tampilan UI tanpa koneksi database.

---

## Menjalankan di Lokal

Pilih salah satu sumber data backend di bawah ini sebelum menjalankan frontend:

### Opsi A — Menggunakan Backend Produksi + Cloud Firestore (`web-backend/`)

1. Siapkan `serviceAccountKey.json` di `web-backend/rest-api-server/` (lihat panduan lengkap di [web-backend/README.md](./web-backend/README.md)).
2. Jalankan **`rest-api-server`** pada port `8000` (Terminal 1) dan **`websocket-server`** pada port `8001` (Terminal 2) menggunakan `.venv`.
3. Di root repository, buat file `.env.local` berisi:
   ```dotenv
   VITE_API_BASE_URL=http://127.0.0.1:8001
   ```
4. Jalankan web app (Terminal 3):
   ```bash
   npm install
   npm run dev
   ```

> Untuk detail instalasi `.venv` di laptop lain, struktur koleksi Firestore, dan pengaturan Cloudflare Tunnel, baca [web-backend/README.md](./web-backend/README.md).

---

### Opsi B — Menggunakan Simulator Lokal Tanpa Database (`simulate-data/`)

Python 3.10 atau yang lebih baru diperlukan.

1. **Terminal 1 — Jalankan simulator Python (Port `8000`):**
   ```bash
   cd simulate-data
   python -m venv .venv
   ```
   Aktifkan virtual environment:
   ```bash
   # Windows PowerShell
   .\.venv\Scripts\Activate.ps1

   # macOS / Linux
   source .venv/bin/activate
   ```
   Pasang dependensi dan jalankan simulator:
   ```bash
   pip install -r requirements.txt
   python -m uvicorn api:app --reload --host 127.0.0.1 --port 8000
   ```
   Simulator menghasilkan data sintetis di memori RAM (tidak disimpan ke database).

2. **Terminal 2 — Jalankan web app:**
   Buat `.env.local` di root repo:
   ```dotenv
   VITE_API_BASE_URL=http://127.0.0.1:8000
   ```
   Lalu jalankan:
   ```bash
   npm install
   npm run dev
   ```

Buka URL lokal yang dicetak Vite (umumnya `http://localhost:5173`). Frontend hanya menampilkan data yang diterima dari backend; jika backend belum menyala, dashboard menampilkan status *offline* dan placeholder.

---

## Build, Firebase Hosting, dan Cloudflare Tunnel

Pada mode produksi:
1. Jalankan `web-backend/rest-api-server` (`:8000`) dan `web-backend/websocket-server` (`:8001`) di laptop server.
2. Ekspos **hanya port `8001`** (`http://localhost:8001`) ke domain HTTPS milik tim menggunakan **Cloudflare Tunnel (`cloudflared`)**.
3. Tambahkan domain Firebase Hosting ke `ALLOWED_ORIGINS` di `web-backend/websocket-server/.env` (misalnya `https://iot-matkul-telemetri.web.app,https://iot-matkul-telemetri.firebaseapp.com`).
4. Set `VITE_API_BASE_URL` pada `.env.production` ke URL HTTPS tunnel tersebut **sebelum** menjalankan build (jangan pernah menaruh kredensial backend di variabel `VITE_*`):
   ```bash
   npm run build
   firebase deploy --only hosting
   ```

Konfigurasi `firebase.json` sudah mengarahkan Firebase Hosting ke folder `dist` dan menangani routing SPA. Folder `web-backend` dan `simulate-data` berada di luar `dist` sehingga tidak ikut terunggah ke Firebase Hosting.

---

## Struktur Repository

- `src/` — aplikasi dashboard React (`App.tsx`, klien HTTP/WebSocket `api.ts`, tipe data `types.ts`).
- `web-backend/rest-api-server/` — REST API Server Bagian B (FastAPI `HTTP GET` read-only + Cloud Firestore, berbasis `.venv`).
- `web-backend/websocket-server/` — Python WebSocket Bridge (mengambil data dari `rest-api-server` lalu melayani HTTP & `WS /ws/live` ke Web Dashboard, berbasis `.venv`).
- `web-backend/README.md` — panduan lengkap setup `.venv`, Firestore, kontrak data Bagian A, Cloudflare Tunnel, dan troubleshooting.
- `simulate-data/` — API simulator data sintetis di memori untuk pengembangan UI tanpa database.
