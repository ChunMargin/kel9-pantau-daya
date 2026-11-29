# Web Backend — Pantau Daya (Bagian B: Database sampai Web Dashboard)

Folder ini berisi implementasi backend **khusus Bagian B** (*Pengambilan Data – Database sampai Web Dashboard*) yang dipisah menjadi **dua service Python modular** agar Web Dashboard tidak pernah mengakses database secara langsung dan tidak bersifat monolit.

---

## 1. Arsitektur Modular & Peran Komponen

```text
[Cloud Firestore (iot-matkul-telemetri)]
       │
       │  Query Read-Only (Firebase Admin SDK)
       ▼
[1. rest-api-server]  ─── berjalan internal di 127.0.0.1:8000 (HTTP GET only)
       │
       │  HTTP GET (/api/latest, /api/dashboard, /api/history)
       ▼
[2. websocket-server] ─── berjalan di port 8001 (Python Web Bridge)
       │
       │  HTTP (/api/dashboard, /api/history) + WebSocket (/ws/live)
       ▼
[Cloudflare Tunnel (cloudflared)] ───▶ [Web Dashboard (Firebase Hosting / Browser)]
```

| Komponen | Lokasi / Port | Tugas Utama | Diakses Oleh |
| :--- | :--- | :--- | :--- |
| **Cloud Firestore** | Cloud Google | Menyimpan pembacaan terbaru & rekap historis dari Bagian A | `rest-api-server` (dan Bagian A sebagai penulis) |
| **`rest-api-server`** | `127.0.0.1:8000` (Internal) | API Gateway murni `HTTP GET` (*read-only*) ke Firestore + TTL cache | `websocket-server` |
| **`websocket-server`** | `0.0.0.0` / `127.0.0.1:8001` | Python Web Bridge: mengambil data dari `rest-api-server`, melayani `/api/*` & *push* `WS /ws/live` | Web Dashboard (via Cloudflare Tunnel / lokal) |

> **Pemisahan dengan Bagian A:** Pengambilan data dari PLC/sensor (Modbus TCP) serta penulisan data ke Cloud Firestore merupakan tugas sistem **Bagian A** dan terpisah sepenuhnya dari folder `web-backend/` ini.

---

## 2. Daftar Endpoint

### A. `rest-api-server` (Port `8000` — Internal Read-Only)
- `GET /api/health` — Status kesehatan server (`mode: "read-only"`).
- `GET /api/latest` — Pembacaan terakhir dari dokumen `meta/current` (cache TTL default `2` detik).
- `GET /api/dashboard` — Payload lengkap dashboard: pembacaan terakhir, ringkasan hari/bulan ini, jam puncak, dan seri 24 jam / 7 hari / 30 hari.
- `GET /api/history?period=day|week|month` — Data seri historis berdasarkan periode.
- `GET /docs` — Dokumentasi interaktif Swagger UI bawaan FastAPI (hanya menampilkan endpoint `GET`).

### B. `websocket-server` (Port `8001` — Pintu Tunggal ke Web Dashboard)
- `GET /api/health` (atau `/health`) — Status bridge dan keterjangkauan `rest-api-server` (`rest_api_reachable`).
- `GET /api/dashboard` — Meneruskan data dashboard dari `rest-api-server`.
- `GET /api/history?period=day|week|month` — Meneruskan data historis dari `rest-api-server`.
- `WS /ws/live` — Mendorong pembacaan terbaru (*real-time*) ke browser sesuai `POLL_INTERVAL_SECONDS` (default `2` detik).

---

## 3. Persiapan Awal di Laptop Server (Sekali Saja)

### A. Aturan `.venv` Saat Pindah ke Komputer Lain
Folder `.venv` sengaja di-ignore oleh Git (lihat `.gitignore`) karena berisi *binary* yang terikat pada OS/lokasi Python masing-masing komputer:
- **Jangan menyalin folder `.venv` antar komputer.** Cukup `git clone` / `git pull` repo ini di laptop server.
- Buat `.venv` baru dan instal paket dari `requirements.txt` di komputer tujuan (atau jalankan `run.ps1` yang mengerjakannya otomatis).

### B. Kunci Firebase (`serviceAccountKey.json`) & Security Rules
1. Buka **Firebase Console** ➔ project **`iot-matkul-telemetri`** ➔ **⚙️ Project Settings** ➔ tab **Service Accounts**.
2. Klik **Generate new private key** untuk mengunduh file JSON.
3. Simpan file tersebut di:
   `web-backend/rest-api-server/serviceAccountKey.json`
   *(File ini otomatis diabaikan oleh `.gitignore` sehingga aman tidak ter-upload ke GitHub).*
4. Pastikan di **Firestore Database ➔ Rules**, akses publik ditutup (*Production Mode*):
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
   Backend Python tetap bisa membaca data melalui jalur Admin SDK, sementara browser/pihak luar tidak bisa langsung menyentuh Firestore.

