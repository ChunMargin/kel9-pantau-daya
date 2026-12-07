import json
import os
from pathlib import Path
import urllib.parse
import urllib.request

BASE_DIR = Path(__file__).resolve().parent


def _load_env_file(env_path):
    """Membaca file .env (jika ada) menggunakan Python bawaan tanpa library dotenv."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env_file(BASE_DIR / ".env")

# Konfigurasi alamat REST API GET Server
REST_API_BASE_URL = os.getenv("REST_API_BASE_URL", "http://127.0.0.1:8000").rstrip("/")

_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_DEFAULT_OPENER = urllib.request.build_opener()


def _is_local_url(url):
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return host in ("127.0.0.1", "localhost", "::1")


def get_json_from_rest_api(path, timeout=15.0):
    """Mengambil data JSON dari server_api_GET.py melalui HTTP GET bawaan Python."""
    url = f"{REST_API_BASE_URL}{path}"
    request = urllib.request.Request(url, method="GET")
    opener = _NO_PROXY_OPENER if _is_local_url(url) else _DEFAULT_OPENER
    with opener.open(request, timeout=timeout) as response:
        raw = response.read().decode("utf-8")
        data = json.loads(raw)
        return data if isinstance(data, dict) else {"data": data}


def check_rest_api_health():
    """Mengecek apakah server_api_GET.py aktif tanpa memicu pembacaan Firestore."""
    try:
        data = get_json_from_rest_api("/api/health", timeout=4.0)
        return data.get("status") == "ok"
    except Exception:
        return False


def get_latest_data():
    """Mengambil data pengukuran terbaru dari /api/latest."""
    data = get_json_from_rest_api("/api/latest")
    latest = data.get("latest")
    return latest if isinstance(latest, dict) else None


def get_dashboard_data():
    """Mengambil payload lengkap dashboard dari /api/dashboard."""
    return get_json_from_rest_api("/api/dashboard")


def get_history_data(period="day"):
    """Mengambil data grafik historis dari /api/history."""
    return get_json_from_rest_api(f"/api/history?period={period}")


def get_datasensor():
    """Mengambil data dari /datasensor."""
    return get_json_from_rest_api("/datasensor")
