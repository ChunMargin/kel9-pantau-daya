"""Simulator Bagian A: generate telemetri satu fasa dan kirim ke Cloud Firestore."""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

LOCAL_TZ = timezone(timedelta(hours=7), "WIB")
WEEKDAY_LABELS = ("Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min")
MONTH_LABELS = (
    "Jan", "Feb", "Mar", "Apr", "Mei", "Jun",
    "Jul", "Agu", "Sep", "Okt", "Nov", "Des",
)

MAX_HOURLY_BUCKETS = 48
MAX_DAILY_BUCKETS = 40
MAX_BATCH_OPS = 400
MAX_BACKFILL_DAYS = 35
MAX_ELAPSED_HOURS = 1.0
BASE_DIR = Path(__file__).resolve().parent


@dataclass
class AggregateBucket:
    """In-memory accumulator for hourly or daily energy aggregation."""

    doc_id: str
    timestamp: str
    date_key: str
    month_key: str
    label: str
    weekday_label: str
    month_label: str
    consumption_kwh_raw: float = 0.0
    power_sum: float = 0.0
    sample_count: int = 0

    def add_sample(self, interval_kwh: float, power_kw: float) -> None:
        self.consumption_kwh_raw += max(0.0, interval_kwh)
        self.power_sum += power_kw
        self.sample_count += 1

    def avg_power_kw(self) -> float:
        if self.sample_count <= 0:
            return 0.0
        return round(self.power_sum / self.sample_count, 3)

    def to_hourly_doc(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "date_key": self.date_key,
            "label": self.label,
            "consumption_kwh": round(self.consumption_kwh_raw, 3),
            "power_kw": self.avg_power_kw(),
            "power_sum": round(self.power_sum, 6),
            "sample_count": self.sample_count,
        }

    def to_daily_doc(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "date_key": self.date_key,
            "month_key": self.month_key,
            "weekday_label": self.weekday_label,
            "month_label": self.month_label,
            "consumption_kwh": round(self.consumption_kwh_raw, 3),
            "power_kw": self.avg_power_kw(),
            "power_sum": round(self.power_sum, 6),
            "sample_count": self.sample_count,
        }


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
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None

    if dt.tzinfo is None:
        return dt.replace(tzinfo=LOCAL_TZ)
    return dt.astimezone(LOCAL_TZ)


def _format_iso_seconds(dt: datetime) -> str:
    return dt.astimezone(LOCAL_TZ).isoformat(timespec="seconds")


def _new_hourly_bucket(hour_start: datetime) -> AggregateBucket:
    hour_local = hour_start.astimezone(LOCAL_TZ).replace(minute=0, second=0, microsecond=0)
    return AggregateBucket(
        doc_id=hour_local.strftime("%Y-%m-%dT%H"),
        timestamp=_format_iso_seconds(hour_local),
        date_key=hour_local.date().isoformat(),
        month_key=hour_local.strftime("%Y-%m"),
        label=hour_local.strftime("%H:%M"),
        weekday_label=WEEKDAY_LABELS[hour_local.weekday()],
        month_label=f"{hour_local.day:02d} {MONTH_LABELS[hour_local.month - 1]}",
    )