### C. Penghematan Kuota Baca Firestore (Spark Plan: 50.000 reads/hari)
- `rest-api-server` menggunakan TTL cache di RAM (`LATEST_CACHE_TTL_SECONDS=2` dan `HISTORY_CACHE_TTL_SECONDS=15` di `.env`).
- `websocket-server` hanya memanggil `GET /api/latest` saat ada klien browser yang sedang membuka dashboard. Saat tidak ada yang membuka dashboard, bridge hanya memeriksa `GET /api/health` (**0 bacaan Firestore**).

> **Mode Uji Coba Tanpa Kredensial:** Jika ingin menjalankan tanpa `serviceAccountKey.json`, ubah `STORAGE_BACKEND=memory` pada `web-backend/rest-api-server/.env` (data akan kosong).

---

## 4. Cara Menjalankan Kedua Server

Buka **2 jendela PowerShell** terpisah di laptop server.

### Cara 1 — Otomatis dengan `run.ps1` (Windows PowerShell)

> **Penting:** Jangan men-*double-click* file `.ps1` langsung di File Explorer karena Windows akan membukanya di Notepad. Gunakan **Klik kanan ➔ Run with PowerShell**, atau jalankan perintah di bawah melalui PowerShell.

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

Skrip `run.ps1` akan otomatis membuat `.venv`, menginstal `requirements.txt`, menyalin `.env.example` menjadi `.env` (jika belum ada), lalu menjalankan server.

### Cara 2 — Manual dengan `.venv` (Windows / Linux / macOS)

**Terminal 1 (`rest-api-server`):**
```powershell
cd web-backend\rest-api-server
python -m venv .venv
.\.venv\Scripts\Activate.ps1       # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env             # Linux/macOS: cp .env.example .env
python main.py
```

**Terminal 2 (`websocket-server`):**
```powershell
cd web-backend\websocket-server
python -m venv .venv
.\.venv\Scripts\Activate.ps1       # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env             # Linux/macOS: cp .env.example .env
python main.py
```

---

## 5. Menghubungkan ke Frontend & Cloudflare Tunnel

### A. Pengujian Lokal (Tanpa Tunnel)
Di root repository, isi `.env.local`:
```dotenv
VITE_API_BASE_URL=http://127.0.0.1:8001
```
Lalu jalankan `npm run dev` di root repo.

### B. Produksi dengan Firebase Hosting + Cloudflare Tunnel (`cloudflared`)
Karena semua permintaan Web App masuk melalui port **`8001`**, konfigurasi Cloudflare Tunnel **sama persis dengan saat memakai simulator**:

1. Di Cloudflare Zero Trust Dashboard (atau `config.yml` `cloudflared`), arahkan domain tunnel (misal `api-sim.chunmargin.my.id`) langsung ke:
   `http://localhost:8001`
   *(Tidak perlu memisahkan path `/ws/*` atau membuat subdomain kedua).*
2. Edit `web-backend\websocket-server\.env` dan masukkan URL Firebase Hosting pada `ALLOWED_ORIGINS` (pisahkan dengan koma, tanpa `/` di akhir):
   ```dotenv
   ALLOWED_ORIGINS=http://localhost:5173,http://127.0.0.1:5173,https://iot-matkul-telemetri.web.app,https://iot-matkul-telemetri.firebaseapp.com
   ```
   Setelah mengubah `.env`, restart `websocket-server`.
3. Pastikan `.env.production` di root repo berisi URL HTTPS tunnel (`VITE_API_BASE_URL=https://api-sim.chunmargin.my.id`), lalu jalankan `npm run build` dan `firebase deploy --only hosting` apabila alamat domain berubah.

---

## 6. Verifikasi & Troubleshooting Cepat

- **Cek status kedua server di browser laptop server:**
  - `http://127.0.0.1:8000/api/health` ➔ harus menampilkan `"status": "ok"`, `"mode": "read-only"`, `"storage_backend": "firestore"`.
  - `http://127.0.0.1:8001/api/health` ➔ harus menampilkan `"rest_api_reachable": true`.
- **Dashboard muncul `"Terhubung langsung"` tetapi panel tertulis `"Tidak aktif"`:**
  - Artinya koneksi ke Web Bridge & Firestore sukses, namun `timestamp` data terakhir di Firestore sudah lebih lama dari **30 detik** (karena Bagian A belum rutin mengirim data baru).
- **Dashboard gagal memuat di domain Firebase (CORS Error di Console Browser):**
  - Pastikan domain `https://...web.app` dan `https://...firebaseapp.com` sudah ada di `ALLOWED_ORIGINS` dalam `web-backend/websocket-server/.env`, lalu restart `websocket-server`.

---

## 7. Kontrak Data Firestore (Untuk Tim Bagian A)

Program **Bagian A** cukup menulis ke 3 koleksi berikut (prefix default `pantau_daya_`) agar otomatis terbaca oleh **Bagian B**:

1. **`pantau_daya_meta` / dokumen `current`** (pembacaan terbaru):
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
   *(Field `timestamp` boleh memakai tipe `Timestamp` bawaan Firestore maupun string ISO-8601).*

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
   *(Field `label`, `weekday_label`, `month_label`, `date_key`, dan `month_key` bersifat opsional—jika Bagian A hanya menyimpan `timestamp`, `consumption_kwh`, dan `power_kw`, Bagian B otomatis membentuk label dan pengelompokannya dalam WIB).*
