# Pantau Daya — Kelompok 9

**Mata Kuliah:** Telemetri dan Jaringan Komunikasi  
**Anggota Kelompok:** Noe, Nasikhul Amin, Rangga

Dashboard monitoring konsumsi energi listrik satu fasa berbasis **React, TypeScript, dan Vite**. Sistem menampilkan parameter kelistrikan secara *real-time*—meliputi tegangan (`V`), arus (`A`), daya aktif (`kW`), energi kumulatif (`kWh`), dan faktor daya—disertai grafik konsumsi 24 jam, rekap 7 hari dan 30 hari, total penggunaan, serta jam konsumsi tertinggi.

Status perangkat pada dashboard tampil **Aktif** apabila `timestamp` pengukuran terakhir berada dalam **30 detik** terakhir (zona waktu `Asia/Jakarta` / WIB); apabila tidak ada pembaruan melewati batas tersebut, status otomatis berubah menjadi **Tidak aktif**.

### Daftar isi

1. [Arsitektur Sistem End-to-End (Modular Non-Monolit)](#1-arsitektur-sistem-end-to-end-modular-non-monolit)
2. [Prasyarat](#2-prasyarat)
3. [Skenario Menjalankan Sistem](#3-skenario-menjalankan-sistem)
4. [Build Produksi, Firebase Hosting, dan Cloudflare Tunnel](#4-build-produksi-firebase-hosting-dan-cloudflare-tunnel)
5. [Struktur Direktori Repository](#5-struktur-direktori-repository)

---

## 1. Arsitektur Sistem End-to-End (Modular Non-Monolit)

Sistem dirancang terpisah secara modular agar **Web Dashboard tidak pernah mengakses Cloud Firestore secara langsung** dan setiap lapisan memiliki tanggung jawab yang jelas:

<p align="center"><img src="./docs/diagrams/arsitektur-end-to-end.svg" alt="Diagram arsitektur Pantau Daya: Bagian A sensor meter listrik, ESP32, PLC S7-1500 dan HMI, Python Bridge, API Gateway ke Cloud Firestore; Bagian B rest-api-server, websocket-server, Cloudflare Tunnel, Web Dashboard" width="100%"></p>

### Urutan aliran data

| No | Komponen | Peran | Koneksi keluar |
| :---: | :--- | :--- | :--- |
| `01` | **Sensor meter listrik** | Mengukur tegangan (`V`), arus (`A`), daya aktif (`kW`), energi (`kWh`), dan faktor daya (`PF`) | Terhubung ke ESP32 |
| `02` | **ESP32** | Akuisisi sinyal sensor dan bertindak sebagai *Modbus TCP client* | Modbus TCP ke PLC Siemens S7-1500 |
| `03` | **PLC Siemens S7-1500 (CPU 1518-4)** | *Modbus TCP server* pusat kendali; terhubung paralel ke **HMI lokal (SIMATIC HMI)** via PROFINET | Modbus TCP ke Python Bridge |
| `04` | **Python Bridge** | Membaca register dari PLC sebagai *Modbus TCP client* | `HTTP POST` ke API Gateway |
| `05` | **API Gateway (Bagian A)** | Menerima, memproses, dan memvalidasi payload tulis ke database | Menulis ke Cloud Firestore |
| `06` | **Cloud Firestore** (`iot-matkul-telemetri`) | Menyimpan pembacaan terbaru (`meta`), agregat per jam (`hourly`), dan harian (`daily`) | Dibaca *read-only* oleh `rest-api-server` |
| `07` | **`rest-api-server`** (`:8000`) | API Gateway *read-only* ke Firestore dilengkapi TTL cache RAM | `HTTP GET` ke `websocket-server` |
| `08` | **`websocket-server`** (`:8001`) | Python Web Bridge (*single entry point*) untuk HTTP & stream `WS /ws/live` | HTTP + WS via Cloudflare Tunnel ke Web Dashboard |
| `09` | **Web Dashboard** (Firebase Hosting) | Menampilkan metrik *real-time*, grafik 24 jam / 7 hari / 30 hari, dan status perangkat | `HTTPS` ke browser pengguna |

- **Bagian A (Akuisisi Data):** Mengambil data dari sensor/PLC dan menuliskannya ke Cloud Firestore. Berjalan terpisah dari folder frontend dan `web-backend/`.
- **Bagian B (`web-backend/`):** Terdiri dari dua layanan Python independen tanpa web framework—[`rest-api-server get-show`](./web-backend/rest-api-server%20get-show/README.md) (`:8000`) sebagai REST API GET (`server_api_GET.py` + `show.py`) dan [`websocket-server`](./web-backend/websocket-server/README.md) (`:8001`) sebagai Python Web Bridge (`server_websocket.py` + `fetch_api.py`). **Keduanya dapat dijalankan di satu komputer maupun di komputer/server yang terpisah.**
- **Frontend (`src/`):** Aplikasi React + TypeScript yang hanya berkomunikasi melalui satu pintu (`websocket-server` / domain tunnel).

### Ringkasan Teknologi (*Tech Stack*)

| Lapisan | Teknologi |
| :--- | :--- |
| **Akuisisi Data (Bagian A)** | Sensor meter listrik, ESP32 (Modbus TCP client), Siemens S7-1500 CPU 1518-4 (Modbus TCP server), HMI SIMATIC via PROFINET, Python Bridge, API Gateway (HTTP POST) |
| **Web Dashboard** | React 19, TypeScript, Vite 6, Recharts, Lucide Icons, CSS custom properties (IBM Plex Sans/Mono) |
| **Python Web Bridge** | Python 3.10+, Standard Library (`urllib.request`, `http`), `websockets` (Tanpa Web Framework) |
| **REST API Gateway (Bagian B)** | Python 3.10+, Standard Library `http.server` (`BaseHTTPRequestHandler`), Firebase Admin SDK (Tanpa Web Framework) |
| **Database & Hosting** | Google Cloud Firestore (Spark Plan, Production Rules), Firebase Hosting |
| **Reverse Tunneling** | Cloudflare Zero Trust Tunnel (`cloudflared`) |

---

## 2. Prasyarat

- **Node.js 18+** dan **npm** untuk menjalankan serta mem-build frontend Web Dashboard.
- **Python 3.10+** untuk menjalankan layanan `web-backend/` maupun simulator di `simulate-data/`.
- **`serviceAccountKey.json`** dari Firebase Console (`iot-matkul-telemetri`), khusus untuk mode yang membaca/menulis ke Cloud Firestore (Opsi A dan Opsi B). Tidak diperlukan untuk simulator RAM lokal (Opsi C).
- **Firebase CLI** (`npm install -g firebase-tools`) apabila melakukan deploy Web Dashboard ke Firebase Hosting.
- **`cloudflared`** apabila mengekspos `websocket-server` ke domain HTTPS pada lingkungan produksi.

---

## 3. Skenario Menjalankan Sistem

Pilih skenario sesuai kebutuhan pengembangan, pengujian, atau deployment:

### Opsi A — Backend Modular Produksi + Cloud Firestore (`web-backend/`)

1. **Mode Satu Komputer (Lokal / Server Tunggal):**
   - Letakkan `serviceAccountKey.json` di `web-backend/rest-api-server get-show/`.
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
   - **Komputer 1** hanya menjalankan **`web-backend/rest-api-server get-show`** (`HOST=0.0.0.0`, `PORT=8000`) dan menyimpan `serviceAccountKey.json`.
   - **Komputer 2** hanya menjalankan **`web-backend/websocket-server`** (`REST_API_BASE_URL=http://<IP_KOMPUTER_1>:8000`, `PORT=8001`) **tanpa** membutuhkan `serviceAccountKey.json`.
   - Cocok untuk memisahkan server penyimpan kredensial database dari server *edge* / Cloudflare Tunnel, baik dalam satu jaringan LAN maupun lintas internet (via Tailscale/ZeroTier atau tunnel internal).
   - Ikuti panduan lengkap langkah demi langkah (termasuk aturan Firewall & verifikasi) di **[Skenario 2: Menjalankan Tiap Modul di Server Terpisah](./web-backend/README.md#5-skenario-2-menjalankan-tiap-modul-di-server-terpisah)**.

---

### Opsi B — Menguji Alur Firestore Penuh dengan Simulator Pengirim Data (`simulate-data/generate data & send to firestore/`)

Gunakan opsi ini apabila perangkat keras PLC/ESP32 (Bagian A) belum dinyalakan, tetapi Anda ingin mengisi data *real-time* dan riwayat 35 hari ke Cloud Firestore agar bisa langsung dilihat melalui `web-backend/` dan Web Dashboard.

1. Pastikan `serviceAccountKey.json` sudah tersedia di `web-backend/rest-api-server get-show/` (simulator otomatis mendeteksinya) atau salin ke folder simulator.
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
   python api.py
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

## 4. Build Produksi, Firebase Hosting, dan Cloudflare Tunnel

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

## 5. Struktur Direktori Repository

```text
kel9-pantau-daya/
├── docs/
│   └── diagrams/
│       ├── arsitektur-end-to-end.svg               # Diagram arsitektur end-to-end (Bagian A & B)
│       └── deployment-multi-server.svg             # Diagram deployment terpisah (Server 1 & 2)
├── public/                                         # Aset statis publik Vite
├── src/                                            # Aplikasi Web Dashboard (React + TypeScript + Vite)
│   ├── App.tsx                                     # Tampilan utama dashboard, kartu metrik, & grafik
│   ├── api.ts                                      # Klien HTTP & WebSocket (/api/dashboard, /ws/live)
│   ├── index.css                                   # Palet warna & variabel desain dashboard
│   ├── main.tsx                                    # Entry point React
│   └── types.ts                                    # Definisi tipe data TypeScript
├── web-backend/                                    # Backend Bagian B (Database -> Web Dashboard)
│   ├── README.md                                   # Panduan lengkap (single-server & multi-server)
│   ├── run-all.bat                                 # Peluncur cepat 2 terminal di Windows
│   ├── rest-api-server get-show/                   # Modul 1: REST API GET Firestore tanpa framework (Port 8000)
│   │   ├── README.md                               # Dokumentasi khusus modul rest-api-server get-show
│   │   ├── server_api_GET.py, show.py              # Server http.server bawaan Python + pembaca Firestore
│   │   └── requirements.txt, .env.example, run.ps1
│   └── websocket-server/                           # Modul 2: Python WebSocket Bridge tanpa framework (Port 8001)
│       ├── README.md                               # Dokumentasi khusus modul websocket-server
│       ├── server_websocket.py, fetch_api.py       # Server websockets + HTTP GET forwarder
│       └── requirements.txt, .env.example, run.ps1
├── simulate-data/                                  # Alat bantu simulasi untuk pengujian
│   ├── generate data & send to firestore/          # Simulator penulis data historis & live ke Firestore
│   │   ├── README.md
│   │   ├── simulate_firestore.py
│   │   └── requirements.txt, .env.example, run.ps1
│   └── restapi+websocket/                          # Simulator REST + WebSocket lokal di memori RAM
│       ├── api.py
│       ├── generate_data.py
│       ├── Dockerfile
│       └── requirements.txt
├── index.html                                      # HTML entry point Vite
├── package.json & vite.config.ts                   # Dependensi & konfigurasi build frontend
├── firebase.json & .firebaserc                     # Konfigurasi deploy Firebase Hosting (iot-matkul-telemetri)
├── .env.example & .env.production                  # Template & konfigurasi URL API frontend
└── README.md                                       # Dokumentasi utama proyek
```
