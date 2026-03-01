#!/usr/bin/env python3
import argparse
import json
import math
import random
import time
import urllib.request


def normalize_base_url(url: str) -> str:
    return url.rstrip("/")


def post_json(url: str, payload: object, timeout_sec: float = 5.0):
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        raw = resp.read().decode("utf-8").strip()
        return json.loads(raw) if raw else None


def make_frame(map_id: str, t_ms: int, phase: float):
    # Simple deterministic pattern + slight noise:
    # - AZ_C ramps up/down over time to simulate crowding
    base = 0.15 + 0.55 * (0.5 + 0.5 * phase)  # 0.15..0.70
    zones = [
        {"zoneId": "AZ_N", "density": 0.18 + random.uniform(-0.05, 0.05), "anomaly": 0.10 + random.uniform(-0.04, 0.04), "conf": 0.9},
        {"zoneId": "AZ_S", "density": 0.22 + random.uniform(-0.06, 0.06), "anomaly": 0.12 + random.uniform(-0.05, 0.05), "conf": 0.9},
        {"zoneId": "AZ_C", "density": min(1.0, max(0.0, base + random.uniform(-0.05, 0.05))), "anomaly": min(1.0, max(0.0, 0.18 + 0.35 * (0.5 + 0.5 * phase) + random.uniform(-0.06, 0.06))), "conf": 0.92},
    ]
    return {"ts": t_ms, "frameId": f"mock_{t_ms}", "zones": zones, "mapId": map_id}


def maybe_raise_incident(
    backend_base: str,
    map_id: str,
    t_ms: int,
    az_c_density: float,
    az_c_anomaly: float,
    last_incident_at: int | None,
    cooldown_ms: int,
) -> int | None:
    # Basic demo rule: if central area looks crowded + unusual, notify staff.
    if az_c_density < 0.65 or az_c_anomaly < 0.35:
        return last_incident_at

    if last_incident_at and (t_ms - last_incident_at) < cooldown_ms:
        return last_incident_at

    incident = {
        "incidentId": f"INC_C_{t_ms}",
        "ts": t_ms,
        "mapId": map_id,
        "type": "overcrowding",
        "severity": "warn" if az_c_density < 0.85 else "critical",
        # Use a routing zone ID so routing can react.
        "loc": {"zoneId": "Z_ATRIUM"},
        "conf": 0.9,
        "routingImpact": {"radius": 30, "hazardPenalty": 20, "isBlocking": False},
        "status": "open",
        "description": "Demo: crowding detected in central atrium (mock).",
    }

    post_json(f"{backend_base}/incident", incident)
    return t_ms


def main():
    parser = argparse.ArgumentParser(description="Send mock perception frames to the backend (/perception) for a runnable demo.")
    parser.add_argument("--backend", default="http://localhost:8080", help="Backend base URL (default: http://localhost:8080)")
    parser.add_argument("--map-id", default="mall_demo_v3", help="Map ID (default: mall_demo_v3)")
    parser.add_argument("--fps", type=float, default=2.0, help="Frames per second to send (default: 2)")
    parser.add_argument("--seconds", type=float, default=120.0, help="How long to run (default: 120s)")
    parser.add_argument("--incidents", action="store_true", help="Also create a demo incident when AZ_C is crowded")
    parser.add_argument("--incident-cooldown-sec", type=float, default=20.0, help="Minimum seconds between incidents (default: 20)")
    args = parser.parse_args()

    backend_base = normalize_base_url(args.backend)
    period = 1.0 / max(0.1, args.fps)
    deadline = time.time() + max(0.0, args.seconds)
    cooldown_ms = int(max(1.0, args.incident_cooldown_sec) * 1000)

    last_incident_at: int | None = None
    t0 = time.time()

    print(f"[mock] sending perception frames to {backend_base}/perception @ {args.fps:.2f} fps for {args.seconds:.0f}s")
    if args.incidents:
        print(f"[mock] incidents enabled (cooldown {args.incident_cooldown_sec:.0f}s)")

    while time.time() < deadline:
        now = time.time()
        # Smooth oscillation to simulate a crowd building up and dissipating.
        phase = (time.time() - t0) / 18.0  # seconds -> radians-ish scale
        osc = math.sin(phase)
        t_ms = int(now * 1000)
        frame = make_frame(args.map_id, t_ms, osc)
        post_json(f"{backend_base}/perception", {"ts": frame["ts"], "frameId": frame["frameId"], "zones": frame["zones"]})

        if args.incidents:
            az_c = next(z for z in frame["zones"] if z["zoneId"] == "AZ_C")
            last_incident_at = maybe_raise_incident(
                backend_base,
                args.map_id,
                t_ms,
                float(az_c["density"]),
                float(az_c["anomaly"]),
                last_incident_at,
                cooldown_ms,
            )

        time.sleep(period)

    print("[mock] done")


if __name__ == "__main__":
    main()
