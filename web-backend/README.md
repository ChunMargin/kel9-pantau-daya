# Web Backend — Pantau Daya (Bagian B: Pengambilan Data Database sampai Web Dashboard)

Folder ini berisi implementasi backend **khusus Bagian B** (*Pengambilan Data – Database sampai Web Dashboard*) yang dipisah menjadi **dua service Python terpisah** sesuai diagram blok sistem:

```text
[Cloud Firestore] ──(Query Read-Only)──▶ [1. rest-api-server (Port 8000, HTTP GET Only)]
                                                       │
                                             HTTP GET (/api/latest)
                                                       ▼
                                           [2. websocket-server (Port 8001, WS /ws/live)]
                                                       │
                                                 WebSocket (WSS)
                                                       ▼
                                             [Web Dashboard (React)]
```

1. **`rest-api-server/`** — API Gateway murni **`HTTP GET` (Read-Only)**: membaca data dari Cloud Firestore (`GET /api/latest`, `GET /api/dashboard`, `GET /api/history`, `GET /api/health`). Tidak memiliki endpoint `POST`/tulis ke database dan tidak memiliki endpoint WebSocket.
2. **`websocket-server/`** — Python Web Bridge (`API Client -> WebSocket`) yang mengambil data terbaru dari `rest-api-server` melalui `HTTP GET /api/latest` lalu mendorongnya secara *real-time* ke Web Dashboard melalui `WS /ws/live`.

> **Pemisahan dengan Bagian A:** Proses akuisisi data PLC dan penulisan data ke Cloud Firestore berada di sistem/program **Bagian A** yang terpisah dari folder `web-backend/` ini.

---

## Menggunakan `.venv` Saat Pindah ke Laptop/Komputer Lain

Folder `.venv` sengaja di-ignore oleh Git (lihat `.gitignore`) karena berisi file biner spesifik mesin/OS. Saat memindahkan atau meng-clone repository ini ke laptop server:

1. **Jangan salin folder `.venv` antar komputer.** Cukup `git clone` (atau salin folder proyek tanpa `.venv`), lalu buat `.venv` baru dan pasang paket dari `requirements.txt`.
2. Di Windows PowerShell, masing-masing folder sudah memiliki skrip **`run.ps1`** yang otomatis membuat `.venv`, menginstal `requirements.txt`, menyalin `.env.example` menjadi `.env`, lalu menjalankan server.

> **Catatan keamanan:** File `.env` dan kunci Firebase (`serviceAccountKey.json`) juga tidak di-commit ke Git. Salin file kunci tersebut secara manual ke laptop server.

---

## 1. Menyiapkan Cloud Firestore

1. Buka **Firebase Console** ➔ pilih project kalian (`iot-matkul-telemetri`) ➔ **Project Settings** (ikon gerigi) ➔ tab **Service Accounts**.
2. Klik **Generate new private key**, lalu unduh file JSON-nya.
3. Simpan file tersebut di `web-backend/rest-api-server/serviceAccountKey.json`.
4. Di tab **Firestore Database ➔ Rules**, pastikan aturan publik disetel ke Production Mode (`allow read, write: if false;`) agar browser tidak bisa mengakses database secara langsung dan wajib melewati REST API Server.

### Penghematan Kuota Baca Firestore (TTL Cache & Idle Health Check)
- `rest-api-server` menyimpan cache singkat di memori RAM (`LATEST_CACHE_TTL_SECONDS=2` untuk `/api/latest` dan `HISTORY_CACHE_TTL_SECONDS=15` untuk `/api/history` & `/api/dashboard`) agar data baru dari Bagian A tetap cepat muncul tanpa membombardir Firestore.
- `websocket-server` hanya memanggil `GET /api/latest` saat ada klien Web Dashboard yang sedang terhubung. Ketika tidak ada dashboard yang dibuka, `websocket-server` hanya mengecek `GET /api/health` (**0 bacaan Firestore**).

---

## 2. Struktur Koleksi Firestore (Kontrak Data dengan Bagian A)

Program **Bagian A** menulis ke 3 koleksi berikut (prefix default `pantau_daya_`) agar langsung terbaca oleh **Bagian B**:

1. **`pantau_daya_meta` / dokumen `current`** (pembacaan paling terbaru):
   ```json
   {
     "latest": {
       "timestamp": "2026-11-29T11:07:30.599910+07:00",
       "voltage_v": 223.1,
       "current_a": 11.0,
       "power_kw": 2.323,
       "energy_kwh": 18420.001,
       "power_factor": 0.95
     },
     "updated_at": "2026-11-29T11:07:30.599910+07:00"
   }
   ```
   *(Catatan: `timestamp` boleh berupa tipe `Timestamp` asli Firestore atau string ISO-8601).*

