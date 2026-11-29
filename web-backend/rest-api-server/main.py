"""Pure HTTP REST API server (API Gateway) backed by Cloud Firestore."""

from __future__ import annotations

import asyncio
import logging
import os
import secrets
from contextlib import asynccontextmanager
from typing import Literal

import uvicorn
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware

from models import (
    DashboardPayload,
    HistoryResponse,
    IngestResponse,
    LatestResponse,
    ReadingIn,
)
from storage import EnergyStore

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
FLUSH_INTERVAL_SECONDS = max(
    5.0, float(os.getenv("FIRESTORE_FLUSH_INTERVAL_SECONDS", "60"))
)
INGEST_API_KEY = os.getenv("INGEST_API_KEY", "").strip()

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

store = EnergyStore(
    storage_backend=STORAGE_BACKEND,
    collection_prefix=COLLECTION_PREFIX,
    credentials_path=CREDENTIALS_PATH,
    service_account_json=SERVICE_ACCOUNT_JSON,
)


async def _periodic_flush_loop() -> None:
    while True:
        await asyncio.sleep(FLUSH_INTERVAL_SECONDS)
        try:
            writes = await asyncio.to_thread(store.flush_to_firestore)
            if writes > 0:
                logger.info("Flush berkala ke Firestore selesai (%s dokumen).", writes)
        except Exception:
            logger.exception("Gagal melakukan flush berkala ke Firestore.")


@asynccontextmanager
async def lifespan(_: FastAPI):
    if store.storage_backend == "firestore":
        logger.info("Memuat data awal dari Cloud Firestore...")
        await asyncio.to_thread(store.load_from_firestore)
        logger.info("Data awal Firestore siap.")
    else:
        logger.info("REST API berjalan dengan penyimpanan in-memory (tanpa Firestore).")

    flush_task = asyncio.create_task(_periodic_flush_loop())
    try:
        yield
    finally:
        flush_task.cancel()
        try:
            await flush_task
        except asyncio.CancelledError:
            pass
        if store.storage_backend == "firestore":
            try:
                writes = await asyncio.to_thread(store.flush_to_firestore)
                if writes > 0:
                    logger.info("Flush akhir ke Firestore selesai (%s dokumen).", writes)
            except Exception:
                logger.exception("Gagal melakukan flush akhir ke Firestore.")


app = FastAPI(
    title="Pantau Daya REST API Server",
    description="API Gateway (HTTP REST) untuk menerima data Modbus Bridge, menyimpannya ke Firestore, dan melayani query Web Dashboard & WebSocket Bridge.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


def verify_api_key(x_api_key: str | None = Header(default=None)) -> None:
    if not INGEST_API_KEY:
        return
    if x_api_key is None or not secrets.compare_digest(x_api_key, INGEST_API_KEY):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="API key tidak valid",
        )


@app.get("/api/health")
def health() -> dict[str, str]:
    return {
        "status": "ok",
        "service": "pantau-daya-rest-api",
        "storage_backend": store.storage_backend,
    }


@app.post("/api/readings", response_model=IngestResponse)
@app.post("/api/ingest", response_model=IngestResponse)
async def ingest_reading(
    reading: ReadingIn,
    _: None = Depends(verify_api_key),
) -> dict[str, object]:
    latest, is_first_reading = store.ingest(reading)
    if is_first_reading and store.storage_backend == "firestore":
        try:
            await asyncio.to_thread(store.flush_to_firestore)
        except Exception:
            logger.exception("Gagal melakukan flush awal ke Firestore.")
    return {"status": "ok", "latest": latest}


@app.get("/api/latest", response_model=LatestResponse)
def latest_reading() -> dict[str, object]:
    return store.get_latest()


@app.get("/api/dashboard", response_model=DashboardPayload)
def dashboard() -> dict[str, object]:
    return store.get_dashboard()


@app.get("/api/history", response_model=HistoryResponse)
def history(
    period: Literal["day", "week", "month"] = Query(default="day"),
) -> dict[str, object]:
    points = store.get_series(period)
    return {
        "period": period,
        "points": points,
        "total_kwh": round(sum(float(point["consumption_kwh"]) for point in points), 2),
    }


@app.post("/api/flush")
async def flush_now(_: None = Depends(verify_api_key)) -> dict[str, object]:
    writes = await asyncio.to_thread(store.flush_to_firestore)
    return {"status": "ok", "written_documents": writes}


if __name__ == "__main__":
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("main:app", host=host, port=port, reload=False)