def _new_daily_bucket(day_start: datetime) -> AggregateBucket:
    day_local = day_start.astimezone(LOCAL_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    return AggregateBucket(
        doc_id=day_local.date().isoformat(),
        timestamp=_format_iso_seconds(day_local),
        date_key=day_local.date().isoformat(),
        month_key=day_local.strftime("%Y-%m"),
        label=f"{day_local.day:02d} {MONTH_LABELS[day_local.month - 1]}",
        weekday_label=WEEKDAY_LABELS[day_local.weekday()],
        month_label=f"{day_local.day:02d} {MONTH_LABELS[day_local.month - 1]}",
    )


def _bucket_from_firestore(raw: dict[str, Any], doc_id: str, is_daily: bool) -> AggregateBucket | None:
    dt = _to_local_datetime(raw.get("timestamp"))
    if dt is None:
        return None
    bucket = _new_daily_bucket(dt) if is_daily else _new_hourly_bucket(dt)
    bucket.doc_id = doc_id
    try:
        consumption_kwh = float(raw.get("consumption_kwh", 0.0))
        power_kw = float(raw.get("power_kw", 0.0))
        sample_count = int(raw.get("sample_count") or 1)
        power_sum = float(
            raw["power_sum"] if raw.get("power_sum") is not None else power_kw * sample_count
        )
    except (TypeError, ValueError):
        return None

    bucket.consumption_kwh_raw = max(0.0, consumption_kwh)
    bucket.sample_count = max(1, sample_count)
    bucket.power_sum = max(0.0, power_sum)
    return bucket


def _prune_bucket_map(buckets: dict[str, AggregateBucket], max_items: int) -> None:
    if len(buckets) <= max_items:
        return
    for old_key in sorted(buckets.keys())[:-max_items]:
        del buckets[old_key]


def _target_profile(moment: datetime) -> tuple[float, float, float]:
    """Return baseline (power_kw, voltage_v, power_factor) for a timestamp in WIB."""
    hour = moment.hour + moment.minute / 60.0 + moment.second / 3600.0
    morning_peak = math.exp(-((hour - 9.0) / 2.7) ** 2)
    afternoon_peak = math.exp(-((hour - 14.5) / 3.1) ** 2)
    evening_peak = math.exp(-((hour - 20.0) / 2.5) ** 2)
    load_profile = (
        0.18
        + 0.27 * morning_peak
        + 0.42 * afternoon_peak
        + 0.20 * evening_peak
    )
    power_kw = 0.42 + load_profile * 2.75
    voltage_v = 222.0 + 2.2 * math.sin(hour / 24.0 * math.tau)
    power_factor = min(0.99, max(0.88, 0.94 + load_profile * 0.035))
    return power_kw, voltage_v, power_factor


def measure_values(
    moment: datetime,
    rng: random.Random,
    prev_state: dict[str, float] | None = None,
) -> dict[str, float]:
    """Return a plausible single-phase electrical reading, smoothed if prev_state is given."""
    target_power, target_voltage, target_pf = _target_profile(moment)

    if prev_state is None:
        power_kw = max(0.25, target_power + rng.gauss(0, 0.11))
        voltage_v = max(205.0, min(238.0, target_voltage + rng.gauss(0, 1.1)))
        power_factor = min(0.99, max(0.88, target_pf + rng.gauss(0, 0.012)))
    else:
        power_kw = max(
            0.25,
            prev_state["power_kw"] + 0.30 * (target_power - prev_state["power_kw"]) + rng.gauss(0, 0.055),
        )
        voltage_v = max(
            205.0,
            min(
                238.0,
                prev_state["voltage_v"] + 0.35 * (target_voltage - prev_state["voltage_v"]) + rng.gauss(0, 0.45),
            ),
        )
        power_factor = min(
            0.99,
            max(
                0.88,
                prev_state["power_factor"]
                + 0.35 * (target_pf - prev_state["power_factor"])
                + rng.gauss(0, 0.004),
            ),
        )

    current_a = (power_kw * 1000.0) / (voltage_v * power_factor)
    return {
        "voltage_v": round(voltage_v, 1),
        "current_a": round(current_a, 2),
        "power_kw": round(power_kw, 3),
        "power_factor": round(power_factor, 3),
    }


def _resolve_credential_source(cli_credentials: str | None) -> tuple[str, Any]:
    """Locate Firebase Admin credentials in priority order and return (description, source)."""
    if cli_credentials and cli_credentials.strip():
        candidate = Path(cli_credentials.strip())
        if not candidate.is_absolute():
            candidate = BASE_DIR / candidate
        if not candidate.is_file():
            raise RuntimeError(
                f"File kunci Firebase dari --credentials tidak ditemukan di '{candidate}'."
            )
        return f"argumen --credentials ({candidate})", str(candidate)

    env_json = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON", "").strip()
    if env_json:
        try:
            info = json.loads(env_json)
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                "Environment variable FIREBASE_SERVICE_ACCOUNT_JSON bukan format JSON yang valid."
            ) from exc
        return "environment FIREBASE_SERVICE_ACCOUNT_JSON", info

    env_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
    if env_path:
        candidate = Path(env_path)
        if not candidate.is_absolute():
            candidate = BASE_DIR / candidate
        if candidate.is_file():
            return f"GOOGLE_APPLICATION_CREDENTIALS ({candidate})", str(candidate)

    local_key = BASE_DIR / "serviceAccountKey.json"
    if local_key.is_file():
        return f"file lokal ({local_key})", str(local_key)

    for folder_name in ("rest-api-server get-show", "rest-api-server"):
        backend_key = BASE_DIR.parents[1] / "web-backend" / folder_name / "serviceAccountKey.json"
        if backend_key.is_file():
            return f"web-backend fallback ({backend_key})", str(backend_key)

    default_backend_key = BASE_DIR.parents[1] / "web-backend" / "rest-api-server get-show" / "serviceAccountKey.json"
    raise RuntimeError(
        "File kunci Firebase 'serviceAccountKey.json' tidak ditemukan. "
        f"Salin kunci Service Account dari Firebase Console ke '{local_key}' "
        f"atau pastikan '{default_backend_key}' tersedia, atau atur --credentials / GOOGLE_APPLICATION_CREDENTIALS."
    )


