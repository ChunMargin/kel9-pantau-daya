# Pantau Daya — Kelompok 9

**Mata Kuliah:** Telemetri dan Jaringan Komunikasi  
**Anggota Kelompok:** Noe, Nasikhul Amin, Rangga

Dashboard monitoring konsumsi energi listrik satu fasa berbasis **React, TypeScript, dan Vite**. Sistem menampilkan parameter kelistrikan secara *real-time*—meliputi tegangan (`V`), arus (`A`), daya aktif (`kW`), energi kumulatif (`kWh`), dan faktor daya—disertai grafik konsumsi 24 jam, rekap 7 hari dan 30 hari, total penggunaan, serta jam konsumsi tertinggi.

Status perangkat pada dashboard tampil **Aktif** apabila `timestamp` pengukuran terakhir berada dalam **30 detik** terakhir (zona waktu `Asia/Jakarta` / WIB); apabila tidak ada pembaruan melewati batas tersebut, status otomatis berubah menjadi **Tidak aktif**.

---

## 1. Arsitektur Sistem End-to-End (Modular Non-Monolit)

Sistem dirancang terpisah secara modular agar **Web Dashboard tidak pernah mengakses Cloud Firestore secara langsung** dan setiap lapisan memiliki tanggung jawab yang jelas:

```text
[BAGIAN A: Akuisisi Data (PLC / Sensor -> Database)]
  Sensor -> ESP32 -> PLC Siemens S7-1500 (Modbus TCP) -> Python Bridge -> API Gateway (POST)
                                                                                 │
                                                                                 ▼
                                                                    [Cloud Firestore]
                                                                    (iot-matkul-telemetri)
                                                                                 │
                                                                                 ▼
[BAGIAN B: Pengambilan Data (Database -> Web Dashboard)]
  [rest-api-server (:8000)]  ──(HTTP GET)──▶  [websocket-server (:8001)]  ──(HTTP + WS /ws/live)──▶  [Web Dashboard]
     Read-Only Firestore                         Python Web Bridge          (via Cloudflare Tunnel)    (Firebase Hosting)
```

- **Bagian A (Akuisisi Data):** Mengambil data dari sensor/PLC dan menuliskannya ke Cloud Firestore. Berjalan terpisah dari folder frontend dan `web-backend/`.
- **Bagian B (`web-backend/`):** Terdiri dari dua layanan Python independen—[`rest-api-server`](./web-backend/rest-api-server/README.md) (`:8000`) sebagai API Gateway *read-only* dan [`websocket-server`](./web-backend/websocket-server/README.md) (`:8001`) sebagai Python Web Bridge. **Keduanya dapat dijalankan di satu komputer maupun di komputer/server yang terpisah.**
- **Frontend (`src/`):** Aplikasi React + TypeScript yang hanya berkomunikasi melalui satu pintu (`websocket-server` / domain tunnel).

### Ringkasan Teknologi (*Tech Stack*)

| Lapisan | Teknologi |
| :--- | :--- |
| **Web Dashboard** | React 19, TypeScript, Vite, Tailwind CSS v4, Lucide Icons |
| **Python Web Bridge** | Python 3.10+, FastAPI, Uvicorn, HTTPX, WebSockets |
| **REST API Gateway (Bagian B)** | Python 3.10+, FastAPI, Uvicorn, Pydantic v2, Firebase Admin SDK |
| **Database & Hosting** | Google Cloud Firestore (Spark Plan, Production Rules), Firebase Hosting |
| **Reverse Tunneling** | Cloudflare Zero Trust Tunnel (`cloudflared`) |

---

## 2. Skenario Menjalankan Sistem

Pilih skenario sesuai kebutuhan pengembangan, pengujian, atau deployment:

### Opsi A — Backend Modular Produksi + Cloud Firestore (`web-backend/`)

1. **Mode Satu Komputer (Lokal / Server Tunggal):**
   - Letakkan `serviceAccountKey.json` di `web-backend/rest-api-server/`.
   - Jalankan kedua modul backend sekaligus lewat `web-backend\run-all.bat`, atau jalankan satu per satu di 2 terminal dengan `powershell -ExecutionPolicy Bypass -File .\run.ps1` (lihat panduan lengkap di [web-backend/README.md](./web-backend/README.md)).
   - Di root repository, buat `.env.local`:
     ```dotenv
     VITE_API_BASE_URL=http://127.0.0.1:8001
     ```
   - Jalankan frontend di terminal baru:
     ```bash
     npm install
     npm run dev
     ```