2. **`pantau_daya_hourly` / dokumen `YYYY-MM-DDTHH`** (rekap per jam, misal `2026-11-29T11`):
   ```json
   {
     "timestamp": "2026-11-29T11:00:00+07:00",
     "date_key": "2026-11-29",
     "label": "11:00",
     "consumption_kwh": 1.245,
     "power_kw": 1.245
   }
   ```

3. **`pantau_daya_daily` / dokumen `YYYY-MM-DD`** (rekap per hari, misal `2026-11-29`):
   ```json
   {
     "timestamp": "2026-11-29T00:00:00+07:00",
     "date_key": "2026-11-29",
     "month_key": "2026-11",
     "weekday_label": "Min",
     "month_label": "29 Nov",
     "consumption_kwh": 14.82,
     "power_kw": 1.18
   }
   ```
   *(Field `label`, `weekday_label`, `month_label`, `date_key`, dan `month_key` bersifat opsional—jika Bagian A hanya menyimpan `timestamp`, `consumption_kwh`, dan `power_kw`, Bagian B akan membentuk labelnya otomatis dari `timestamp` dalam WIB).*

---

## 3. Menjalankan Kedua Server di Laptop Server

Buka **2 tab terminal/PowerShell** terpisah:

### Terminal 1 — `rest-api-server` (Port `8000`)

**Cara cepat (Windows PowerShell):**
```powershell
cd web-backend\rest-api-server
.\run.ps1
```

**Atau manual dengan `.venv` (Windows PowerShell):**
```powershell
cd web-backend\rest-api-server
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
python main.py
```

**Linux / macOS:**
```bash
cd web-backend/rest-api-server
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python main.py
```

Dokumentasi interaktif REST API tersedia di `http://127.0.0.1:8000/docs` (hanya berisi endpoint `GET`).

---

### Terminal 2 — `websocket-server` (Port `8001`)

**Cara cepat (Windows PowerShell):**
```powershell
cd web-backend\websocket-server
.\run.ps1
```

**Atau manual dengan `.venv` (Windows PowerShell):**
```powershell
cd web-backend\websocket-server
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
python main.py
```

**Linux / macOS:**
```bash
cd web-backend/websocket-server
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python main.py
```

---

## 4. Menjalankan Frontend Lokal Bersama Bagian B

Dari root repository (`npm run dev`), isi `.env.local`:
```dotenv
VITE_API_BASE_URL=http://127.0.0.1:8000
VITE_WS_URL=ws://127.0.0.1:8001/ws/live
```

---

## 5. Menghubungkan ke Web App Firebase via Cloudflare Tunnel (`cloudflared`)

Karena ada dua port di laptop server (`8000` untuk REST API, `8001` untuk WebSocket), tersedia dua cara konfigurasi di Cloudflare Tunnel:

### Opsi A (Paling Praktis): 1 Subdomain dengan Path Routing
Di Cloudflare Zero Trust Dashboard (atau file `config.yml` `cloudflared`), arahkan path `/ws/*` ke port `8001` dan sisanya ke port `8000`:

```yaml
ingress:
  - hostname: api.domainkamu.my.id
    path: /ws/*
    service: http://localhost:8001
  - hostname: api.domainkamu.my.id
    service: http://localhost:8000
  - service: http_status:404
```
- **`.env.production` frontend:** cukup isi `VITE_API_BASE_URL=https://api.domainkamu.my.id` (`VITE_WS_URL` tidak perlu diisi).
- **`ALLOWED_ORIGINS`** di `.env` kedua server backend: tambahkan domain Firebase Hosting kalian (misal `https://iot-matkul-telemetri.web.app,https://iot-matkul-telemetri.firebaseapp.com`).

### Opsi B: 2 Subdomain Terpisah
Arahkan `api.domainkamu.my.id` ke `http://localhost:8000` dan `ws.domainkamu.my.id` ke `http://localhost:8001`.
- **`.env.production` frontend** (sebelum `npm run build` & `firebase deploy`):
  ```dotenv
  VITE_API_BASE_URL=https://api.domainkamu.my.id
  VITE_WS_URL=wss://ws.domainkamu.my.id/ws/live
  ```
- **`ALLOWED_ORIGINS`** di `.env` kedua server backend: tambahkan URL Firebase Hosting kalian.
