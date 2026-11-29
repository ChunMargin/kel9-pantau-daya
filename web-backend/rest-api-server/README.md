# REST API Server (`web-backend/rest-api-server`)

Modul ini merupakan **API Gateway Bagian B** yang bertugas membaca data telemetri energi listrik dari **Cloud Firestore** secara *read-only* (`HTTP GET` saja) dan menyediakannya untuk **WebSocket Bridge (`websocket-server`)**.

---

## 1. Peran & Karakteristik Modul

- **Pure `HTTP GET` (Read-Only):** Tidak menyediakan endpoint tulis (`POST`, `PUT`, `DELETE`) maupun koneksi `WebSocket`. Penulisan data ke Firestore merupakan tanggung jawab sistem **Bagian A**.
- **Isolasi Kredensial Database:** Satu-satunya komponen di `web-backend/` yang memegang file kunci **`serviceAccountKey.json`** (Firebase Admin SDK). Komputer lain yang menjalankan `websocket-server` atau browser pengguna **tidak memerlukan** kunci database.
- **Hemat Kuota Baca Firestore (TTL Cache):** Menyimpan hasil query sementara di RAM (`LATEST_CACHE_TTL_SECONDS=2` dan `HISTORY_CACHE_TTL_SECONDS=15`) agar pembacaan tetap segar sekaligus menjaga kuota gratis Spark Plan (50.000 *reads*/hari).

---

## 2. Daftar Endpoint

| Method & Path | Sumber Data Firestore | Keterangan |
| :--- | :--- | :--- |
| `GET /api/health` | Tidak membaca Firestore | Cek status server (`"mode": "read-only"`, `"storage_backend"`). |
| `GET /api/latest` | `pantau_daya_meta/current` | Data pengukuran listrik terakhir (di-cache `2` detik). |
| `GET /api/dashboard` | `meta/current`, `hourly`, `daily` | Payload lengkap dashboard: data terkini, ringkasan, jam puncak, serta seri 24 jam, 7 hari, dan 30 hari. |
| `GET /api/history?period=day\|week\|month` | `hourly` / `daily` | Data grafik historis sesuai periode yang diminta. |
| `GET /docs` | — | Dokumentasi interaktif Swagger UI bawaan FastAPI. |

---

## 3. Variabel Lingkungan (`.env`)

Salin `.env.example` menjadi `.env` (atau jalankan `run.ps1` untuk membuatnya otomatis):

| Variabel | Default | Keterangan |
| :--- | :--- | :--- |
| `HOST` | `127.0.0.1` | `127.0.0.1` untuk 1 komputer; ubah ke `0.0.0.0` agar dapat diakses oleh `websocket-server` di komputer/server terpisah. |
| `PORT` | `8000` | Port TCP tempat server mendengarkan permintaan HTTP. |
| `STORAGE_BACKEND` | `firestore` | `firestore` untuk produksi, atau `memory` untuk uji coba tanpa `serviceAccountKey.json`. |
| `GOOGLE_APPLICATION_CREDENTIALS` | `./serviceAccountKey.json` | Path menuju file kunci Service Account Firebase Admin SDK. |
| `FIRESTORE_COLLECTION_PREFIX` | `pantau_daya_` | Prefix koleksi Firestore (`pantau_daya_meta`, `pantau_daya_hourly`, `pantau_daya_daily`). |
| `LATEST_CACHE_TTL_SECONDS` | `2` | Lama cache pembacaan terbaru di RAM (detik). |
| `HISTORY_CACHE_TTL_SECONDS` | `15` | Lama cache data historis/dashboard di RAM (detik). |
| `ALLOWED_ORIGINS` | `http://localhost:5173,...` | Daftar origin CORS yang diizinkan (pisahkan dengan koma). |

---

## 4. Prasyarat & Persiapan

1. **Python 3.10+** terpasang di komputer target.
2. Letakkan file **`serviceAccountKey.json`** dari Firebase Console (`iot-matkul-telemetri`) di folder ini:
   ```text
   web-backend/rest-api-server/serviceAccountKey.json
   ```
   > **Catatan:** Jangan menyalin folder `.venv` dari komputer lain. Buat `.venv` baru langsung di komputer yang menjalankan modul ini.

---

## 5. Cara Menjalankan

### A. Mode Satu Komputer (`HOST=127.0.0.1`)

Digunakan apabila `websocket-server` berjalan di komputer yang sama.

**Otomatis (Windows PowerShell):**
```powershell
cd web-backend\rest-api-server
powershell -ExecutionPolicy Bypass -File .\run.ps1
```

**Manual (Windows / Linux / macOS):**
```bash
cd web-backend/rest-api-server
python -m venv .venv
# Aktifkan .venv -> Windows: .\.venv\Scripts\Activate.ps1 | Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
# Salin .env -> Windows: copy .env.example .env | Linux/macOS: cp .env.example .env
python main.py
```

Verifikasi di komputer lokal: buka `http://127.0.0.1:8000/api/health`.

---

### B. Mode Server Terpisah / Mandiri (`HOST=0.0.0.0`)

Digunakan apabila **`websocket-server` berjalan di komputer atau server lain** dalam jaringan LAN/VPN yang sama.

1. Edit file `.env` pada folder ini dan ubah `HOST` agar menerima koneksi dari luar loopback:
   ```dotenv
   HOST=0.0.0.0
   PORT=8000
   ```
2. Pastikan port TCP **`8000`** diizinkan masuk melalui Firewall jaringan privat/LAN (jangan dibuka langsung ke internet publik):
   - **Windows PowerShell (Run as Administrator):**
     ```powershell
     New-NetFirewallRule -DisplayName "Pantau Daya REST API (8000)" -Direction Inbound -LocalPort 8000 -Protocol TCP -Action Allow -Profile Private
     ```
   - **Linux (UFW):**
     ```bash
     sudo ufw allow from 192.168.0.0/16 to any port 8000 proto tcp
     ```
3. Cek alamat IP server ini (`ipconfig` di Windows atau `hostname -I` di Linux), misalnya `192.168.1.10`.
4. Jalankan server dengan `run.ps1` atau `python main.py`.
5. Uji dari komputer lain / server `websocket-server`:
   ```bash
   curl http://192.168.1.10:8000/api/health
   ```
   Jika berhasil, server akan mengembalikan:
   ```json
   {"status":"ok","service":"pantau-daya-rest-api","mode":"read-only","storage_backend":"firestore"}
   ```
   Selanjutnya arahkan `REST_API_BASE_URL=http://192.168.1.10:8000` pada `.env` di komputer yang menjalankan `websocket-server`.

> Untuk panduan topologi terdistribusi lengkap (termasuk opsi lintas internet dengan Tailscale atau Cloudflare Tunnel), lihat [web-backend/README.md](../README.md).
