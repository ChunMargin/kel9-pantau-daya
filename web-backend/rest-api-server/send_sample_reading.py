"""Kirim contoh data pengukuran ke REST API Server (pengganti sementara Modbus Bridge)."""

from __future__ import annotations

import argparse
import json
import random
import time
import urllib.error
import urllib.request


def build_reading(rng: random.Random, energy_kwh: float) -> tuple[dict[str, float], float]:
    voltage_v = round(221.5 + rng.uniform(-1.8, 1.8), 1)
    power_factor = round(rng.uniform(0.93, 0.98), 3)
    power_kw = round(rng.uniform(0.65, 2.35), 3)
    current_a = round((power_kw * 1000.0) / (voltage_v * power_factor), 2)
    next_energy = round(energy_kwh + (power_kw * (2.0 / 3600.0)), 3)
    payload = {
        "voltage_v": voltage_v,
        "current_a": current_a,
        "power_kw": power_kw,
        "power_factor": power_factor,
        "energy_kwh": next_energy,
    }
    return payload, next_energy


def post_reading(url: str, payload: dict[str, float], api_key: str) -> dict[str, object]:
    body = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["X-API-Key"] = api_key
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.loads(response.read().decode("utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Kirim sampel telemetri ke REST API Server Pantau Daya."
    )
    parser.add_argument(
        "--url",
        default="http://127.0.0.1:8000/api/readings",
        help="Alamat endpoint POST REST API Server",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=2.0,
        help="Interval pengiriman data dalam detik (default: 2.0)",
    )
    parser.add_argument(
        "--api-key",
        default="",
        help="Nilai header X-API-Key jika INGEST_API_KEY diaktifkan",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Kirim 1 kali lalu berhenti",
    )
    args = parser.parse_args()

    rng = random.Random()
    energy_kwh = 18420.0

    print(f"Mengirim data ke {args.url} (Tekan Ctrl+C untuk berhenti)...")
    while True:
        payload, energy_kwh = build_reading(rng, energy_kwh)
        try:
            result = post_reading(args.url, payload, args.api_key)
            latest = result.get("latest", {})
            print(
                f"[OK] {latest.get('timestamp')} | "
                f"V={latest.get('voltage_v')} V | "
                f"I={latest.get('current_a')} A | "
                f"P={latest.get('power_kw')} kW | "
                f"E={latest.get('energy_kwh')} kWh"
            )
        except urllib.error.HTTPError as exc:
            print(f"[HTTP {exc.code}] {exc.read().decode('utf-8', errors='replace')}")
        except Exception as exc:
            print(f"[ERROR] Gagal mengirim ke REST API: {exc}")

        if args.once:
            break
        time.sleep(max(0.5, args.interval))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nDihentikan.")