def init_firestore(cli_credentials: str | None) -> Any:
    """Initialize Firebase Admin SDK and return a Firestore client."""
    try:
        import firebase_admin
        from firebase_admin import credentials, firestore
    except ImportError as exc:
        raise RuntimeError(
            "Library 'firebase-admin' belum terpasang. Jalankan 'pip install -r requirements.txt' di .venv terlebih dahulu."
        ) from exc

    source_label, source_value = _resolve_credential_source(cli_credentials)
    print(f"[Auth] Menggunakan kredensial Firebase dari: {source_label}")

    if not firebase_admin._apps:
        cred = credentials.Certificate(source_value)
        firebase_admin.initialize_app(cred)

    return firestore.client()


def commit_batch_operations(db: Any, operations: list[tuple[Any, dict[str, Any]]]) -> int:
    """Commit Firestore set operations in chunks of at most MAX_BATCH_OPS."""
    if not operations:
        return 0

    total = 0
    for idx in range(0, len(operations), MAX_BATCH_OPS):
        chunk = operations[idx : idx + MAX_BATCH_OPS]
        batch = db.batch()
        for doc_ref, payload in chunk:
            batch.set(doc_ref, payload)
        batch.commit()
        total += len(chunk)
    return total


class FirestoreTelemetrySimulator:
    """Simulates single-phase energy readings and writes them to Cloud Firestore."""

    def __init__(
        self,
        db: Any,
        collection_prefix: str = "pantau_daya_",
        base_meter_kwh: float = 18_420.0,
    ) -> None:
        self.db = db
        self.collection_prefix = collection_prefix
        self.base_meter_kwh = float(base_meter_kwh)
        self.rng = random.Random()

        self.energy_kwh_raw = self.base_meter_kwh
        self.last_reading_ts: datetime | None = None
        self.prev_values: dict[str, float] | None = None

        self.hourly_buckets: dict[str, AggregateBucket] = {}
        self.daily_buckets: dict[str, AggregateBucket] = {}
        self.dirty_hours: set[str] = set()
        self.dirty_days: set[str] = set()

    def _collection(self, suffix: str) -> Any:
        return self.db.collection(f"{self.collection_prefix}{suffix}")

    def hydrate_or_seed(self, reseed: bool = False, no_seed: bool = False) -> None:
        """Load existing Firestore state, or seed/backfill historical buckets when needed."""
        from google.cloud.firestore_v1 import Query as FirestoreQuery

        now = datetime.now(LOCAL_TZ)
        current_hour = now.replace(minute=0, second=0, microsecond=0)

        meta_doc = self._collection("meta").document("current").get()
        existing_latest: dict[str, Any] | None = None
        if meta_doc.exists:
            data = meta_doc.to_dict() or {}
            raw_latest = data.get("latest") if isinstance(data.get("latest"), dict) else data
            if isinstance(raw_latest, dict) and raw_latest.get("timestamp") is not None:
                existing_latest = raw_latest

        hourly_docs = (
            self._collection("hourly")
            .order_by("timestamp", direction=FirestoreQuery.DESCENDING)
            .limit(MAX_HOURLY_BUCKETS)
            .stream()
        )
        loaded_hourly: dict[str, AggregateBucket] = {}
        for doc in hourly_docs:
            bucket = _bucket_from_firestore(doc.to_dict() or {}, doc.id, is_daily=False)
            if bucket is not None:
                loaded_hourly[doc.id] = bucket

        daily_docs = (
            self._collection("daily")
            .order_by("timestamp", direction=FirestoreQuery.DESCENDING)
            .limit(MAX_DAILY_BUCKETS)
            .stream()
        )
        loaded_daily: dict[str, AggregateBucket] = {}
        for doc in daily_docs:
            bucket = _bucket_from_firestore(doc.to_dict() or {}, doc.id, is_daily=True)
            if bucket is not None:
                loaded_daily[doc.id] = bucket

        needs_full_seed = reseed or (
            not no_seed and (len(loaded_hourly) < 24 or len(loaded_daily) < 7)
        )

        if needs_full_seed:
            reason = "--reseed aktif" if reseed else (
                f"data historis belum lengkap (hourly={len(loaded_hourly)}, daily={len(loaded_daily)})"
            )
            print(f"[Seed] Menjalankan seeding 35 hari + 48 jam ({reason})...")
            self._seed_full_history(now, current_hour)
            return

        self.hourly_buckets = loaded_hourly
        self.daily_buckets = loaded_daily

        if existing_latest is not None:
            self.energy_kwh_raw = float(existing_latest.get("energy_kwh", self.base_meter_kwh))
            self.last_reading_ts = _to_local_datetime(existing_latest.get("timestamp"))
            try:
                self.prev_values = {
                    "voltage_v": float(existing_latest["voltage_v"]),
                    "current_a": float(existing_latest["current_a"]),
                    "power_kw": float(existing_latest["power_kw"]),
                    "power_factor": float(existing_latest["power_factor"]),
                }
            except (KeyError, TypeError, ValueError):
                self.prev_values = None
            print(
                f"[Resume] Melanjutkan dari Firestore: energy_kwh={self.energy_kwh_raw:.3f} kWh, "
                f"hourly={len(self.hourly_buckets)} dok, daily={len(self.daily_buckets)} dok."
            )
        else:
            print(
                f"[Resume] Dokumen meta/current kosong; memakai BASE_METER_KWH={self.energy_kwh_raw:.3f} kWh."
            )

        if not no_seed and self.hourly_buckets:
            latest_hour_key = max(self.hourly_buckets.keys())
            latest_hour_dt = _to_local_datetime(self.hourly_buckets[latest_hour_key].timestamp)
            if latest_hour_dt is not None:
                gap_start = latest_hour_dt + timedelta(hours=1)
                if gap_start <= current_hour:
                    min_gap_start = current_hour - timedelta(days=MAX_BACKFILL_DAYS)
                    if gap_start < min_gap_start:
                        gap_start = min_gap_start
                    self._backfill_range(gap_start, current_hour, now)

    def _seed_full_history(self, now: datetime, current_hour: datetime) -> None:
        self.hourly_buckets.clear()
        self.daily_buckets.clear()
        self.dirty_hours.clear()
        self.dirty_days.clear()
        self.energy_kwh_raw = self.base_meter_kwh

        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        start = min(current_hour - timedelta(days=MAX_BACKFILL_DAYS), month_start)
        seed_rng = random.Random(20250308)

        cursor = start
        last_values: dict[str, float] | None = None
        while cursor <= current_hour:
            values = measure_values(cursor, seed_rng)
            duration_hours = 1.0
            if cursor == current_hour:
                duration_hours = max(0.0, (now - current_hour).total_seconds() / 3600.0)
            interval_kwh = float(values["power_kw"]) * duration_hours
            self.energy_kwh_raw += interval_kwh

            self._accumulate_buckets(cursor, interval_kwh, float(values["power_kw"]))
            last_values = values
            cursor += timedelta(hours=1)

        _prune_bucket_map(self.hourly_buckets, MAX_HOURLY_BUCKETS)
        _prune_bucket_map(self.daily_buckets, MAX_DAILY_BUCKETS)

        latest_values = measure_values(now, self.rng, last_values)
        self.prev_values = latest_values
        self.last_reading_ts = now
        latest_doc = self._build_latest_measurement(now, latest_values)

        ops: list[tuple[Any, dict[str, Any]]] = []
        hourly_col = self._collection("hourly")
        for key in sorted(self.hourly_buckets.keys()):
            ops.append((hourly_col.document(key), self.hourly_buckets[key].to_hourly_doc()))

        daily_col = self._collection("daily")
        for key in sorted(self.daily_buckets.keys()):
            ops.append((daily_col.document(key), self.daily_buckets[key].to_daily_doc()))

        ops.append(
            (
                self._collection("meta").document("current"),
                {"latest": latest_doc, "updated_at": latest_doc["timestamp"]},
            )
        )

        written = commit_batch_operations(self.db, ops)
        self.dirty_hours.clear()
        self.dirty_days.clear()
        print(
            f"[Seed] Berhasil menulis {written} dokumen "
            f"(hourly={len(self.hourly_buckets)}, daily={len(self.daily_buckets)}, meta/current=1, "
            f"energy_kwh={latest_doc['energy_kwh']:.3f})."
        )

    def _backfill_range(self, start_hour: datetime, current_hour: datetime, now: datetime) -> None:
        cursor = start_hour
        backfilled_hours = 0
        last_values = self.prev_values
        while cursor <= current_hour:
            values = measure_values(cursor, self.rng, last_values)
            duration_hours = 1.0
            if cursor == current_hour:
                duration_hours = max(0.0, (now - current_hour).total_seconds() / 3600.0)
            interval_kwh = float(values["power_kw"]) * duration_hours
            self.energy_kwh_raw += interval_kwh
            self._accumulate_buckets(cursor, interval_kwh, float(values["power_kw"]))
            last_values = values
            backfilled_hours += 1
            cursor += timedelta(hours=1)

        if backfilled_hours == 0:
            return

        _prune_bucket_map(self.hourly_buckets, MAX_HOURLY_BUCKETS)
        _prune_bucket_map(self.daily_buckets, MAX_DAILY_BUCKETS)

        self.prev_values = last_values
        self.last_reading_ts = now
        written = self.flush_aggregates()
        print(
            f"[Backfill] Mengisi {backfilled_hours} jam yang terlewat "
            f"({written} dokumen diperbarui)."
        )

    def _accumulate_buckets(self, moment: datetime, interval_kwh: float, power_kw: float) -> None:
        hour_key = moment.strftime("%Y-%m-%dT%H")
        hour_bucket = self.hourly_buckets.get(hour_key)
        if hour_bucket is None:
            hour_bucket = _new_hourly_bucket(moment)
            self.hourly_buckets[hour_key] = hour_bucket
        hour_bucket.add_sample(interval_kwh, power_kw)
        self.dirty_hours.add(hour_key)

        date_key = moment.date().isoformat()
        day_bucket = self.daily_buckets.get(date_key)
        if day_bucket is None:
            day_bucket = _new_daily_bucket(moment)
            self.daily_buckets[date_key] = day_bucket
        day_bucket.add_sample(interval_kwh, power_kw)
        self.dirty_days.add(date_key)

    def _build_latest_measurement(self, moment: datetime, values: dict[str, float]) -> dict[str, Any]:
        return {
            "timestamp": _format_iso_seconds(moment),
            "voltage_v": values["voltage_v"],
            "current_a": values["current_a"],
            "power_kw": values["power_kw"],
            "energy_kwh": round(self.energy_kwh_raw, 3),
            "power_factor": values["power_factor"],
        }

    def generate_and_send_tick(self, include_aggregates: bool = False) -> tuple[dict[str, Any], int, bool]:
        """Generate one live reading, update accumulators, and commit to Firestore."""
        now = datetime.now(LOCAL_TZ)
        rolled_over = False
        if self.last_reading_ts is not None:
            elapsed_hours = max(
                0.0,
                min((now - self.last_reading_ts).total_seconds() / 3600.0, MAX_ELAPSED_HOURS),
            )
            if (
                now.strftime("%Y-%m-%dT%H") != self.last_reading_ts.strftime("%Y-%m-%dT%H")
                or now.date() != self.last_reading_ts.date()
            ):
                rolled_over = True
        else:
            elapsed_hours = 0.0

        values = measure_values(now, self.rng, self.prev_values)
        interval_kwh = float(values["power_kw"]) * elapsed_hours
        self.energy_kwh_raw += interval_kwh
        self._accumulate_buckets(now, interval_kwh, float(values["power_kw"]))
        _prune_bucket_map(self.hourly_buckets, MAX_HOURLY_BUCKETS)
        _prune_bucket_map(self.daily_buckets, MAX_DAILY_BUCKETS)

        self.prev_values = values
        self.last_reading_ts = now
        latest_doc = self._build_latest_measurement(now, values)

        ops: list[tuple[Any, dict[str, Any]]] = [
            (
                self._collection("meta").document("current"),
                {"latest": latest_doc, "updated_at": latest_doc["timestamp"]},
            )
        ]

        flushed_hours: list[str] = []
        flushed_days: list[str] = []
        if include_aggregates or rolled_over:
            ops, flushed_hours, flushed_days = self._append_dirty_aggregate_ops(ops)

        written = commit_batch_operations(self.db, ops)
        for key in flushed_hours:
            self.dirty_hours.discard(key)
        for key in flushed_days:
            self.dirty_days.discard(key)

        return latest_doc, written, bool(flushed_hours or flushed_days)

    def _append_dirty_aggregate_ops(
        self, ops: list[tuple[Any, dict[str, Any]]]
    ) -> tuple[list[tuple[Any, dict[str, Any]]], list[str], list[str]]:
        flushed_hours: list[str] = []
        flushed_days: list[str] = []

        hourly_col = self._collection("hourly")
        for key in sorted(self.dirty_hours):
            bucket = self.hourly_buckets.get(key)
            if bucket is not None:
                ops.append((hourly_col.document(key), bucket.to_hourly_doc()))
                flushed_hours.append(key)

        daily_col = self._collection("daily")
        for key in sorted(self.dirty_days):
            bucket = self.daily_buckets.get(key)
            if bucket is not None:
                ops.append((daily_col.document(key), bucket.to_daily_doc()))
                flushed_days.append(key)

        return ops, flushed_hours, flushed_days

    def flush_aggregates(self) -> int:
        """Flush any dirty hourly/daily aggregate documents to Firestore."""
        ops, flushed_hours, flushed_days = self._append_dirty_aggregate_ops([])
        if not ops:
            return 0
        written = commit_batch_operations(self.db, ops)
        for key in flushed_hours:
            self.dirty_hours.discard(key)
        for key in flushed_days:
            self.dirty_days.discard(key)
        return written


