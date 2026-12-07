import asyncio
import http
import json
import os
import urllib.parse
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed
import fetch_api

# Konfigurasi WebSocket Bridge (fetch_api._load_env_file sudah otomatis memuat .env jika ada)
host = os.getenv("HOST", "127.0.0.1")
port = int(os.getenv("PORT", "8001"))
POLL_INTERVAL_SECONDS = max(0.2, float(os.getenv("POLL_INTERVAL_SECONDS", "2")))
IDLE_HEALTH_INTERVAL_SECONDS = 10.0

active_connections = set()
last_latest = None
rest_api_reachable = False


def send_json_response(connection, status_code, body):
    """Membuat HTTP response JSON manual lengkap dengan header CORS."""
    response = connection.respond(status_code, json.dumps(body))
    response.headers["Content-Type"] = "application/json"
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return response


async def handle_http_or_ws(connection, request):
    """Menangani HTTP GET / OPTIONS biasa dan meneruskan upgrade WebSocket /ws/live."""
    global last_latest, rest_api_reachable

    parsed_url = urllib.parse.urlparse(request.path)
    path = parsed_url.path
    upgrade = request.headers.get("Upgrade", "").lower()

    # Jika request adalah koneksi WebSocket
    if upgrade == "websocket":
        if path == "/ws/live":
            return None  # Lanjutkan handshake WebSocket ke fungsi live_feed()
        return send_json_response(
            connection,
            http.HTTPStatus.NOT_FOUND,
            {"status": "error", "message": "Endpoint WebSocket tidak ditemukan"},
        )

    # Preflight CORS
    if request.method == "OPTIONS":
        response = connection.respond(http.HTTPStatus.OK, "")
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type"
        return response

    if request.method != "GET":
        return send_json_response(
            connection,
            http.HTTPStatus.METHOD_NOT_ALLOWED,
            {"status": "error", "message": "Method Not Allowed"},
        )

    # Routing HTTP GET
    if path in ("/health", "/api/health"):
        return send_json_response(
            connection,
            http.HTTPStatus.OK,
            {
                "status": "ok",
                "service": "pantau-daya-websocket-bridge",
                "rest_api_url": fetch_api.REST_API_BASE_URL,
                "rest_api_reachable": rest_api_reachable,
                "connected_clients": len(active_connections),
            },
        )

    if path == "/datasensor":
        try:
            data = await asyncio.to_thread(fetch_api.get_datasensor)
            rest_api_reachable = True
            return send_json_response(connection, http.HTTPStatus.OK, data)
        except Exception as err:
            rest_api_reachable = False
            print(f"[BRIDGE ERROR] Gagal mengambil /datasensor: {err}")
            return send_json_response(
                connection,
                http.HTTPStatus.BAD_GATEWAY,
                {"status": "error", "detail": "REST API Server tidak dapat dijangkau"},
            )

    if path == "/api/dashboard":
        try:
            data = await asyncio.to_thread(fetch_api.get_dashboard_data)
            rest_api_reachable = True
            latest = data.get("latest")
            if isinstance(latest, dict):
                last_latest = latest
            return send_json_response(connection, http.HTTPStatus.OK, data)
        except Exception as err:
            rest_api_reachable = False
            print(f"[BRIDGE ERROR] Gagal mengambil /api/dashboard: {err}")
            return send_json_response(
                connection,
                http.HTTPStatus.BAD_GATEWAY,
                {"status": "error", "detail": "REST API Server (port 8000) tidak dapat dijangkau"},
            )

    if path == "/api/history":
        query = urllib.parse.parse_qs(parsed_url.query)
        period = query.get("period", ["day"])[0]
        if period not in ("day", "week", "month"):
            return send_json_response(
                connection,
                http.HTTPStatus.BAD_REQUEST,
                {"status": "error", "message": "period harus day, week, atau month"},
            )
        try:
            data = await asyncio.to_thread(fetch_api.get_history_data, period)
            rest_api_reachable = True
            return send_json_response(connection, http.HTTPStatus.OK, data)
        except Exception as err:
            rest_api_reachable = False
            print(f"[BRIDGE ERROR] Gagal mengambil /api/history: {err}")
            return send_json_response(
                connection,
                http.HTTPStatus.BAD_GATEWAY,
                {"status": "error", "detail": "REST API Server (port 8000) tidak dapat dijangkau"},
            )

    response = connection.respond(http.HTTPStatus.NOT_FOUND, "Not Found")
    response.headers["Access-Control-Allow-Origin"] = "*"
    return response


async def broadcast_json(payload):
    """Mengirim data JSON terbaru ke seluruh browser yang terhubung ke WebSocket."""
    if not active_connections:
        return
    message = json.dumps(payload)
    stale = []
    for ws in list(active_connections):
        try:
            await ws.send(message)
        except Exception:
            stale.append(ws)
    for ws in stale:
        active_connections.discard(ws)


async def poll_rest_api_loop():
    """Melakukan polling ke server_api_GET.py saat ada browser yang terhubung."""
    global last_latest, rest_api_reachable

    idle_elapsed = 0.0
    while True:
        if active_connections:
            try:
                latest = await asyncio.to_thread(fetch_api.get_latest_data)
                rest_api_reachable = True
                if latest is not None:
                    last_latest = latest
                    await broadcast_json(latest)
            except Exception as err:
                if rest_api_reachable:
                    print(f"[POLL ERROR] REST API tidak dapat dijangkau: {err}")
                rest_api_reachable = False
            idle_elapsed = 0.0
            await asyncio.sleep(POLL_INTERVAL_SECONDS)
        else:
            if not rest_api_reachable or idle_elapsed >= IDLE_HEALTH_INTERVAL_SECONDS:
                rest_api_reachable = await asyncio.to_thread(fetch_api.check_rest_api_health)
                idle_elapsed = 0.0
            step = min(POLL_INTERVAL_SECONDS, 1.0)
            await asyncio.sleep(step)
            idle_elapsed += step


async def live_feed(websocket):
    """Handler koneksi WebSocket pada path /ws/live."""
    global last_latest, rest_api_reachable

    active_connections.add(websocket)
    print(f"[WS] Client terhubung (total: {len(active_connections)})")
    try:
        initial = None
        try:
            initial = await asyncio.to_thread(fetch_api.get_latest_data)
            rest_api_reachable = True
            if initial is not None:
                last_latest = initial
        except Exception:
            rest_api_reachable = False

        if initial is None:
            initial = last_latest
        if initial is not None:
            await websocket.send(json.dumps(initial))

        async for _ in websocket:
            pass
    except ConnectionClosed:
        pass
    finally:
        active_connections.discard(websocket)
        print(f"[WS] Client terputus (total: {len(active_connections)})")


async def main():
    global rest_api_reachable

    rest_api_reachable = await asyncio.to_thread(fetch_api.check_rest_api_health)
    print(f"Starting WebSocket & HTTP Bridge on {host}:{port}...")
    print(f"Target REST API GET: {fetch_api.REST_API_BASE_URL} (reachable: {rest_api_reachable})")

    poll_task = asyncio.create_task(poll_rest_api_loop())
    try:
        async with serve(
            live_feed,
            host,
            port,
            origins=None,
            process_request=handle_http_or_ws,
        ):
            await asyncio.Future()  # Jalankan terus sampai Ctrl+C
    finally:
        poll_task.cancel()
        try:
            await poll_task
        except asyncio.CancelledError:
            pass


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nStopping by Ctrl+C")
