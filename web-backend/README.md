# Web Backend — Pantau Daya (REST API + WebSocket Terpisah)

Folder ini berisi implementasi backend produksi yang dipisah menjadi **dua service Python terpisah** sesuai diagram blok sistem:

```text
[PLC S7-1500] ──(Modbus TCP)──▶ [Python Modbus Bridge]
                                        │
                                  HTTP POST (/api/readings)
                                        ▼
                      ┌───────────────────────────────────┐
                      │ 1. rest-api-server (Port 8000)    │◄──► [Cloud Firestore]
                      │    FastAPI + Uvicorn (HTTP Only)  │
                      └─────────────────┬─────────────────┘
                                        │
                            HTTP GET (/api/latest)
                                        ▼
                      ┌───────────────────────────────────┐
                      │ 2. websocket-server (Port 8001)   │
                      │    Python Web Bridge (WS /ws/live)│
                      └─────────────────┬─────────────────┘
                                        │
                                  WebSocket (WSS)
                                        ▼
                             [Web Dashboard (React)]
```

1. **`rest-api-server/`** — API Gateway murni HTTP REST (`POST /api/readings`, `GET /api/latest`, `GET /api/dashboard`, `GET /api/history`, `GET /api/health`). Tidak memiliki endpoint WebSocket.
2. **`websocket-server/`** — Python Web Bridge yang mengambil data terbaru dari `rest-api-server` melalui `HTTP GET /api/latest` lalu mendorongnya secara *real-time* ke Web Dashboard melalui `WS /ws/live`.

---

## Menggunakan `.venv` Saat Pindah ke Laptop/Komputer Lain

Folder `.venv` sengaja di-ignore oleh Git (lihat `.gitignore`) karena berisi file biner spesifik mesin/OS. Saat memindahkan atau meng-clone repository ini ke laptop server:

1. **Jangan salin folder `.venv` antar komputer.** Cukup `git clone` (atau salin folder proyek tanpa `.venv`), lalu buat `.venv` baru dan pasang paket dari `requirements.txt`.
2. Di Windows PowerShell, masing-masing folder sudah memiliki skrip **`run.ps1`** yang otomatis membuat `.venv`, menginstal `requirements.txt`, menyalin `.env.example` menjadi `.env`, lalu menjalankan server.

> **Catatan keamanan:** File `.env` dan kunci Firebase (`serviceAccountKey.json`) juga tidak di-commit ke Git. Salin file kunci tersebut secara manual ke laptop server.

---

## 1. Menyiapkan Cloud Firestore

1. Buka **Firebase Console** ➔ pilih project kalian ➔ **Project Settings** (ikon gerigi) ➔ tab **Service Accounts**.
2. Klik **Generate new private key**, lalu unduh file JSON-nya.
3. Simpan file tersebut di `web-backend/rest-api-server/serviceAccountKey.json`.
4. Di Firebase Console, pastikan **Firestore Database** sudah diaktifkan (Create database).

### Mengapa Penulisan ke Firestore Dibuat Berkala (Batch Flush)?
Firestore paket gratis (Spark Plan) membatasi **20.000 writes/hari**. Jika data PLC masuk tiap 2 detik dan langsung ditulis ke Firestore setiap 2 detik, akan terjadi **43.200 writes/hari** sehingga kuota habis dalam setengah hari.

Pada `rest-api-server`:
- Setiap `POST /api/readings` langsung memperbarui data terbaru di memori RAM (sehingga `websocket-server` dan `GET /api/dashboard` langsung mendapat data 2 detik sekali tanpa delay).
- Penulisan ke Firestore (`pantau_daya_meta`, `pantau_daya_hourly`, `pantau_daya_daily`) dilakukan dalam **1 batch setiap 60 detik** (dapat diatur lewat `FIRESTORE_FLUSH_INTERVAL_SECONDS`), sehingga hanya memakai sekitar **~1.440–4.320 writes/hari** dan aman untuk pemakaian 24 jam.

> **Mode Uji Coba Tanpa Firestore:** Jika ingin mengetes alur tanpa `serviceAccountKey.json`, ubah `STORAGE_BACKEND=memory` di `web-backend/rest-api-server/.env`.

---

## 2. Menjalankan Kedua Server di Laptop Server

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
# Edit .env jika perlu, lalu jalankan:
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

Setelah berjalan, dokumentasi interaktif REST API tersedia di `http://127.0.0.1:8000/docs`.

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

## 3. Uji Coba Aliran Data Sebelum PLC Terhubung

Buka terminal ke-3 untuk mengirim data sampel via `HTTP POST` ke `rest-api-server`:

```powershell
cd web-backend\rest-api-server
.\.venv\Scripts\python.exe send_sample_reading.py
```

Lalu jalankan frontend dari root repository (`npm run dev`) dengan `.env.local`:
```dotenv
VITE_API_BASE_URL=http://127.0.0.1:8000
VITE_WS_URL=ws://127.0.0.1:8001/ws/live
```

---

## 4. Menghubungkan ke Web App Firebase via Cloudflare Tunnel (`cloudflared`)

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
- **`ALLOWED_ORIGINS`** di `.env` kedua server backend: tambahkan domain Firebase Hosting kalian (misal `https://nama-project.web.app,https://nama-project.firebaseapp.com`).

### Opsi B: 2 Subdomain Terpisah
Arahkan `api.domainkamu.my.id` ke `http://localhost:8000` dan `ws.domainkamu.my.id` ke `http://localhost:8001`.
- **`.env.production` frontend** (sebelum `npm run build` & `firebase deploy`):
  ```dotenv
  VITE_API_BASE_URL=https://api.domainkamu.my.id
  VITE_WS_URL=wss://ws.domainkamu.my.id/ws/live
  ```
- **`ALLOWED_ORIGINS`** di `.env` kedua server backend: tambahkan URL Firebase Hosting kalian.

---

## 5. Format Data untuk Python Modbus Bridge (`modbus_bridge.py`)

Program Python pembaca PLC S7-1500 cukup melakukan `HTTP POST` ke `http://127.0.0.1:8000/api/readings` setiap 1–2 detik dengan JSON:

```json
{
  "voltage_v": 222.4,
  "current_a": 5.42,
  "power_kw": 1.145,
  "power_factor": 0.95,
  "energy_kwh": 18421.25
}
```

- `power_kw` bersifat opsional (jika tidak dikirim, server menghitung otomatis dari `(voltage_v * current_a * power_factor) / 1000`).
- `energy_kwh` bersifat opsional (jika PLC tidak menyediakan register total kWh, server menghitung akumulasi kWh otomatis dari `power_kw * selisih_waktu`).
- `timestamp` bersifat opsional (jika tidak dikirim, server otomatis memakai waktu WIB `UTC+7` saat request diterima).
- Jika `INGEST_API_KEY` diisi di `.env` `rest-api-server`, sertakan header `X-API-Key: <nilai_key>` pada request `POST`.
