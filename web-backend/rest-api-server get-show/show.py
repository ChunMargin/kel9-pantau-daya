from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import threading
import time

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

# Konfigurasi database (Cloud Firestore)
STORAGE_BACKEND = os.getenv("STORAGE_BACKEND", "firestore").strip().lower()
COLLECTION_PREFIX = os.getenv("FIRESTORE_COLLECTION_PREFIX", "pantau_daya_")
CREDENTIALS_PATH = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "./serviceAccountKey.json")
SERVICE_ACCOUNT_JSON = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON", "")
LATEST_CACHE_TTL_SECONDS = max(0.0, float(os.getenv("LATEST_CACHE_TTL_SECONDS", "2")))
HISTORY_CACHE_TTL_SECONDS = max(0.0, float(os.getenv("HISTORY_CACHE_TTL_SECONDS", "15")))

LOCAL_TZ = timezone(timedelta(hours=7), "WIB")
WEEKDAY_LABELS = ("Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min")
MONTH_LABELS = (
    "Jan", "Feb", "Mar", "Apr", "Mei", "Jun",
    "Jul", "Agu", "Sep", "Okt", "Nov", "Des",
)
MAX_HOURLY_BUCKETS = 48
MAX_DAILY_BUCKETS = 40

# Cache pembacaan di RAM agar hemat kuota baca Cloud Firestore
_lock = threading.Lock()
_db_client = None
_latest_cache = None
_latest_fetched_at = 0.0
_hourly_cache = {}
_daily_cache = {}
_history_fetched_at = 0.0


def create_connection():
    """Membuka atau mengembalikan koneksi client Cloud Firestore."""
    global _db_client

    if STORAGE_BACKEND == "memory":
        return None
    if STORAGE_BACKEND != "firestore":
        raise ValueError(
            f"STORAGE_BACKEND tidak dikenal: '{STORAGE_BACKEND}'. Gunakan 'firestore' atau 'memory'."
        )

    with _lock:
        if _db_client is not None:
            return _db_client

        import firebase_admin
        from firebase_admin import credentials, firestore

        if not firebase_admin._apps:
            if SERVICE_ACCOUNT_JSON and SERVICE_ACCOUNT_JSON.strip():
                info = json.loads(SERVICE_ACCOUNT_JSON)
                cred = credentials.Certificate(info)
                firebase_admin.initialize_app(cred)
            else:
                raw_path = CREDENTIALS_PATH.strip() or "./serviceAccountKey.json"
                resolved_path = Path(raw_path)
                if not resolved_path.is_absolute():
                    resolved_path = BASE_DIR / resolved_path
                if not resolved_path.is_file():
                    raise FileNotFoundError(
                        f"File kunci Firebase tidak ditemukan di '{resolved_path}'."
                    )
                cred = credentials.Certificate(str(resolved_path))
                firebase_admin.initialize_app(cred)

        _db_client = firestore.client()
        return _db_client


def _collection_name(suffix):
    return f"{COLLECTION_PREFIX}{suffix}"


