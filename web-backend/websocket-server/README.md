# WebSocket Bridge Server (`web-backend/websocket-server`)

Modul ini merupakan **Python Web Bridge** tanpa web framework (hanya menggunakan modul bawaan Python + library protokol `websockets`) yang terbagi menjadi dua file:
- **`server_websocket.py`** — Server WebSocket & HTTP ringan pada port `8001` yang melayani `WS /ws/live` serta meneruskan `HTTP GET` ke Web Dashboard.
- **`fetch_api.py`** — Modul fungsi pengambilan data JSON (`urllib.request` bawaan Python) yang meminta data ke `server_api_GET.py` (port `8000`).

---

## 1. Peran & Keunggulan Modular

- **Tanpa Web Framework:** Tidak menggunakan FastAPI, Flask, Uvicorn, maupun Pydantic. Permintaan HTTP (`GET` & `OPTIONS`) menggunakan `urllib.request` standar dan handler `process_request` bawaan `websockets`.
- **Zero Database Credentials:** Modul ini **sama sekali tidak mengimpor SDK database** dan **tidak membutuhkan `serviceAccountKey.json`**.
- **Hemat Kuota Firestore saat *Idle*:**
  - Ketika ada browser yang membuka dashboard (`active_connections > 0`), `server_websocket.py` memanggil `fetch_api.get_latest_data()` setiap `POLL_INTERVAL_SECONDS` (default `2` detik) lalu menyiarkannya ke semua klien WebSocket.
  - Ketika tidak ada browser yang terhubung (`active_connections == 0`), bridge hanya memeriksa `GET /api/health` setiap `10` detik (**0 bacaan Firestore**).

---

## 2. Daftar Endpoint (`server_websocket.py`)

| Method / Protokol & Path | Sumber (`fetch_api.py`) | Keterangan |
| :--- | :--- | :--- |
| `GET /api/health` (atau `/health`) | `check_rest_api_health()` | Menampilkan `rest_api_url`, `rest_api_reachable`, dan `connected_clients`. |
| `GET /datasensor` | `get_datasensor()` | Meneruskan data `/datasensor` dari `server_api_GET.py`. |
| `GET /api/dashboard` | `get_dashboard_data()` | Meneruskan payload lengkap dashboard ke Web App (`502` jika `server_api_GET.py` mati). |
| `GET /api/history?period=day\|week\|month` | `get_history_data(period)` | Meneruskan seri data historis sesuai periode. |
| `WS /ws/live` | `get_latest_data()` | Mengirim data pengukuran terbaru secara *real-time* ke browser. |

---

## 3. Cara Menjalankan (Tanpa `.venv` — Langsung dari VS Code / Terminal)

Pastikan library `websockets` sudah terpasang di Python Global sekali saja:
```powershell
pip install -r requirements.txt
```

Pastikan `server_api_GET.py` di folder `rest-api-server get-show` sudah aktif pada port `8000`, lalu buka file `server_websocket.py` di VS Code dan klik tombol **▷ Run Python File**, atau jalankan dari terminal:
```powershell
cd web-backend\websocket-server
python server_websocket.py
```
