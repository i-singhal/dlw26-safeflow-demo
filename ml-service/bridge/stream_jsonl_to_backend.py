#!/usr/bin/env python3
import argparse
import json
import time
import urllib.request
from pathlib import Path


def normalize_base_url(url: str) -> str:
    return url.rstrip("/")


def post_json(url: str, payload: object, timeout_sec: float = 10.0):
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


def main():
    parser = argparse.ArgumentParser(description="Stream ML JSONL (PerceptionFrameResult records) to backend /perception.")
    parser.add_argument("--backend", default="http://localhost:8080", help="Backend base URL (default: http://localhost:8080)")
    parser.add_argument("--jsonl", required=True, help="Path to JSONL file (each line has {ts, zones:[...]})")
    parser.add_argument("--speed", type=float, default=10.0, help="Playback speed vs recorded timestamps (default: 10x). Use 0 to send as fast as possible.")
    args = parser.parse_args()

    backend_base = normalize_base_url(args.backend)
    jsonl_path = Path(args.jsonl).resolve()
    if not jsonl_path.exists():
        raise SystemExit(f"JSONL not found: {jsonl_path}")

    print(f"[jsonl] streaming {jsonl_path} -> {backend_base}/perception (speed={args.speed}x)")

    last_ts = None
    sent = 0
    with jsonl_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            record = json.loads(line)
            ts = int(record.get("ts") or int(time.time() * 1000))
            zones = record.get("zones") or []

            if last_ts is not None and args.speed > 0:
                dt_ms = max(0, ts - last_ts)
                time.sleep((dt_ms / 1000.0) / args.speed)
            last_ts = ts

            post_json(f"{backend_base}/perception", {"ts": ts, "frameId": f"jsonl_{ts}", "zones": zones})
            sent += 1

            if sent % 25 == 0:
                print(f"[jsonl] sent {sent} frames...")

    print(f"[jsonl] done (sent {sent} frames)")


if __name__ == "__main__":
    main()

