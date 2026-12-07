# REST API GET Server (`web-backend/rest-api-server get-show`)

Modul ini merupakan **REST API GET Server (Bagian B)** tanpa web framework (menggunakan modul standar bawaan Python `http.server`) yang terbagi menjadi dua file utama:
- **`server_api_GET.py`** — Server HTTP (`BaseHTTPRequestHandler` & `ThreadingHTTPServer`) yang melayani permintaan `HTTP GET` dan `OPTIONS` (CORS), dilengkapi thread `poll_get_loop` untuk monitoring `[AUTO GET]` di terminal.
- **`show.py`** — Modul fungsi pembacaan database **Cloud Firestore** secara *read-only* (`create_connection`, `get_data_from_db`, `get_latest_from_db`, `get_dashboard_from_db`, `get_history_from_db`) dilengkapi TTL cache di RAM.

---

## 1. Peran & Karakteristik Modul

- **Tanpa Web Framework:** Murni menggunakan `http.server` bawaan Python (`BaseHTTPRequestHandler`), tanpa FastAPI, Flask, Uvicorn, maupun Pydantic.
- **Pure `HTTP GET` (Read-Only):** Tidak menyediakan endpoint tulis (`POST`, `PUT`, `DELETE`). Penulisan data ke Firestore merupakan tanggung jawab sistem **Bagian A**.
- **Isolasi Kredensial Database:** Satu-satunya komponen di `web-backend/` yang memegang file kunci **`serviceAccountKey.json`** (Firebase Admin SDK).
- **Hemat Kuota Baca Firestore (TTL Cache):** `show.py` menyimpan hasil query sementara di RAM (`LATEST_CACHE_TTL_SECONDS=2` dan `HISTORY_CACHE_TTL_SECONDS=15`) agar tetap hemat kuota gratis Spark Plan (50.000 *reads*/hari).

---

## 2. Daftar Endpoint (`server_api_GET.py`)

| Method & Path | Fungsi di `show.py` | Keterangan |
| :--- | :--- | :--- |
| `GET /datasensor` | `show.get_data_from_db()` | Mengembalikan data sensor terbaru dalam format `{"data": [...], "status": "success"}` (dipakai juga oleh `[AUTO GET]`). |
| `GET /api/health` | — | Cek status server (`"mode": "read-only"`, `"storage_backend"`). |
| `GET /api/latest` | `show.get_latest_from_db()` | Data pengukuran listrik terakhir dari `pantau_daya_meta/current` (cache `2` detik). |
| `GET /api/dashboard` | `show.get_dashboard_from_db()` | Payload lengkap dashboard: data terkini, ringkasan, jam puncak, serta seri 24 jam, 7 hari, dan 30 hari. |
| `GET /api/history?period=day\|week\|month` | `show.get_history_from_db(period)` | Data grafik historis sesuai periode yang diminta. |

---

## 3. Variabel Lingkungan (`.env`)

Salin `.env.example` menjadi `.env` (atau jalankan `run.ps1` untuk membuatnya otomatis):

| Variabel | Default | Keterangan |
| :--- | :--- | :--- |
| `HOST` | `127.0.0.1` | `127.0.0.1` untuk 1 komputer; ubah ke `0.0.0.0` agar dapat diakses dari komputer lain. |
| `PORT` | `8000` | Port TCP tempat server mendengarkan permintaan HTTP GET. |
| `STORAGE_BACKEND` | `firestore` | `firestore` untuk produksi, atau `memory` untuk uji coba tanpa `serviceAccountKey.json`. |
| `GOOGLE_APPLICATION_CREDENTIALS` | `./serviceAccountKey.json` | Path menuju file kunci Service Account Firebase Admin SDK. |
| `FIRESTORE_COLLECTION_PREFIX` | `pantau_daya_` | Prefix koleksi Firestore (`pantau_daya_meta`, `pantau_daya_hourly`, `pantau_daya_daily`). |
| `LATEST_CACHE_TTL_SECONDS` | `2` | Lama cache pembacaan terbaru di RAM (detik). |
| `HISTORY_CACHE_TTL_SECONDS` | `15` | Lama cache data historis/dashboard di RAM (detik). |
| `AUTO_POLL` | `true` | Menampilkan log `[AUTO GET]` berkala di terminal. Set `false` jika ingin menonaktifkannya. |
| `POLL_INTERVAL_SECONDS` | `5` | Interval auto-polling `GET /datasensor` di terminal (detik). |

---

## 4. Cara Menjalankan (Tanpa `.venv` — Langsung dari VS Code / Terminal)

Pastikan library `firebase-admin` sudah terpasang di Python Global sekali saja:
```powershell
pip install -r requirements.txt
```

Lalu buka file `server_api_GET.py` di VS Code dan klik tombol **▷ Run Python File** di pojok kanan atas, atau jalankan dari terminal:
```powershell
cd "web-backend\rest-api-server get-show"
python server_api_GET.py
```

Verifikasi di komputer lokal: buka `http://127.0.0.1:8000/datasensor` atau `http://127.0.0.1:8000/api/health`.
