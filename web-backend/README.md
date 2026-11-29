# Web Backend — Pantau Daya (Bagian B: Database sampai Web Dashboard)

Folder ini berisi implementasi backend **khusus Bagian B** (*Pengambilan Data – Database sampai Web Dashboard*) yang dipisah menjadi **dua layanan Python independen** (`rest-api-server` dan `websocket-server`). Karena komunikasinya murni menggunakan protokol HTTP (`REST`) dan tidak ada ketergantungan direktori kode antar-keduanya, **kedua modul ini dapat dijalankan di satu komputer maupun di server/komputer yang berbeda**.

> Dokumentasi spesifik per modul:
> - [rest-api-server/README.md](./rest-api-server/README.md) — API Gateway *Read-Only* ke Cloud Firestore (Port `8000`)
> - [websocket-server/README.md](./websocket-server/README.md) — Python WebSocket & HTTP Bridge ke Web Dashboard (Port `8001`)

---

## 1. Arsitektur Modular & Alasan Desain Non-Monolit

```mermaid
flowchart LR
    DB[(Cloud Firestore\niot-matkul-telemetri)] -->|Query Read-Only\nFirebase Admin SDK| REST["1. rest-api-server\nPort 8000 (Internal)"]
    REST -->|HTTP GET\n/api/latest, /dashboard, /history| WS["2. websocket-server\nPort 8001 (Web Bridge)"]
    WS -->|HTTP + WS /ws/live| CF["Cloudflare Tunnel / LAN"]
    CF --> WEB["Web Dashboard\n(Firebase Hosting / Browser)"]
```

| Komponen | Port Default | Tugas Utama | Kebutuhan Kunci Database | Diakses Oleh |
| :--- | :--- | :--- | :--- | :--- |
| **Cloud Firestore** | Cloud Google | Menyimpan pembacaan terbaru & rekap historis dari Bagian A | — | `rest-api-server` (baca) & Bagian A (tulis) |
| **`rest-api-server`** | `8000` | API Gateway `HTTP GET` *read-only* ke Firestore + TTL cache RAM | **Ya** (`serviceAccountKey.json`) | `websocket-server` |
| **`websocket-server`** | `8001` | Python Web Bridge: mengambil data via `HTTP GET`, melayani `/api/*` & *push* `WS /ws/live` | **Tidak perlu** | Web Dashboard (via Cloudflare Tunnel / lokal) |

### Keuntungan Pemisahan Dua Modul
1. **Isolasi Kredensial Database:** Hanya `rest-api-server` yang memegang `serviceAccountKey.json`. Komputer `websocket-server` maupun browser sama sekali tidak memiliki akses langsung ke Firestore.
2. **Pemisahan Beban (*Separation of Concerns*):** `rest-api-server` berfokus pada *query* database dan caching TTL, sedangkan `websocket-server` berfokus pada manajemen koneksi klien WebSocket dan *routing* ke Web App.
3. **Siap Terdistribusi (*Distributed Deployment*):** Kedua layanan berkomunikasi lewat `REST_API_BASE_URL`, sehingga mudah dipindahkan ke komputer/server terpisah hanya dengan mengubah file `.env` tanpa menyentuh kode Python.

> **Batas dengan Bagian A:** Pengambilan data dari PLC/sensor (Modbus TCP) serta penulisan ke Cloud Firestore adalah tanggung jawab sistem **Bagian A** dan terpisah sepenuhnya dari folder `web-backend/`.

---

## 2. Daftar Endpoint Tiap Modul

### A. `rest-api-server` (Port `8000` — Read-Only)
- `GET /api/health` — Status server (`"mode": "read-only"`, `"storage_backend"`).
- `GET /api/latest` — Pembacaan terakhir dari dokumen `pantau_daya_meta/current` (cache TTL `2` detik).
- `GET /api/dashboard` — Payload lengkap dashboard: data terakhir, ringkasan hari/bulan ini, jam puncak, dan seri 24 jam / 7 hari / 30 hari (cache TTL `15` detik).
- `GET /api/history?period=day|week|month` — Data seri historis berdasarkan periode.
- `GET /docs` — Dokumentasi interaktif Swagger UI bawaan FastAPI.