def _to_local_datetime(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
    else:
        return None

    if dt.tzinfo is None:
        return dt.replace(tzinfo=LOCAL_TZ)
    return dt.astimezone(LOCAL_TZ)


def _format_timestamp(value):
    dt = _to_local_datetime(value)
    return dt.isoformat() if dt is not None else None


def _normalize_measurement(raw):
    if not isinstance(raw, dict):
        return None
    timestamp = _format_timestamp(raw.get("timestamp"))
    if timestamp is None:
        return None
    try:
        return {
            "timestamp": timestamp,
            "voltage_v": round(float(raw["voltage_v"]), 1),
            "current_a": round(float(raw["current_a"]), 2),
            "power_kw": round(float(raw["power_kw"]), 3),
            "energy_kwh": round(float(raw["energy_kwh"]), 3),
            "power_factor": round(float(raw["power_factor"]), 3),
        }
    except (KeyError, TypeError, ValueError):
        return None


def _normalize_bucket(raw, doc_id):
    if not isinstance(raw, dict):
        return None
    dt = _to_local_datetime(raw.get("timestamp"))
    if dt is None:
        return None
    try:
        consumption_kwh = round(float(raw.get("consumption_kwh", 0.0)), 3)
        power_kw = round(float(raw.get("power_kw", 0.0)), 3)
    except (TypeError, ValueError):
        return None

    date_key = str(raw.get("date_key") or dt.date().isoformat())
    month_key = str(raw.get("month_key") or dt.strftime("%Y-%m"))
    return {
        "id": doc_id,
        "timestamp": dt.isoformat(),
        "date_key": date_key,
        "month_key": month_key,
        "label": str(raw.get("label") or dt.strftime("%H:%M")),
        "weekday_label": str(raw.get("weekday_label") or WEEKDAY_LABELS[dt.weekday()]),
        "month_label": str(raw.get("month_label") or f"{dt.day:02d} {MONTH_LABELS[dt.month - 1]}"),
        "consumption_kwh": consumption_kwh,
        "power_kw": power_kw,
    }


def _fetch_latest_cached(db):
    global _latest_cache, _latest_fetched_at

    if db is None:
        with _lock:
            return dict(_latest_cache) if _latest_cache is not None else None

    now_mono = time.monotonic()
    with _lock:
        if _latest_fetched_at > 0.0 and (now_mono - _latest_fetched_at) < LATEST_CACHE_TTL_SECONDS:
            return dict(_latest_cache) if _latest_cache is not None else None

    meta_doc = db.collection(_collection_name("meta")).document("current").get()
    normalized = None
    if meta_doc.exists:
        data = meta_doc.to_dict() or {}
        raw_latest = data.get("latest") if isinstance(data.get("latest"), dict) else data
        normalized = _normalize_measurement(raw_latest)

    fetched_at = time.monotonic()
    with _lock:
        _latest_cache = normalized
        _latest_fetched_at = fetched_at
        return dict(normalized) if normalized is not None else None


def _fetch_history_cached(db):
    global _hourly_cache, _daily_cache, _history_fetched_at

    if db is None:
        return

    now_mono = time.monotonic()
    with _lock:
        if _history_fetched_at > 0.0 and (now_mono - _history_fetched_at) < HISTORY_CACHE_TTL_SECONDS:
            return

    from google.cloud.firestore_v1 import Query as FirestoreQuery

    hourly_docs = (
        db.collection(_collection_name("hourly"))
        .order_by("timestamp", direction=FirestoreQuery.DESCENDING)
        .limit(MAX_HOURLY_BUCKETS)
        .stream()
    )
    loaded_hourly = {}
    for doc in hourly_docs:
        normalized = _normalize_bucket(doc.to_dict(), doc.id)
        if normalized is not None:
            loaded_hourly[doc.id] = normalized

    daily_docs = (
        db.collection(_collection_name("daily"))
        .order_by("timestamp", direction=FirestoreQuery.DESCENDING)
        .limit(MAX_DAILY_BUCKETS)
        .stream()
    )
    loaded_daily = {}
    for doc in daily_docs:
        normalized = _normalize_bucket(doc.to_dict(), doc.id)
        if normalized is not None:
            loaded_daily[doc.id] = normalized

    fetched_at = time.monotonic()
    with _lock:
        _hourly_cache = loaded_hourly
        _daily_cache = loaded_daily
        _history_fetched_at = fetched_at


def _build_series_locked(period):
    if period == "day":
        items = sorted(_hourly_cache.values(), key=lambda b: str(b["timestamp"]))[-24:]
        return [
            {
                "timestamp": str(bucket["timestamp"]),
                "label": str(bucket["label"]),
                "consumption_kwh": float(bucket["consumption_kwh"]),
                "power_kw": float(bucket["power_kw"]),
            }
            for bucket in items
        ]

    limit = 7 if period == "week" else 30
    label_field = "weekday_label" if period == "week" else "month_label"
    items = sorted(_daily_cache.values(), key=lambda b: str(b["timestamp"]))[-limit:]
    return [
        {
            "timestamp": str(bucket["timestamp"]),
            "label": str(bucket[label_field]),
            "consumption_kwh": float(bucket["consumption_kwh"]),
            "power_kw": float(bucket["power_kw"]),
        }
        for bucket in items
    ]


def get_data_from_db():
    """Mengambil data sensor terbaru dari database (format list untuk /datasensor)."""
    try:
        db = create_connection()
        latest = _fetch_latest_cached(db)
        if latest is None:
            return []
        return [latest]
    except Exception as err:
        return {"error": str(err)}


def get_latest_from_db():
    """Mengambil pembacaan listrik terbaru untuk endpoint /api/latest."""
    try:
        db = create_connection()
        latest = _fetch_latest_cached(db)
        return {
            "latest": latest,
            "updated_at": latest["timestamp"] if latest is not None else None,
        }
    except Exception as err:
        return {"error": str(err)}


def get_history_from_db(period="day"):
    """Mengambil data grafik historis berdasarkan periode (day, week, month)."""
    try:
        db = create_connection()
        _fetch_history_cached(db)
        with _lock:
            points = _build_series_locked(period)
        return {
            "period": period,
            "points": points,
            "total_kwh": round(sum(float(point["consumption_kwh"]) for point in points), 2),
        }
    except Exception as err:
        return {"error": str(err)}


def get_dashboard_from_db():
    """Mengambil payload lengkap dashboard (terbaru, ringkasan, dan grafik)."""
    try:
        db = create_connection()
        latest = _fetch_latest_cached(db)
        _fetch_history_cached(db)

        now = datetime.now(LOCAL_TZ)
        today_key = now.date().isoformat()
        month_key = now.strftime("%Y-%m")

        with _lock:
            today_bucket = next(
                (b for b in _daily_cache.values() if b.get("date_key") == today_key),
                None,
            )
            today_kwh = (
                round(float(today_bucket["consumption_kwh"]), 2)
                if today_bucket is not None
                else 0.0
            )
            month_kwh = round(
                sum(
                    float(b["consumption_kwh"])
                    for b in _daily_cache.values()
                    if b.get("month_key") == month_key
                ),
                2,
            )
            today_hours = [
                b for b in _hourly_cache.values() if b.get("date_key") == today_key
            ]
            peak_hour = None
            if today_hours:
                peak_bucket = max(
                    today_hours,
                    key=lambda b: float(b["consumption_kwh"]),
                )
                peak_hour = {
                    "label": str(peak_bucket["label"]),
                    "consumption_kwh": round(float(peak_bucket["consumption_kwh"]), 2),
                }

            series = {
                "day": _build_series_locked("day"),
                "week": _build_series_locked("week"),
                "month": _build_series_locked("month"),
            }

        return {
            "generated_at": now.isoformat(),
            "latest": latest,
            "summary": {
                "today_kwh": today_kwh,
                "month_kwh": month_kwh,
                "peak_hour": peak_hour,
            },
            "series": series,
        }
    except Exception as err:
        return {"error": str(err)}
