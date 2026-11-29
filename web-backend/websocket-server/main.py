"""Python Web Bridge: fetches data from REST API Server and serves HTTP + WebSocket to the Web App."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import urllib.parse
import urllib.request
from contextlib import asynccontextmanager
from typing import Any, Literal

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware

try:
    import httpx
except ImportError:  # pragma: no cover - fallback when httpx is not installed
    httpx = None  # type: ignore[assignment]

load_dotenv()

logger = logging.getLogger("pantau_daya.websocket_bridge")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

REST_API_BASE_URL = os.getenv("REST_API_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
POLL_INTERVAL_SECONDS = max(0.2, float(os.getenv("POLL_INTERVAL_SECONDS", "2")))
IDLE_HEALTH_INTERVAL_SECONDS = 10.0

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


class ConnectionManager:
    """Manages active WebSocket clients and caches the latest REST API payload."""

    def __init__(self) -> None:
        self.active_connections: set[WebSocket] = set()
        self.last_latest: dict[str, Any] | None = None
        self.rest_api_reachable = False

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self.active_connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self.active_connections.discard(websocket)

    async def broadcast_json(self, payload: dict[str, Any]) -> None:
        if not self.active_connections:
            return
        stale: list[WebSocket] = []
        for connection in list(self.active_connections):
            try:
                await connection.send_json(payload)
            except Exception:
                stale.append(connection)
        for connection in stale:
            self.disconnect(connection)


manager = ConnectionManager()


def _is_local_url(url: str) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return host in ("127.0.0.1", "localhost", "::1")


_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _urllib_get_json(url: str, timeout: float = 8.0) -> dict[str, Any]:
    request = urllib.request.Request(url, method="GET")
    opener = _NO_PROXY_OPENER if _is_local_url(url) else urllib.request.build_opener()
    with opener.open(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


async def _http_get_json(url: str, client: Any | None = None) -> dict[str, Any]:
    if httpx is not None:
        if client is not None:
            response = await client.get(url, timeout=8.0)
        else:
            async with httpx.AsyncClient(trust_env=not _is_local_url(url)) as temp_client:
                response = await temp_client.get(url, timeout=8.0)
        response.raise_for_status()
        data = response.json()
    else:
        data = await asyncio.to_thread(_urllib_get_json, url, 8.0)
    return data if isinstance(data, dict) else {}


async def _fetch_rest_endpoint(path: str, client: Any | None = None) -> dict[str, Any]:
    """Forward a GET request to REST API Server (port 8000) and raise 502 if unreachable."""
    url = f"{REST_API_BASE_URL}{path}"
    try:
        data = await _http_get_json(url, client)
        manager.rest_api_reachable = True
        return data
    except Exception as exc:
        manager.rest_api_reachable = False
        logger.warning("Gagal mengambil %s dari REST API: %s", url, exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="REST API Server (port 8000) tidak dapat dijangkau",
        ) from exc


async def check_rest_api_health(client: Any | None = None) -> bool:
    """Check GET {REST_API_BASE_URL}/api/health without triggering Firestore reads."""
    url = f"{REST_API_BASE_URL}/api/health"
    try:
        data = await _http_get_json(url, client)
        manager.rest_api_reachable = data.get("status") == "ok"
        return manager.rest_api_reachable
    except Exception as exc:
        if manager.rest_api_reachable:
            logger.warning("REST API %s tidak dapat dijangkau: %s", url, exc)
        manager.rest_api_reachable = False
        return False


async def fetch_latest_from_rest_api(
    client: Any | None = None,
) -> dict[str, Any] | None:
    """Call GET {REST_API_BASE_URL}/api/latest and return the Measurement dict if ready."""
    url = f"{REST_API_BASE_URL}/api/latest"
    try:
        data = await _http_get_json(url, client)
        manager.rest_api_reachable = True
        latest = data.get("latest")
        if isinstance(latest, dict):
            manager.last_latest = latest
            return latest
        return None
    except Exception as exc:
        if manager.rest_api_reachable:
            logger.warning("REST API %s tidak dapat dijangkau: %s", url, exc)
        manager.rest_api_reachable = False
        return None


async def _run_poll_iterations(client: Any | None) -> None:
    idle_elapsed = 0.0
    while True:
        if manager.active_connections:
            latest = await fetch_latest_from_rest_api(client)
            if latest is not None:
                await manager.broadcast_json(latest)
            idle_elapsed = 0.0
            await asyncio.sleep(POLL_INTERVAL_SECONDS)
        else:
            if not manager.rest_api_reachable or idle_elapsed >= IDLE_HEALTH_INTERVAL_SECONDS:
                await check_rest_api_health(client)
                idle_elapsed = 0.0
            step = min(POLL_INTERVAL_SECONDS, 1.0)
            await asyncio.sleep(step)
            idle_elapsed += step


@asynccontextmanager
async def lifespan(app_instance: FastAPI):
    http_client = (
        httpx.AsyncClient(
            trust_env=not _is_local_url(REST_API_BASE_URL),
            timeout=8.0,
        )
        if httpx is not None
        else None
    )
    app_instance.state.http_client = http_client
    await check_rest_api_health(http_client)
    poll_task = asyncio.create_task(_run_poll_iterations(http_client))
    try:
        yield
    finally:
        poll_task.cancel()
        try:
            await poll_task
        except asyncio.CancelledError:
            pass
        if http_client is not None:
            await http_client.aclose()


app = FastAPI(
    title="Pantau Daya WebSocket Bridge",
    description="Python Web Bridge yang mengambil data dari REST API Server (port 8000) dan menyajikan endpoint dashboard, historis, serta WebSocket /ws/live ke Web Dashboard.",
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


@app.get("/health")
@app.get("/api/health")
def health() -> dict[str, object]:
    return {
        "status": "ok",
        "service": "pantau-daya-websocket-bridge",
        "rest_api_url": REST_API_BASE_URL,
        "rest_api_reachable": manager.rest_api_reachable,
        "connected_clients": len(manager.active_connections),
    }


@app.get("/api/dashboard")
async def dashboard() -> dict[str, Any]:
    client = getattr(app.state, "http_client", None)
    data = await _fetch_rest_endpoint("/api/dashboard", client)
    latest = data.get("latest")
    if isinstance(latest, dict):
        manager.last_latest = latest
    return data


@app.get("/api/history")
async def history(
    period: Literal["day", "week", "month"] = Query(default="day"),
) -> dict[str, Any]:
    client = getattr(app.state, "http_client", None)
    return await _fetch_rest_endpoint(f"/api/history?period={period}", client)


@app.websocket("/ws/live")
async def live_feed(websocket: WebSocket) -> None:
    await manager.connect(websocket)
    try:
        client = getattr(app.state, "http_client", None)
        initial = await fetch_latest_from_rest_api(client) or manager.last_latest
        if initial is not None:
            await websocket.send_json(initial)
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect(websocket)


if __name__ == "__main__":
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8001"))
    uvicorn.run("main:app", host=host, port=port, reload=False)