### B. `websocket-server` (Port `8001` — Pintu Tunggal ke Web Dashboard)
- `GET /api/health` (atau `/health`) — Status bridge, alamat `rest_api_url`, dan status `rest_api_reachable`.
- `GET /api/dashboard` — Meneruskan data dashboard dari `rest-api-server`.
- `GET /api/history?period=day|week|month` — Meneruskan data historis dari `rest-api-server`.
- `WS /ws/live` — Mendorong pembacaan terbaru (*real-time*) ke browser sesuai `POLL_INTERVAL_SECONDS` (default `2` detik).

---

## 3. Kontrak Skema Cloud Firestore & Keamanan

### A. Koleksi yang Dibaca dari Bagian A
Dengan `FIRESTORE_COLLECTION_PREFIX=pantau_daya_`, modul `rest-api-server` membaca 3 koleksi berikut (seluruh waktu dinormalisasi ke **WIB / `UTC+7`**):

| Koleksi & ID Dokumen | Field yang Dibaca | Keterangan |
| :--- | :--- | :--- |
| `pantau_daya_meta` / `current` | `latest`: `{ timestamp, voltage_v, current_a, power_kw, energy_kwh, power_factor }`, `updated_at` | Pembacaan *real-time* terbaru dari Bagian A. |
| `pantau_daya_hourly` / `YYYY-MM-DDTHH` | `timestamp`, `consumption_kwh`, `power_kw` *(opsional: `date_key`, `label`)* | Agregat konsumsi per jam (maksimum 48 dokumen terbaru dibaca). |
| `pantau_daya_daily` / `YYYY-MM-DD` | `timestamp`, `consumption_kwh`, `power_kw` *(opsional: `date_key`, `month_key`, `weekday_label`, `month_label`)* | Agregat konsumsi harian (maksimum 40 dokumen terbaru dibaca). |

### B. Security Rules & Hemat Kuota Spark Plan
1. Pastikan **Firestore Database ➔ Rules** berada dalam **Production Mode** agar browser/pihak luar tidak bisa membaca database secara langsung:
   ```javascript
   rules_version = '2';
   service cloud.firestore {
     match /databases/{database}/documents {
       match /{document=**} {
         allow read, write: if false;
       }
     }
   }
   ```
2. Simpan kunci **Service Account** dari Firebase Console (`iot-matkul-telemetri`) sebagai:
   `web-backend/rest-api-server/serviceAccountKey.json` *(file ini diabaikan oleh `.gitignore`)*.
3. **Penghematan Kuota Baca (50.000 *reads*/hari):**
   - `rest-api-server` menyimpan hasil query di cache RAM (`LATEST_CACHE_TTL_SECONDS=2` dan `HISTORY_CACHE_TTL_SECONDS=15`).
   - `websocket-server` hanya memanggil `GET /api/latest` ketika ada minimal 1 browser terhubung ke `WS /ws/live`. Saat *idle*, bridge hanya mengecek `GET /api/health` (**0 bacaan Firestore**).

> **Aturan `.venv`:** Folder `.venv` tidak ikut di-commit ke Git. Jangan pernah menyalin `.venv` antar komputer — buat `.venv` baru dan instal `requirements.txt` di setiap komputer tujuan.

---

## 4. Skenario 1: Menjalankan Semua Modul di Satu Komputer

Digunakan apabila `rest-api-server` (`127.0.0.1:8000`) dan `websocket-server` (`127.0.0.1:8001`) berjalan di satu laptop/server yang sama.

### Cara Cepat — `run-all.bat` (Windows)
Klik dua kali `web-backend\run-all.bat`. Skrip ini otomatis membuka dua jendela PowerShell terpisah untuk menjalankan `rest-api-server` dan `websocket-server`.

### Cara Skrip PowerShell — `run.ps1`
> **Catatan:** Jangan men-*double-click* file `.ps1` di File Explorer karena Windows akan membukanya di Notepad. Jalankan melalui PowerShell:

**Terminal 1 (`rest-api-server` — Port `8000`):**
```powershell
cd web-backend\rest-api-server
powershell -ExecutionPolicy Bypass -File .\run.ps1
```

**Terminal 2 (`websocket-server` — Port `8001`):**
```powershell
cd web-backend\websocket-server
powershell -ExecutionPolicy Bypass -File .\run.ps1
```

### Cara Manual dengan `.venv` (Windows / Linux / macOS)

**Terminal 1 (`rest-api-server`):**
```bash
cd web-backend/rest-api-server
python -m venv .venv
# Windows: .\.venv\Scripts\Activate.ps1  |  Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
# Windows: copy .env.example .env         |  Linux/macOS: cp .env.example .env
python main.py
```

