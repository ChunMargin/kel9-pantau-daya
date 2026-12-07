from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import threading
import time
import urllib.parse
import urllib.request
import show

# Konfigurasi server HTTP GET (show._load_env_file sudah otomatis memuat .env jika ada)
host = os.getenv("HOST", "127.0.0.1")
port = int(os.getenv("PORT", "8000"))

_poll_host = "127.0.0.1" if host in ("", "0.0.0.0") else host
POLL_URL = f"http://{_poll_host}:{port}/datasensor"
POLL_INTERVAL = float(os.getenv("POLL_INTERVAL_SECONDS", "5.0"))  # detik
AUTO_POLL = os.getenv("AUTO_POLL", "true").strip().lower() not in ("0", "false", "no")

_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class SimpleHTTPRequestHandler(BaseHTTPRequestHandler):
    def send_json(self, status_code, body):
        payload = json.dumps(body).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        parsed_url = urllib.parse.urlparse(self.path)
        path = parsed_url.path

        if path == "/datasensor":
            data = show.get_data_from_db()
            is_error = isinstance(data, dict) and "error" in data
            status_code = 500 if is_error else 200
            response = {
                "data": data,
                "status": "error" if is_error else "success",
            }
            self.send_json(status_code, response)

        elif path == "/api/health":
            self.send_json(
                200,
                {
                    "status": "ok",
                    "service": "pantau-daya-rest-api",
                    "mode": "read-only",
                    "storage_backend": show.STORAGE_BACKEND,
                },
            )

        elif path == "/api/latest":
            data = show.get_latest_from_db()
            is_error = isinstance(data, dict) and "error" in data
            self.send_json(500 if is_error else 200, data)

        elif path == "/api/dashboard":
            data = show.get_dashboard_from_db()
            is_error = isinstance(data, dict) and "error" in data
            self.send_json(500 if is_error else 200, data)

        elif path == "/api/history":
            query = urllib.parse.parse_qs(parsed_url.query)
            period = query.get("period", ["day"])[0]
            if period not in ("day", "week", "month"):
                self.send_json(
                    400,
                    {"status": "error", "message": "period harus day, week, atau month"},
                )
                return
            data = show.get_history_from_db(period)
            is_error = isinstance(data, dict) and "error" in data
            self.send_json(500 if is_error else 200, data)

        else:
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"Not Found")

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def log_message(self, format, *args):
        # Sembunyikan log HTTP bawaan agar output polling di terminal rapi
        return


def poll_get_loop(stop_event: threading.Event):
    time.sleep(0.5)
    while not stop_event.is_set():
        try:
            req = urllib.request.Request(POLL_URL, method="GET")
            with _NO_PROXY_OPENER.open(req, timeout=10.0) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                parsed = json.loads(raw)
                rows = parsed.get("data", [])
                if isinstance(rows, list) and rows:
                    print(f"[AUTO GET] Total: {len(rows)} | Terbaru: {rows[0]}")
                else:
                    print(f"[AUTO GET] Respon: {parsed}")
        except Exception as e:
            print(f"[AUTO GET ERROR] {e}")

        stop_event.wait(POLL_INTERVAL)


if __name__ == "__main__":
    if show.STORAGE_BACKEND == "firestore":
        print("Memeriksa koneksi baca ke Cloud Firestore...")
        show.get_data_from_db()

    stop_event = threading.Event()
    httpd = ThreadingHTTPServer((host, port), SimpleHTTPRequestHandler)
    poller = threading.Thread(target=poll_get_loop, args=(stop_event,), daemon=True)

    try:
        if AUTO_POLL:
            print(f"Starting server on {host}:{port} (auto-GET every {POLL_INTERVAL}s)...")
            poller.start()
        else:
            print(f"Starting server on {host}:{port}...")
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping by Ctrl+C")
    finally:
        stop_event.set()
        httpd.server_close()
