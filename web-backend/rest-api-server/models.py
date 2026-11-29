"""Pydantic read-only schemas for the Pantau Daya Bagian B REST API server."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class Measurement(BaseModel):
    """Normalized instantaneous electrical measurement."""

    timestamp: str
    voltage_v: float
    current_a: float
    power_kw: float
    energy_kwh: float
    power_factor: float


class EnergyPoint(BaseModel):
    """Aggregated energy consumption and average power point for charts."""

    timestamp: str
    label: str
    consumption_kwh: float
    power_kw: float


class PeakHour(BaseModel):
    """Peak hourly consumption summary for today."""

    label: str
    consumption_kwh: float


class DashboardSummary(BaseModel):
    """Accumulated consumption summary."""

    today_kwh: float
    month_kwh: float
    peak_hour: PeakHour | None = None


class DashboardPayload(BaseModel):
    """Full dashboard payload served by GET /api/dashboard."""

    generated_at: str
    latest: Measurement | None = None
    summary: DashboardSummary
    series: dict[Literal["day", "week", "month"], list[EnergyPoint]]


class LatestResponse(BaseModel):
    """Latest measurement response polled by the WebSocket bridge."""

    latest: Measurement | None = None
    updated_at: str | None = None


class HistoryResponse(BaseModel):
    """Historical series response served by GET /api/history."""

    period: Literal["day", "week", "month"]
    points: list[EnergyPoint]
    total_kwh: float