**Terminal 2 (`websocket-server`):**
```bash
cd web-backend/websocket-server
python -m venv .venv
# Windows: .\.venv\Scripts\Activate.ps1  |  Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
# Windows: copy .env.example .env         |  Linux/macOS: cp .env.example .env
python main.py
```

*(Mode uji coba tanpa `serviceAccountKey.json`: ubah `STORAGE_BACKEND=memory` pada `web-backend/rest-api-server/.env`, data akan tampil kosong).*

---

## 5. Skenario 2: Menjalankan Tiap Modul di Server Terpisah

*(Mode Multi-Server / Distributed Deployment)*

Arsitektur modular ini memungkinkan **`rest-api-server`** dan **`websocket-server`** berjalan di **dua komputer berbeda** — baik dalam satu jaringan lokal (LAN/Wi-Fi) maupun di jaringan yang berjauhan lintas internet.

```text
┌────────────────────────────────────┐        HTTP GET (:8000)       ┌────────────────────────────────────┐
│  KOMPUTER / SERVER 1               │ ────────────────────────────▶ │  KOMPUTER / SERVER 2               │
│  Modul: web-backend/rest-api-server│  http://<IP_SERVER_1>:8000    │  Modul: web-backend/websocket-server│
│  - Memegang serviceAccountKey.json │                               │  - TIDAK butuh serviceAccountKey   │
│  - .env: HOST=0.0.0.0, PORT=8000   │                               │  - .env: REST_API_BASE_URL=...     │
│  - Firewall: izinkan TCP 8000 LAN  │                               │  - cloudflared ──▶ 127.0.0.1:8001  │
└────────────────────────────────────┘                               └────────────────────────────────────┘
                 │                                                                    │
                 ▼                                                                    ▼
          Cloud Firestore                                               Web Dashboard (Browser / Firebase)
```

### Ringkasan Konfigurasi Tiap Server

| Parameter | Komputer / Server 1 (`rest-api-server`) | Komputer / Server 2 (`websocket-server`) |
| :--- | :--- | :--- |
| Folder yang dibutuhkan | `web-backend/rest-api-server/` | `web-backend/websocket-server/` |
| File `serviceAccountKey.json` | **Wajib ada** | **Tidak diperlukan** |
| `HOST` di `.env` | `0.0.0.0` | `127.0.0.1` *(jika `cloudflared` di Server 2)* atau `0.0.0.0` *(jika diakses komputer lain di LAN)* |
| `PORT` di `.env` | `8000` | `8001` |
| `REST_API_BASE_URL` di `.env` | — | `http://<IP_SERVER_1>:8000` |
| Aturan Firewall | Buka port **TCP `8000`** (Private/LAN) | Buka port **TCP `8001`** *(hanya jika `HOST=0.0.0.0`)* |

---

### Tahap A — Setup di Komputer / Server 1 (`rest-api-server`)

1. Siapkan hanya folder **`web-backend/rest-api-server/`** di Komputer 1 (melalui `git clone` repo ini atau menyalin folder `rest-api-server/` **tanpa** `.venv`).
2. Letakkan **`serviceAccountKey.json`** di dalam `web-backend/rest-api-server/`.
3. Salin `.env.example` menjadi `.env`, lalu ubah `HOST` agar mau menerima permintaan dari Komputer 2:
   ```dotenv
   HOST=0.0.0.0
   PORT=8000
   STORAGE_BACKEND=firestore
   GOOGLE_APPLICATION_CREDENTIALS=./serviceAccountKey.json
   FIRESTORE_COLLECTION_PREFIX=pantau_daya_
   LATEST_CACHE_TTL_SECONDS=2
   HISTORY_CACHE_TTL_SECONDS=15
   ALLOWED_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
   ```
4. Cek alamat IP Komputer 1 di jaringan lokal:
   - **Windows:** jalankan `ipconfig` (lihat bagian `IPv4 Address`, misal `192.168.1.10`).
   - **Linux:** jalankan `hostname -I` atau `ip a`.