2. **Mode Multi-Server / Komputer Terpisah (Terdistribusi):**
   - **Komputer 1** hanya menjalankan **`web-backend/rest-api-server`** (`HOST=0.0.0.0`, `PORT=8000`) dan menyimpan `serviceAccountKey.json`.
   - **Komputer 2** hanya menjalankan **`web-backend/websocket-server`** (`REST_API_BASE_URL=http://<IP_KOMPUTER_1>:8000`, `PORT=8001`) **tanpa** membutuhkan `serviceAccountKey.json`.
   - Cocok untuk memisahkan server penyimpan kredensial database dari server *edge* / Cloudflare Tunnel, baik dalam satu jaringan LAN maupun lintas internet (via Tailscale/ZeroTier atau tunnel internal).
   - Ikuti panduan lengkap langkah demi langkah (termasuk aturan Firewall & verifikasi) di **[Skenario 2: Menjalankan Tiap Modul di Server Terpisah](./web-backend/README.md#5-skenario-2-menjalankan-tiap-modul-di-server-terpisah)**.

---

### Opsi B — Menguji Alur Firestore Penuh dengan Simulator Pengirim Data (`simulate-data/generate data & send to firestore/`)

Gunakan opsi ini apabila perangkat keras PLC/ESP32 (Bagian A) belum dinyalakan, tetapi Anda ingin mengisi data *real-time* dan riwayat 35 hari ke Cloud Firestore agar bisa langsung dilihat melalui `web-backend/` dan Web Dashboard.

1. Pastikan `serviceAccountKey.json` sudah tersedia di `web-backend/rest-api-server/` (simulator otomatis mendeteksinya) atau salin ke folder simulator.
2. Jalankan simulator (perhatikan tanda kutip karena nama folder mengandung spasi dan `&`):
   ```powershell
   cd "simulate-data\generate data & send to firestore"
   powershell -ExecutionPolicy Bypass -File .\run.ps1
   ```
3. Jalankan `web-backend/` dan frontend seperti pada **Opsi A**.

> Detail opsi CLI (`--interval`, `--seed-only`, `--reseed`, dll.) tersedia di [simulate-data/generate data & send to firestore/README.md](./simulate-data/generate%20data%20%26%20send%20to%20firestore/README.md).

---

### Opsi C — Simulator Lokal Murni di RAM Tanpa Database (`simulate-data/restapi+websocket/`)

Gunakan opsi ini untuk pengembangan tampilan UI secara cepat tanpa Cloud Firestore dan tanpa `serviceAccountKey.json` (data sintetis dihitung di memori RAM).

1. **Terminal 1 — Jalankan simulator Python (Port `8000`):**
   ```powershell
   cd "simulate-data\restapi+websocket"
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1       # Linux/macOS: source .venv/bin/activate
   pip install -r requirements.txt
   python -m uvicorn api:app --reload --host 127.0.0.1 --port 8000
   ```
2. **Terminal 2 — Jalankan web app:**
   Buat `.env.local` di root repository:
   ```dotenv
   VITE_API_BASE_URL=http://127.0.0.1:8000
   ```
   Lalu jalankan:
   ```bash
   npm install
   npm run dev
   ```

Buka URL lokal yang dicetak Vite (umumnya `http://localhost:5173`). Jika backend belum menyala, dashboard akan menampilkan status *offline* dan placeholder.

---

## 3. Build Produksi, Firebase Hosting, dan Cloudflare Tunnel

Pada lingkungan produksi:

1. Jalankan `rest-api-server` (`:8000`) dan `websocket-server` (`:8001`) di satu komputer atau di server terpisah.
2. Ekspos **hanya endpoint `websocket-server` (`http://127.0.0.1:8001`)** ke domain HTTPS milik tim menggunakan **Cloudflare Tunnel (`cloudflared`)**.
3. Pastikan domain Firebase Hosting tercantum pada `ALLOWED_ORIGINS` di `web-backend/websocket-server/.env`:
   ```dotenv
   ALLOWED_ORIGINS=http://localhost:5173,http://127.0.0.1:5173,https://iot-matkul-telemetri.web.app,https://iot-matkul-telemetri.firebaseapp.com
   ```
4. Pastikan `.env.production` di root repository mengarah ke domain HTTPS tunnel (`VITE_API_BASE_URL=https://api-sim.chunmargin.my.id`) **sebelum** melakukan build (jangan pernah menyimpan kredensial rahasia di variabel `VITE_*`):
   ```bash
   npm run build
   firebase deploy --only hosting
   ```

Konfigurasi `firebase.json` sudah mengarahkan Firebase Hosting ke folder `dist/` dan menangani routing SPA. Folder `web-backend/` dan `simulate-data/` berada di luar `dist/` sehingga tidak ikut terunggah ke Firebase Hosting.

---

## 4. Struktur Direktori Repository

```text
kel9-pantau-daya/
├── src/                                            # Aplikasi Web Dashboard (React + TypeScript + Vite)
│   ├── App.tsx                                     # Tampilan utama dashboard, kartu metrik, & grafik
│   ├── api.ts                                      # Klien HTTP & WebSocket (/api/dashboard, /ws/live)
│   └── types.ts                                    # Definisi tipe data TypeScript
├── web-backend/                                    # Backend Bagian B (Database -> Web Dashboard)
│   ├── README.md                                   # Panduan lengkap (single-server & multi-server)
│   ├── run-all.bat                                 # Peluncur cepat 2 terminal di Windows
│   ├── rest-api-server/                            # Modul 1: REST API Read-Only Firestore (Port 8000)
│   │   ├── README.md                               # Dokumentasi khusus modul rest-api-server
│   │   ├── main.py, models.py, storage.py          # Server FastAPI + adapter Firestore + TTL cache
│   │   ├── requirements.txt, .env.example, run.ps1
│   └── websocket-server/                           # Modul 2: Python WebSocket Bridge (Port 8001)
│       ├── README.md                               # Dokumentasi khusus modul websocket-server
│       ├── main.py                                 # Server FastAPI proxy HTTP + broadcast WS /ws/live
│       ├── requirements.txt, .env.example, run.ps1
├── simulate-data/                                  # Alat bantu simulasi untuk pengujian
│   ├── generate data & send to firestore/          # Simulator penulis data historis & live ke Firestore
│   │   └── README.md
│   └── restapi+websocket/                          # Simulator REST + WebSocket lokal di memori RAM
├── firebase.json & .firebaserc                     # Konfigurasi deploy Firebase Hosting (iot-matkul-telemetri)
├── .env.example & .env.production                  # Template & konfigurasi URL API frontend
└── README.md                                       # Dokumentasi utama proyek
```
