# WebSocket Bridge Server (`web-backend/websocket-server`)

Modul ini merupakan **Python Web Bridge**, yaitu satu-satunya pintu masuk (*single entry point*) bagi **Web Dashboard** untuk mengambil data HTTP maupun aliran pembaruan *real-time* melalui WebSocket.

---

## 1. Peran & Keunggulan Modular

- **Jembatan HTTP & WebSocket:** Mengambil data dari `rest-api-server` (port `8000`) melalui permintaan `HTTP GET`, meneruskan `/api/dashboard` dan `/api/history` ke browser, serta mendorong data pembacaan terbaru secara berkala lewat `WS /ws/live`.
- **Zero Database Credentials:** Modul ini **sama sekali tidak mengimpor SDK database** dan **tidak membutuhkan `serviceAccountKey.json`**. Oleh karena itu, modul ini aman ditempatkan di server terpisah (misalnya server yang terhubung ke internet / Cloudflare Tunnel) sementara server database berada di mesin internal terpisah.
- **Hemat Kuota Firestore saat *Idle*:**
  - Ketika ada browser yang membuka dashboard (`active_connections > 0`), bridge memanggil `GET /api/latest` sesuai `POLL_INTERVAL_SECONDS` (default `2` detik) lalu menyiarkannya ke semua klien WebSocket.
  - Ketika tidak ada browser yang terhubung (`active_connections == 0`), bridge hanya memeriksa `GET /api/health` setiap `10` detik (**0 bacaan Firestore**).

---

## 2. Daftar Endpoint

| Method / Protokol & Path | Sumber | Keterangan |
| :--- | :--- | :--- |
| `GET /api/health` (atau `/health`) | Status internal + `rest-api-server` | Menampilkan `rest_api_url`, `rest_api_reachable` (`true`/`false`), dan jumlah `connected_clients`. |
| `GET /api/dashboard` | `GET {REST_API_BASE_URL}/api/dashboard` | Meneruskan payload lengkap dashboard ke Web App (`502` jika `rest-api-server` mati/tidak terjangkau). |
| `GET /api/history?period=day\|week\|month` | `GET {REST_API_BASE_URL}/api/history` | Meneruskan seri data historis sesuai periode. |
| `WS /ws/live` | Polling `GET {REST_API_BASE_URL}/api/latest` | Mengirim objek `Measurement` terbaru secara *real-time* ke browser. |

---

## 3. Variabel Lingkungan (`.env`)

Salin `.env.example` menjadi `.env` (atau jalankan `run.ps1` untuk membuatnya otomatis):

| Variabel | Default | Keterangan |
| :--- | :--- | :--- |
| `HOST` | `127.0.0.1` | Pertahankan `127.0.0.1` jika diakses lokal atau lewat `cloudflared` di mesin yang sama; ubah ke `0.0.0.0` jika diakses langsung dari komputer lain via LAN/VPN. |
| `PORT` | `8001` | Port TCP WebSocket Bridge. |
| `REST_API_BASE_URL` | `http://127.0.0.1:8000` | Alamat `rest-api-server`. Ubah menjadi `http://<IP_SERVER_REST>:8000` jika berjalan di server terpisah. |
| `POLL_INTERVAL_SECONDS` | `2` | Interval pengambilan `GET /api/latest` saat ada klien WebSocket aktif (detik, minimum `0.2`). |
| `ALLOWED_ORIGINS` | `http://localhost:5173,...` | Daftar URL origin Web Dashboard yang diizinkan (tambahkan URL Firebase Hosting pada mode produksi). |

---

## 4. Cara Menjalankan

> **Catatan:** Jangan menyalin folder `.venv` antar komputer. Buat `.venv` baru di komputer yang menjalankan modul ini. Modul ini tidak memerlukan `serviceAccountKey.json`.

### A. Mode Satu Komputer (`REST_API_BASE_URL=http://127.0.0.1:8000`)

Pastikan `rest-api-server` sudah aktif di `127.0.0.1:8000`.

**Otomatis (Windows PowerShell):**
```powershell
cd web-backend\websocket-server
powershell -ExecutionPolicy Bypass -File .\run.ps1
```

**Manual (Windows / Linux / macOS):**
```bash
cd web-backend/websocket-server
python -m venv .venv
# Aktifkan .venv -> Windows: .\.venv\Scripts\Activate.ps1 | Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
# Salin .env -> Windows: copy .env.example .env | Linux/macOS: cp .env.example .env
python main.py
```

---

### B. Mode Server Terpisah / Mandiri (`rest-api-server` di Komputer Lain)

Digunakan apabila `rest-api-server` berjalan di server terpisah (misalnya IP `192.168.1.10`, port `8000`).

1. Pastikan dari terminal server ini, `rest-api-server` sudah bisa dijangkau:
   ```bash
   curl http://192.168.1.10:8000/api/health
   ```
2. Edit file `.env` pada folder `web-backend/websocket-server`:
   ```dotenv
   # Pilih 127.0.0.1 jika Cloudflare Tunnel (cloudflared) berjalan di komputer ini juga.
   # Ubah ke 0.0.0.0 jika browser/cloudflared mengakses komputer ini dari komputer ke-3 via LAN.
   HOST=127.0.0.1
   PORT=8001

   REST_API_BASE_URL=http://192.168.1.10:8000
   POLL_INTERVAL_SECONDS=2

   # Tambahkan domain Firebase Hosting & localhost tanpa '/' di akhir
   ALLOWED_ORIGINS=http://localhost:5173,http://127.0.0.1:5173,https://iot-matkul-telemetri.web.app,https://iot-matkul-telemetri.firebaseapp.com
   ```
   *(Apabila memilih `HOST=0.0.0.0` agar diakses komputer lain di LAN, buka juga port TCP `8001` pada firewall mesin ini).*
3. Jalankan server menggunakan `run.ps1` atau `python main.py`.
4. Verifikasi status bridge dengan membuka `http://127.0.0.1:8001/api/health`. Pastikan respon menampilkan:
   ```json
   {
     "status": "ok",
     "service": "pantau-daya-websocket-bridge",
     "rest_api_url": "http://192.168.1.10:8000",
     "rest_api_reachable": true,
     "connected_clients": 0
   }
   ```
   Jika `"rest_api_reachable"` bernilai `false`, periksa apakah `rest-api-server` sudah berjalan dengan `HOST=0.0.0.0` dan port `8000` tidak diblokir firewall Server 1.

> Untuk panduan arsitektur multi-server lengkap dan pengaturan Cloudflare Tunnel, lihat [web-backend/README.md](../README.md).