5. **Buka Firewall port TCP `8000`** agar Komputer 2 dapat mengakses Komputer 1 (jangan buka ke jaringan publik):
   - **Windows PowerShell (Run as Administrator):**
     ```powershell
     New-NetFirewallRule -DisplayName "Pantau Daya REST API (8000)" -Direction Inbound -LocalPort 8000 -Protocol TCP -Action Allow -Profile Private
     ```
   - **Linux (UFW):**
     ```bash
     sudo ufw allow from 192.168.0.0/16 to any port 8000 proto tcp
     ```
6. Jalankan server di Komputer 1:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\run.ps1
   ```
   Pastikan log menampilkan: `Uvicorn running on http://0.0.0.0:8000`.

---

### Tahap B — Setup di Komputer / Server 2 (`websocket-server`)

1. Siapkan hanya folder **`web-backend/websocket-server/`** di Komputer 2 (tanpa `.venv` dan **tanpa** `serviceAccountKey.json`).
2. **Uji koneksi ke Komputer 1** dari terminal Komputer 2 sebelum menyalakan server:
   ```bash
   curl http://192.168.1.10:8000/api/health
   ```
   *(Ganti `192.168.1.10` dengan IP asli Komputer 1. Pastikan muncul `"status": "ok"`).*
3. Salin `.env.example` menjadi `.env` di `web-backend/websocket-server/`, lalu sesuaikan isinya:
   ```dotenv
   # Pilih 127.0.0.1 jika Cloudflare Tunnel (cloudflared) berjalan di Komputer 2 ini (paling aman).
   # Pilih 0.0.0.0 jika Frontend atau cloudflared mengakses Komputer 2 dari komputer ke-3 lewat LAN.
   HOST=127.0.0.1
   PORT=8001

   # Arahkan ke IP dan port Komputer 1 (Server REST API)
   REST_API_BASE_URL=http://192.168.1.10:8000
   POLL_INTERVAL_SECONDS=2

   # Tambahkan domain Web App produksi (Firebase Hosting) atau IP frontend di LAN
   ALLOWED_ORIGINS=http://localhost:5173,http://127.0.0.1:5173,https://iot-matkul-telemetri.web.app,https://iot-matkul-telemetri.firebaseapp.com
   ```
   > **Catatan jika memilih `HOST=0.0.0.0` di Komputer 2:** Buka juga port TCP `8001` di firewall Komputer 2 (`New-NetFirewallRule -DisplayName "Pantau Daya WebSocket Bridge (8001)" -Direction Inbound -LocalPort 8001 -Protocol TCP -Action Allow -Profile Private` di Windows atau `sudo ufw allow 8001/tcp` di Linux), dan di komputer frontend isi `VITE_API_BASE_URL=http://<IP_SERVER_2>:8001`.
4. Jalankan `websocket-server` di Komputer 2:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\run.ps1
   ```
5. **Verifikasi Bridge:** Buka `http://127.0.0.1:8001/api/health` pada Komputer 2 dan pastikan:
   - `"rest_api_url"` menunjuk ke `http://192.168.1.10:8000`
   - `"rest_api_reachable": true`

---

### Tahap C — Jika Server 1 dan Server 2 Berada di Jaringan / Lokasi Berbeda (Lintas Internet)

Apabila Komputer 1 dan Komputer 2 tidak berada dalam satu router/Wi-Fi yang sama, **jangan melakukan *port forwarding* port `8000` secara terbuka ke internet tanpa enkripsi**. Gunakan salah satu dari dua cara aman berikut:

1. **Opsi 1 — Mesh VPN Privat (Tailscale / ZeroTier) *(Direkomendasikan)*:**
   - Pasang **Tailscale** atau **ZeroTier** di Komputer 1 dan Komputer 2 dengan akun/network yang sama.
   - Kedua komputer akan mendapatkan IP virtual privat terenkripsi (misal `100.64.0.12` di Tailscale).
   - Di Komputer 1, set `HOST=0.0.0.0` (atau khusus ke IP Tailscale) dan izinkan port `8000` untuk antarmuka VPN.
   - Di Komputer 2, isi `REST_API_BASE_URL=http://100.64.0.12:8000`.
2. **Opsi 2 — Cloudflare Tunnel Internal untuk `rest-api-server`:**
   - Biarkan `rest-api-server` di Komputer 1 berjalan aman di `HOST=127.0.0.1`.
   - Buat *Public Hostname* internal di Cloudflare Tunnel pada Komputer 1 (misal `https://rest-internal.domainanda.my.id` ➔ `http://127.0.0.1:8000`).
   - Di Komputer 2, isi `REST_API_BASE_URL=https://rest-internal.domainanda.my.id`.

