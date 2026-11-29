"""Read-only Cloud Firestore query adapter with short TTL caching for Bagian B."""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

LOCAL_TZ = timezone(timedelta(hours=7), "WIB")
WEEKDAY_LABELS = ("Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min")
MONTH_LABELS = (
    "Jan", "Feb", "Mar", "Apr", "Mei", "Jun",
    "Jul", "Agu", "Sep", "Okt", "Nov", "Des",
)

MAX_HOURLY_BUCKETS = 48
MAX_DAILY_BUCKETS = 40


def _to_local_datetime(value: Any) -> datetime | None:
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


def _format_timestamp(value: Any) -> str | None:
    dt = _to_local_datetime(value)
    return dt.isoformat() if dt is not None else None


def _normalize_measurement(raw: dict[str, Any] | None) -> dict[str, Any] | None:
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


def _normalize_bucket(raw: dict[str, Any] | None, doc_id: str) -> dict[str, Any] | None:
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


class FirestoreEnergyReader:
    """Thread-safe read-only adapter querying Cloud Firestore with short TTL caches."""

    def __init__(
        self,
        storage_backend: str = "firestore",
        collection_prefix: str = "pantau_daya_",
        credentials_path: str | None = None,
        service_account_json: str | None = None,
        latest_cache_ttl_seconds: float = 2.0,
        history_cache_ttl_seconds: float = 15.0,
    ) -> None:
        backend = storage_backend.strip().lower()
        if backend not in ("firestore", "memory"):
            raise ValueError(
                f"STORAGE_BACKEND tidak dikenal: '{storage_backend}'. "
                "Gunakan 'firestore' atau 'memory'."
            )

        self.storage_backend = backend
        self.collection_prefix = collection_prefix
        self.credentials_path = credentials_path
        self.service_account_json = service_account_json
        self.latest_cache_ttl_seconds = max(0.0, float(latest_cache_ttl_seconds))
        self.history_cache_ttl_seconds = max(0.0, float(history_cache_ttl_seconds))

        self._lock = threading.Lock()
        self._latest_cache: dict[str, Any] | None = None
        self._latest_fetched_at = 0.0
        self._hourly_cache: dict[str, dict[str, Any]] = {}
        self._daily_cache: dict[str, dict[str, Any]] = {}
        self._history_fetched_at = 0.0
        self._db: Any = None

        if self.storage_backend == "firestore":
            self._db = self._init_firestore()

    def _init_firestore(self) -> Any:
        try:
            import firebase_admin
            from firebase_admin import credentials, firestore
        except ImportError as exc:
            raise RuntimeError(
                "Library 'firebase-admin' belum terpasang di venv. "
                "Jalankan 'pip install -r requirements.txt' atau ubah STORAGE_BACKEND=memory di .env untuk testing lokal."
            ) from exc

        if not firebase_admin._apps:
            if self.service_account_json and self.service_account_json.strip():
                try:
                    info = json.loads(self.service_account_json)
                except json.JSONDecodeError as exc:
                    raise RuntimeError(
                        "FIREBASE_SERVICE_ACCOUNT_JSON tidak valid (bukan format JSON yang benar)."
                    ) from exc
                cred = credentials.Certificate(info)
                firebase_admin.initialize_app(cred)
            else:
                raw_path = (
                    self.credentials_path
                    or os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
                    or "./serviceAccountKey.json"
                )
                resolved_path = Path(raw_path)
                if not resolved_path.is_absolute():
                    resolved_path = Path(__file__).resolve().parent / resolved_path
                if not resolved_path.is_file():
                    raise RuntimeError(
                        f"File kunci Firebase tidak ditemukan di '{resolved_path}'. "
                        "Unduh Service Account JSON dari Firebase Console -> Project Settings -> Service Accounts, "
                        "simpan sebagai 'serviceAccountKey.json', atau ubah STORAGE_BACKEND=memory di .env untuk uji coba."
                    )
                cred = credentials.Certificate(str(resolved_path))
                firebase_admin.initialize_app(cred)

        return firestore.client()

    def _collection_name(self, suffix: str) -> str:
        return f"{self.collection_prefix}{suffix}"

    def _refresh_latest_if_needed(self) -> dict[str, Any] | None:
        if self._db is None:
            with self._lock:
                return dict(self._latest_cache) if self._latest_cache is not None else None

        now_mono = time.monotonic()
        with self._lock:
            if (
                self._latest_fetched_at > 0.0
                and (now_mono - self._latest_fetched_at) < self.latest_cache_ttl_seconds
            ):
                return dict(self._latest_cache) if self._latest_cache is not None else None

        meta_doc = (
            self._db.collection(self._collection_name("meta"))
            .document("current")
            .get()
        )
        normalized: dict[str, Any] | None = None
        if meta_doc.exists:
            data = meta_doc.to_dict() or {}
            raw_latest = data.get("latest") if isinstance(data.get("latest"), dict) else data
            normalized = _normalize_measurement(raw_latest)

        fetched_at = time.monotonic()
        with self._lock:
            self._latest_cache = normalized
            self._latest_fetched_at = fetched_at
            return dict(normalized) if normalized is not None else None

    def _refresh_history_if_needed(self) -> None:
        if self._db is None:
            return

        now_mono = time.monotonic()
        with self._lock:
            if (
                self._history_fetched_at > 0.0
                and (now_mono - self._history_fetched_at) < self.history_cache_ttl_seconds
            ):
                return

        from google.cloud.firestore_v1 import Query as FirestoreQuery

        hourly_docs = (
            self._db.collection(self._collection_name("hourly"))
            .order_by("timestamp", direction=FirestoreQuery.DESCENDING)
            .limit(MAX_HOURLY_BUCKETS)
            .stream()
        )
        loaded_hourly: dict[str, dict[str, Any]] = {}
        for doc in hourly_docs:
            normalized = _normalize_bucket(doc.to_dict(), doc.id)
            if normalized is not None:
                loaded_hourly[doc.id] = normalized

        daily_docs = (
            self._db.collection(self._collection_name("daily"))
            .order_by("timestamp", direction=FirestoreQuery.DESCENDING)
            .limit(MAX_DAILY_BUCKETS)
            .stream()
        )
        loaded_daily: dict[str, dict[str, Any]] = {}
        for doc in daily_docs:
            normalized = _normalize_bucket(doc.to_dict(), doc.id)
            if normalized is not None:
                loaded_daily[doc.id] = normalized

        fetched_at = time.monotonic()
        with self._lock:
            self._hourly_cache = loaded_hourly
            self._daily_cache = loaded_daily
            self._history_fetched_at = fetched_at

    def get_latest(self) -> dict[str, Any]:
        latest = self._refresh_latest_if_needed()
        return {
            "latest": latest,
            "updated_at": latest["timestamp"] if latest is not None else None,
        }

    def _build_series_locked(
        self, period: Literal["day", "week", "month"]
    ) -> list[dict[str, Any]]:
        if period == "day":
            items = sorted(
                self._hourly_cache.values(),
                key=lambda bucket: str(bucket["timestamp"]),
            )[-24:]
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
        items = sorted(
            self._daily_cache.values(),
            key=lambda bucket: str(bucket["timestamp"]),
        )[-limit:]
        return [
            {
                "timestamp": str(bucket["timestamp"]),
                "label": str(bucket[label_field]),
                "consumption_kwh": float(bucket["consumption_kwh"]),
                "power_kw": float(bucket["power_kw"]),
            }
            for bucket in items
        ]

    def get_series(self, period: Literal["day", "week", "month"]) -> list[dict[str, Any]]:
        self._refresh_history_if_needed()
        with self._lock:
            return self._build_series_locked(period)

    def get_dashboard(self) -> dict[str, Any]:
        latest = self._refresh_latest_if_needed()
        self._refresh_history_if_needed()

        now = datetime.now(LOCAL_TZ)
        today_key = now.date().isoformat()
        month_key = now.strftime("%Y-%m")

        with self._lock:
            today_bucket = next(
                (
                    bucket
                    for bucket in self._daily_cache.values()
                    if bucket.get("date_key") == today_key
                ),
                None,
            )
            today_kwh = (
                round(float(today_bucket["consumption_kwh"]), 2)
                if today_bucket is not None
                else 0.0
            )
            month_kwh = round(
                sum(
                    float(bucket["consumption_kwh"])
                    for bucket in self._daily_cache.values()
                    if bucket.get("month_key") == month_key
                ),
                2,
            )
            today_hours = [
                bucket
                for bucket in self._hourly_cache.values()
                if bucket.get("date_key") == today_key
            ]
            peak_hour = None
            if today_hours:
                peak_bucket = max(
                    today_hours,
                    key=lambda bucket: float(bucket["consumption_kwh"]),
                )
                peak_hour = {
                    "label": str(peak_bucket["label"]),
                    "consumption_kwh": round(float(peak_bucket["consumption_kwh"]), 2),
                }

            series = {
                "day": self._build_series_locked("day"),
                "week": self._build_series_locked("week"),
                "month": self._build_series_locked("month"),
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