def parse_args() -> argparse.Namespace:
    default_interval = float(os.getenv("SEND_INTERVAL_SECONDS", "5"))
    default_flush = float(os.getenv("AGGREGATE_FLUSH_SECONDS", "15"))
    default_prefix = os.getenv("FIRESTORE_COLLECTION_PREFIX", "pantau_daya_")

    parser = argparse.ArgumentParser(
        description="Simulator telemetri Pantau Daya (Bagian A): generate data & kirim ke Cloud Firestore."
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=default_interval,
        help=f"Interval pengiriman live reading ke meta/current dalam detik (default: {default_interval})",
    )
    parser.add_argument(
        "--flush-interval",
        type=float,
        default=default_flush,
        help=f"Interval flush agregat hourly & daily ke Firestore dalam detik (default: {default_flush})",
    )
    parser.add_argument(
        "--reseed",
        action="store_true",
        help="Buat ulang data historis 35 hari & 48 jam di Firestore lalu lanjut kirim live data",
    )
    parser.add_argument(
        "--seed-only",
        action="store_true",
        help="Pastikan data historis + meta/current tersedia di Firestore lalu keluar",
    )
    parser.add_argument(
        "--no-seed",
        action="store_true",
        help="Lewati seeding dan backfill otomatis saat startup",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Kirim 1 pembacaan live dan flush agregat lalu keluar",
    )
    parser.add_argument(
        "--credentials",
        default="",
        help="Path manual ke file serviceAccountKey.json",
    )
    parser.add_argument(
        "--prefix",
        default=default_prefix,
        help=f"Prefix nama koleksi Firestore (default: '{default_prefix}')",
    )
    return parser.parse_args()