---

## 6. Menghubungkan ke Frontend & Cloudflare Tunnel Produksi (`cloudflared`)

Karena seluruh permintaan HTTP maupun WebSocket dari Web Dashboard masuk melalui **satu pintu (`websocket-server` port `8001`)**:

1. **Pengujian Lokal (Tanpa Tunnel):**
   Di root repository pada komputer tempat frontend dijalankan, buat `.env.local`:
   ```dotenv
   VITE_API_BASE_URL=http://127.0.0.1:8001
   ```
   *(Atau ganti `127.0.0.1` dengan IP Komputer 2 jika frontend dijalankan dari laptop lain dan Komputer 2 menggunakan `HOST=0.0.0.0`).*
2. **Produksi dengan Cloudflare Tunnel (`cloudflared`):**
   - Jalankan `cloudflared` di komputer tempat **`websocket-server`** aktif:
     ```cmd
     cloudflared tunnel run --token <TOKEN_CLOUDFLARE_ANDA>
     ```
   - Pada **Cloudflare Zero Trust Dashboard ➔ Networks ➔ Tunnels ➔ Public Hostname**, arahkan domain (misal `api-sim.chunmargin.my.id`) ke:
     - **Type:** `HTTP`
     - **URL:** `http://127.0.0.1:8001` (atau `localhost:8001`)
     *(Tidak perlu membuat rute terpisah untuk `/ws/live` ataupun mengekspos port `8000`).*
   - Pastikan `web-backend/websocket-server/.env` mencantumkan URL Firebase Hosting di `ALLOWED_ORIGINS`, lalu restart `websocket-server` setiap kali mengubah `.env`.
   - Pastikan `.env.production` di root repository berisi `VITE_API_BASE_URL=https://api-sim.chunmargin.my.id` sebelum menjalankan `npm run build` dan `firebase deploy --only hosting`.

---

## 7. Verifikasi & Troubleshooting Cepat

| Gejala / Error | Penyebab Umum | Solusi |
| :--- | :--- | :--- |
| **`502 Bad Gateway`** pada `/api/dashboard` atau `"rest_api_reachable": false` | `rest-api-server` belum jalan, mati karena `Ctrl+C`, `HOST` masih `127.0.0.1` pada mode multi-server, atau port `8000` diblokir Firewall. | Pastikan `rest-api-server` aktif, set `HOST=0.0.0.0` (jika beda komputer), buka TCP `8000` di Firewall, lalu cek `curl http://<IP_SERVER_1>:8000/api/health`. |
| **`WebSocket /ws/live 403 Forbidden`** | Cloudflare Tunnel salah diarahkan ke port `8000` (`rest-api-server`), atau origin browser belum ada di `ALLOWED_ORIGINS`. | Arahkan tunnel ke **`http://127.0.0.1:8001`** dan periksa `ALLOWED_ORIGINS` di `websocket-server/.env`. |
| **CORS Error di Console Browser** | Domain Firebase Hosting (`https://...web.app`) belum terdaftar di `ALLOWED_ORIGINS`. | Tambahkan semua origin frontend (dipisahkan koma, tanpa `/` di akhir) pada `websocket-server/.env`, lalu restart server. |
| **Status `"Terhubung langsung"` tetapi panel tertulis `"Tidak aktif"`** | Koneksi ke backend & Firestore berhasil, tetapi `timestamp` data terakhir di Firestore sudah melewati **30 detik**. | Pastikan sistem Bagian A (atau simulator pengisi Firestore) sedang berjalan mengirim pembaruan terbaru. |
| **Double-click `.ps1` malah membuka Notepad** | Asosiasi file bawaan Windows untuk `.ps1` adalah editor teks. | Gunakan **Klik kanan ➔ Run with PowerShell**, jalankan `web-backend\run-all.bat`, atau ketik `powershell -ExecutionPolicy Bypass -File .\run.ps1`. |
| **Log server tiba-tiba berhenti / browser muter terus di Windows CMD/PowerShell** | Mode *QuickEdit / Select* aktif karena area teks terminal tidak sengaja terklik, sehingga proses Python ter-pause oleh Windows. | Klik di jendela terminal lalu tekan `Enter` atau `Esc` agar log berjalan lagi. Hindari `Ctrl+C` saat jendela server aktif (yang justru mematikan server). |
