"""In-memory telemetry aggregator with optional batched Cloud Firestore persistence."""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from models import ReadingIn

LOCAL_TZ = timezone(timedelta(hours=7), "WIB")
WEEKDAY_LABELS = ("Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min")
MONTH_LABELS = (
    "Jan", "Feb", "Mar", "Apr", "Mei", "Jun",
    "Jul", "Agu", "Sep", "Okt", "Nov", "Des",
)

MAX_HOURLY_BUCKETS = 48
MAX_DAILY_BUCKETS = 40
MAX_ELAPSED_HOURS = 1.0


def _normalize_timestamp(moment: datetime | None) -> datetime:
    if moment is None:
        return datetime.now(LOCAL_TZ)
    if moment.tzinfo is None:
        return moment.replace(tzinfo=LOCAL_TZ)
    return moment.astimezone(LOCAL_TZ)


def _prune_buckets(buckets: dict[str, dict[str, Any]], max_items: int) -> None:
    if len(buckets) <= max_items:
        return
    for old_key in sorted(buckets.keys())[:-max_items]:
        del buckets[old_key]


class EnergyStore:
    """Thread-safe store keeping hot telemetry in RAM and flushing batches to Firestore."""

    def __init__(
        self,
        storage_backend: str = "firestore",
        collection_prefix: str = "pantau_daya_",
        credentials_path: str | None = None,
        service_account_json: str | None = None,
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

        self._lock = threading.Lock()
        self.latest: dict[str, Any] | None = None
        self.hourly_buckets: dict[str, dict[str, Any]] = {}
        self.daily_buckets: dict[str, dict[str, Any]] = {}
        self.dirty_latest = False
        self.dirty_hours: set[str] = set()
        self.dirty_days: set[str] = set()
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

    def load_from_firestore(self) -> None:
        """Hydrate in-memory state from Firestore on startup."""
        if self._db is None:
            return

        from google.cloud.firestore_v1 import Query as FirestoreQuery

        meta_doc = (
            self._db.collection(self._collection_name("meta"))
            .document("current")
            .get()
        )
        loaded_latest: dict[str, Any] | None = None
        if meta_doc.exists:
            data = meta_doc.to_dict() or {}
            if isinstance(data.get("latest"), dict):
                loaded_latest = dict(data["latest"])

        hourly_docs = (
            self._db.collection(self._collection_name("hourly"))
            .order_by("timestamp", direction=FirestoreQuery.DESCENDING)
            .limit(MAX_HOURLY_BUCKETS)
            .stream()
        )
        loaded_hourly: dict[str, dict[str, Any]] = {}
        for doc in hourly_docs:
            data = doc.to_dict()
            if isinstance(data, dict) and "timestamp" in data:
                loaded_hourly[doc.id] = data

        daily_docs = (
            self._db.collection(self._collection_name("daily"))
            .order_by("timestamp", direction=FirestoreQuery.DESCENDING)
            .limit(MAX_DAILY_BUCKETS)
            .stream()
        )
        loaded_daily: dict[str, dict[str, Any]] = {}
        for doc in daily_docs:
            data = doc.to_dict()
            if isinstance(data, dict) and "timestamp" in data:
                loaded_daily[doc.id] = data

        with self._lock:
            self.latest = loaded_latest
            self.hourly_buckets = loaded_hourly
            self.daily_buckets = loaded_daily
            self.dirty_latest = False
            self.dirty_hours.clear()
            self.dirty_days.clear()

    def flush_to_firestore(self) -> int:
        """Write pending dirty documents to Firestore in a single batch commit."""
        if self._db is None:
            return 0

        with self._lock:
            if not self.dirty_latest and not self.dirty_hours and not self.dirty_days:
                return 0

            latest_snapshot = dict(self.latest) if self.latest is not None else None
            hour_keys = list(self.dirty_hours)
            day_keys = list(self.dirty_days)
            hourly_snapshots = {
                key: dict(self.hourly_buckets[key])
                for key in hour_keys
                if key in self.hourly_buckets
            }
            daily_snapshots = {
                key: dict(self.daily_buckets[key])
                for key in day_keys
                if key in self.daily_buckets
            }
            write_latest = self.dirty_latest and latest_snapshot is not None

        batch = self._db.batch()
        writes = 0

        if write_latest and latest_snapshot is not None:
            meta_ref = self._db.collection(self._collection_name("meta")).document("current")
            batch.set(
                meta_ref,
                {
                    "latest": latest_snapshot,
                    "updated_at": latest_snapshot["timestamp"],
                },
            )
            writes += 1

        hourly_col = self._db.collection(self._collection_name("hourly"))
        for key, payload in hourly_snapshots.items():
            batch.set(hourly_col.document(key), payload)
            writes += 1

        daily_col = self._db.collection(self._collection_name("daily"))
        for key, payload in daily_snapshots.items():
            batch.set(daily_col.document(key), payload)
            writes += 1

        if writes == 0:
            return 0

        batch.commit()

        with self._lock:
            if write_latest and self.latest == latest_snapshot:
                self.dirty_latest = False
            for key, snapshot in hourly_snapshots.items():
                if self.hourly_buckets.get(key) == snapshot:
                    self.dirty_hours.discard(key)
            for key, snapshot in daily_snapshots.items():
                if self.daily_buckets.get(key) == snapshot:
                    self.dirty_days.discard(key)

        return writes

    def ingest(self, reading: ReadingIn) -> tuple[dict[str, Any], bool]:
        """Process a reading, update aggregates, and return (latest_measurement, is_first_reading)."""
        ts = _normalize_timestamp(reading.timestamp)
        power_kw = (
            round(float(reading.power_kw), 3)
            if reading.power_kw is not None
            else round(
                (float(reading.voltage_v) * float(reading.current_a) * float(reading.power_factor))
                / 1000.0,
                3,
            )
        )

        with self._lock:
            is_first_reading = self.latest is None
            if self.latest is not None:
                prev_ts = _normalize_timestamp(datetime.fromisoformat(str(self.latest["timestamp"])))
                elapsed_hours = max(
                    0.0,
                    min((ts - prev_ts).total_seconds() / 3600.0, MAX_ELAPSED_HOURS),
                )
                prev_energy = float(self.latest["energy_kwh"])
                if reading.energy_kwh is not None:
                    incoming_energy = float(reading.energy_kwh)
                    if incoming_energy >= prev_energy:
                        interval_kwh = incoming_energy - prev_energy
                    else:
                        interval_kwh = power_kw * elapsed_hours
                    meter_kwh = round(incoming_energy, 3)
                else:
                    interval_kwh = power_kw * elapsed_hours
                    meter_kwh = round(prev_energy + interval_kwh, 3)
            else:
                interval_kwh = 0.0
                meter_kwh = round(float(reading.energy_kwh or 0.0), 3)

            hour_start = ts.replace(minute=0, second=0, microsecond=0)
            hour_key = hour_start.strftime("%Y-%m-%dT%H")
            date_key = ts.date().isoformat()
            month_key = ts.strftime("%Y-%m")

            hour_bucket = self.hourly_buckets.get(hour_key)
            if hour_bucket is None:
                hour_bucket = {
                    "timestamp": hour_start.isoformat(),
                    "date_key": date_key,
                    "label": hour_start.strftime("%H:%M"),
                    "consumption_kwh": 0.0,
                    "power_sum": 0.0,
                    "sample_count": 0,
                    "power_kw": 0.0,
                }
                self.hourly_buckets[hour_key] = hour_bucket

            hour_bucket["consumption_kwh"] = round(
                float(hour_bucket["consumption_kwh"]) + interval_kwh, 3
            )
            hour_bucket["power_sum"] = float(hour_bucket["power_sum"]) + power_kw
            hour_bucket["sample_count"] = int(hour_bucket["sample_count"]) + 1
            hour_bucket["power_kw"] = round(
                float(hour_bucket["power_sum"]) / int(hour_bucket["sample_count"]), 3
            )
            self.dirty_hours.add(hour_key)
            _prune_buckets(self.hourly_buckets, MAX_HOURLY_BUCKETS)

            day_start = ts.replace(hour=0, minute=0, second=0, microsecond=0)
            day_bucket = self.daily_buckets.get(date_key)
            if day_bucket is None:
                day_bucket = {
                    "timestamp": day_start.isoformat(),
                    "date_key": date_key,
                    "month_key": month_key,
                    "month_label": f"{ts.day:02d} {MONTH_LABELS[ts.month - 1]}",
                    "weekday_label": WEEKDAY_LABELS[ts.weekday()],
                    "consumption_kwh": 0.0,
                    "power_sum": 0.0,
                    "sample_count": 0,
                    "power_kw": 0.0,
                }
                self.daily_buckets[date_key] = day_bucket

            day_bucket["consumption_kwh"] = round(
                float(day_bucket["consumption_kwh"]) + interval_kwh, 3
            )
            day_bucket["power_sum"] = float(day_bucket["power_sum"]) + power_kw
            day_bucket["sample_count"] = int(day_bucket["sample_count"]) + 1
            day_bucket["power_kw"] = round(
                float(day_bucket["power_sum"]) / int(day_bucket["sample_count"]), 3
            )
            self.dirty_days.add(date_key)
            _prune_buckets(self.daily_buckets, MAX_DAILY_BUCKETS)

            measurement = {
                "timestamp": ts.isoformat(),
                "voltage_v": round(float(reading.voltage_v), 1),
                "current_a": round(float(reading.current_a), 2),
                "power_kw": power_kw,
                "energy_kwh": meter_kwh,
                "power_factor": round(float(reading.power_factor), 3),
            }
            self.latest = measurement
            self.dirty_latest = True
            return dict(measurement), is_first_reading

    def get_latest(self) -> dict[str, Any]:
        with self._lock:
            latest = dict(self.latest) if self.latest is not None else None
        return {
            "latest": latest,
            "updated_at": latest["timestamp"] if latest is not None else None,
        }

    def _build_series_locked(
        self, period: Literal["day", "week", "month"]
    ) -> list[dict[str, Any]]:
        if period == "day":
            keys = sorted(self.hourly_buckets.keys())[-24:]
            return [
                {
                    "timestamp": str(self.hourly_buckets[key]["timestamp"]),
                    "label": str(self.hourly_buckets[key]["label"]),
                    "consumption_kwh": round(
                        float(self.hourly_buckets[key]["consumption_kwh"]), 3
                    ),
                    "power_kw": round(float(self.hourly_buckets[key]["power_kw"]), 3),
                }
                for key in keys
            ]

        limit = 7 if period == "week" else 30
        label_field = "weekday_label" if period == "week" else "month_label"
        keys = sorted(self.daily_buckets.keys())[-limit:]
        return [
            {
                "timestamp": str(self.daily_buckets[key]["timestamp"]),
                "label": str(self.daily_buckets[key][label_field]),
                "consumption_kwh": round(
                    float(self.daily_buckets[key]["consumption_kwh"]), 3
                ),
                "power_kw": round(float(self.daily_buckets[key]["power_kw"]), 3),
            }
            for key in keys
        ]

    def get_series(self, period: Literal["day", "week", "month"]) -> list[dict[str, Any]]:
        with self._lock:
            return self._build_series_locked(period)

    def get_dashboard(self) -> dict[str, Any]:
        now = datetime.now(LOCAL_TZ)
        today_key = now.date().isoformat()
        month_key = now.strftime("%Y-%m")

        with self._lock:
            latest = dict(self.latest) if self.latest is not None else None
            today_bucket = self.daily_buckets.get(today_key)
            today_kwh = (
                round(float(today_bucket["consumption_kwh"]), 2)
                if today_bucket is not None
                else 0.0
            )
            month_kwh = round(
                sum(
                    float(bucket["consumption_kwh"])
                    for bucket in self.daily_buckets.values()
                    if bucket.get("month_key") == month_key
                ),
                2,
            )
            today_hours = [
                bucket
                for bucket in self.hourly_buckets.values()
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
