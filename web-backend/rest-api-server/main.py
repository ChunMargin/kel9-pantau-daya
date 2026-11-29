"""Pure read-only HTTP REST API server (Bagian B) backed by Cloud Firestore."""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from typing import Literal

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware

from models import DashboardPayload, HistoryResponse, LatestResponse
from storage import FirestoreEnergyReader

load_dotenv()

logger = logging.getLogger("pantau_daya.rest_api")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

STORAGE_BACKEND = os.getenv("STORAGE_BACKEND", "firestore")
COLLECTION_PREFIX = os.getenv("FIRESTORE_COLLECTION_PREFIX", "pantau_daya_")
CREDENTIALS_PATH = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "./serviceAccountKey.json")
SERVICE_ACCOUNT_JSON = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON")
LATEST_CACHE_TTL_SECONDS = float(os.getenv("LATEST_CACHE_TTL_SECONDS", "2"))
HISTORY_CACHE_TTL_SECONDS = float(os.getenv("HISTORY_CACHE_TTL_SECONDS", "15"))

DEFAULT_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
]
EXTRA_ORIGINS = [
    origin.strip()
    for origin in os.getenv("ALLOWED_ORIGINS", "").split(",")
    if origin.strip()
]
ALLOWED_ORIGINS = list(dict.fromkeys(DEFAULT_ORIGINS + EXTRA_ORIGINS))

reader = FirestoreEnergyReader(
    storage_backend=STORAGE_BACKEND,
    collection_prefix=COLLECTION_PREFIX,
    credentials_path=CREDENTIALS_PATH,
    service_account_json=SERVICE_ACCOUNT_JSON,
    latest_cache_ttl_seconds=LATEST_CACHE_TTL_SECONDS,
    history_cache_ttl_seconds=HISTORY_CACHE_TTL_SECONDS,
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    if reader.storage_backend == "firestore":
        logger.info("Memeriksa koneksi baca ke Cloud Firestore...")
        await asyncio.to_thread(reader.get_latest)
        logger.info("Koneksi baca Cloud Firestore siap.")
    else:
        logger.info("REST API berjalan dalam mode read-only in-memory (kosong).")
    yield


app = FastAPI(
    title="Pantau Daya REST API Server (Bagian B)",
    description="API Gateway (HTTP GET Read-Only) untuk mengambil data dari Cloud Firestore dan mengirimkannya ke WebSocket Bridge serta Web Dashboard.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "OPTIONS"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {
        "status": "ok",
        "service": "pantau-daya-rest-api",
        "mode": "read-only",
        "storage_backend": reader.storage_backend,
    }


@app.get("/api/latest", response_model=LatestResponse)
async def latest_reading() -> dict[str, object]:
    return await asyncio.to_thread(reader.get_latest)


@app.get("/api/dashboard", response_model=DashboardPayload)
async def dashboard() -> dict[str, object]:
    return await asyncio.to_thread(reader.get_dashboard)


@app.get("/api/history", response_model=HistoryResponse)
async def history(
    period: Literal["day", "week", "month"] = Query(default="day"),
) -> dict[str, object]:
    points = await asyncio.to_thread(reader.get_series, period)
    return {
        "period": period,
        "points": points,
        "total_kwh": round(sum(float(point["consumption_kwh"]) for point in points), 2),
    }


if __name__ == "__main__":
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("main:app", host=host, port=port, reload=False)