def _load_env_file(env_path: Path) -> None:
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def main() -> None:
    _load_env_file(BASE_DIR / ".env")
    args = parse_args()

    interval = max(1.0, float(args.interval))
    flush_interval = max(interval, float(args.flush_interval))
    base_meter_kwh = float(os.getenv("BASE_METER_KWH", "18420.0"))

    db = init_firestore(args.credentials or None)
    simulator = FirestoreTelemetrySimulator(
        db=db,
        collection_prefix=args.prefix,
        base_meter_kwh=base_meter_kwh,
    )
    simulator.hydrate_or_seed(reseed=args.reseed, no_seed=args.no_seed)

    if args.seed_only:
        print("[Selesai] Mode --seed-only selesai. Keluar.")
        return

    print(
        f"[Live] Mengirim telemetri ke koleksi '{args.prefix}*' setiap {interval:.1f}s "
        f"(flush agregat setiap {flush_interval:.1f}s). Tekan Ctrl+C untuk berhenti."
    )

    last_aggregate_flush = time.monotonic()
    try:
        while True:
            now_mono = time.monotonic()
            should_flush = args.once or (now_mono - last_aggregate_flush >= flush_interval)
            latest, written, aggregates_flushed = simulator.generate_and_send_tick(
                include_aggregates=should_flush
            )
            if aggregates_flushed:
                last_aggregate_flush = now_mono

            flush_note = " + agregat" if aggregates_flushed else ""
            print(
                f"[OK] {latest['timestamp']} | "
                f"V={latest['voltage_v']} V | "
                f"I={latest['current_a']} A | "
                f"P={latest['power_kw']} kW | "
                f"PF={latest['power_factor']} | "
                f"E={latest['energy_kwh']} kWh "
                f"({written} write{flush_note})"
            )

            if args.once:
                break
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\n[Stop] Menghentikan simulator, menyimpan sisa agregat ke Firestore...")
        remaining = simulator.flush_aggregates()
        if remaining > 0:
            print(f"[Stop] {remaining} dokumen agregat berhasil disimpan.")
        print("[Stop] Simulator berhenti dengan aman.")


if __name__ == "__main__":
    main()
