"""Local REST and WebSocket simulator in RAM without web frameworks."""

import asyncio
from datetime import datetime
import http
import json
import os
import random
import time
import urllib.parse
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from generate_data import (
    LOCAL_TZ,
    MONTH_LABELS,
    WEEKDAY_LABELS,
    build_demo_payload,
    measure_values,
)

host = os.getenv("HOST", "127.0.0.1")
port = int(os.getenv("PORT", "8000"))

payload_state = build_demo_payload()
latest_state = dict(payload_state["latest"])
rng = random.Random()
last_tick = time.monotonic()
hour_start = datetime.now(LOCAL_TZ).replace(minute=0, second=0, microsecond=0)


def append_hour(timestamp, values):
    day_series = payload_state["series"]["day"]
    day_series.append(
        {
            "timestamp": timestamp.isoformat(),
            "label": timestamp.strftime("%H:%M"),
            "consumption_kwh": 0.0,
            "power_kw": values["power_kw"],
        }
    )
    del day_series[:-24]

    if timestamp.date() != hour_start.date():
        payload_state["summary"]["today_kwh"] = 0.0
        payload_state["summary"]["peak_hour"] = {
            "label": timestamp.strftime("%H:%M"),
            "consumption_kwh": 0.0,
        }
        if timestamp.month != hour_start.month:
            payload_state["summary"]["month_kwh"] = 0.0
        day_label = f"{timestamp.day:02d} {MONTH_LABELS[timestamp.month - 1]}"
        week_label = WEEKDAY_LABELS[timestamp.weekday()]
        for period, label, limit in (("week", week_label, 7), ("month", day_label, 30)):
            series = payload_state["series"][period]
            series.append(
                {
                    "timestamp": timestamp.replace(hour=0).isoformat(),
                    "label": label,
                    "consumption_kwh": 0.0,
                    "power_kw": values["power_kw"],
                }
            )
            del series[:-limit]


def update_history(now, values, interval_kwh):
    hour_point = payload_state["series"]["day"][-1]
    hour_point["consumption_kwh"] = round(
        float(hour_point["consumption_kwh"]) + interval_kwh, 3
    )
    hour_point["power_kw"] = values["power_kw"]

    today_total = float(payload_state["summary"]["today_kwh"]) + interval_kwh
    month_total = float(payload_state["summary"]["month_kwh"]) + interval_kwh
    payload_state["summary"]["today_kwh"] = round(today_total, 2)
    payload_state["summary"]["month_kwh"] = round(month_total, 2)

    for period in ("week", "month"):
        series = payload_state["series"][period]
        daily_point = series[-1]
        daily_point["consumption_kwh"] = round(
            float(daily_point["consumption_kwh"]) + interval_kwh, 3
        )
        daily_point["power_kw"] = values["power_kw"]

    peak = payload_state["summary"]["peak_hour"]
    if float(hour_point["consumption_kwh"]) > float(peak["consumption_kwh"]):
        peak["label"] = now.strftime("%H:%M")
        peak["consumption_kwh"] = round(float(hour_point["consumption_kwh"]), 2)


def simulator_tick():
    global latest_state, last_tick, hour_start

    now = datetime.now(LOCAL_TZ)
    elapsed_hours = max(0.0, time.monotonic() - last_tick) / 3600.0
    values = measure_values(now, rng)
    previous_energy = float(latest_state["energy_kwh"])
    interval_kwh = float(values["power_kw"]) * elapsed_hours
    current_hour = now.replace(minute=0, second=0, microsecond=0)

    if current_hour > hour_start:
        append_hour(current_hour, values)
        hour_start = current_hour

    latest_state = {
        "timestamp": now.isoformat(),
        **values,
        "energy_kwh": round(previous_energy + interval_kwh, 3),
    }
    update_history(now, values, interval_kwh)
    last_tick = time.monotonic()


async def run_simulator_loop():
    while True:
        simulator_tick()
        await asyncio.sleep(2.0)


def send_json(connection, status_code, body):
    response = connection.respond(status_code, json.dumps(body))
    response.headers["Content-Type"] = "application/json"
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return response


async def handle_request(connection, request):
    parsed_url = urllib.parse.urlparse(request.path)
    path = parsed_url.path

    if request.headers.get("Upgrade", "").lower() == "websocket":
        if path == "/ws/live":
            return None
        return send_json(connection, http.HTTPStatus.NOT_FOUND, {"status": "error"})

    if request.method == "OPTIONS":
        response = connection.respond(http.HTTPStatus.OK, "")
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type"
        return response

    if request.method != "GET":
        return send_json(connection, http.HTTPStatus.METHOD_NOT_ALLOWED, {"status": "error"})

    if path in ("/health", "/api/health"):
        return send_json(connection, http.HTTPStatus.OK, {"status": "ok", "service": "pantau-daya-simulator"})

    if path == "/datasensor":
        return send_json(connection, http.HTTPStatus.OK, {"data": [latest_state], "status": "success"})

    if path == "/api/dashboard":
        return send_json(connection, http.HTTPStatus.OK, {**payload_state, "latest": latest_state})

    if path == "/api/history":
        query = urllib.parse.parse_qs(parsed_url.query)
        period = query.get("period", ["day"])[0]
        if period not in ("day", "week", "month"):
            return send_json(connection, http.HTTPStatus.BAD_REQUEST, {"status": "error"})
        points = payload_state["series"][period]
        return send_json(
            connection,
            http.HTTPStatus.OK,
            {
                "period": period,
                "points": points,
                "total_kwh": round(sum(float(point["consumption_kwh"]) for point in points), 2),
            },
        )

    return connection.respond(http.HTTPStatus.NOT_FOUND, "Not Found")


async def live_feed(websocket):
    try:
        while True:
            await websocket.send(json.dumps(latest_state))
            await asyncio.sleep(2.0)
    except ConnectionClosed:
        pass


async def main():
    print(f"Starting RAM Simulator on {host}:{port}...")
    sim_task = asyncio.create_task(run_simulator_loop())
    try:
        async with serve(live_feed, host, port, origins=None, process_request=handle_request):
            await asyncio.Future()
    finally:
        sim_task.cancel()
        try:
            await sim_task
        except asyncio.CancelledError:
            pass


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nStopping by Ctrl+C")
