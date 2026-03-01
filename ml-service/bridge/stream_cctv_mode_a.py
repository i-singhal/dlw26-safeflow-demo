#!/usr/bin/env python3
import argparse
import json
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Tuple

import cv2
import numpy as np


Point = Tuple[int, int]
Polygon = List[Point]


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


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def build_vertical_band_polygons(zone_ids: List[str], width: int, height: int) -> Dict[str, Polygon]:
    n = max(1, len(zone_ids))
    polys: Dict[str, Polygon] = {}
    for i, zid in enumerate(zone_ids):
        x0 = int(round((i / n) * width))
        x1 = int(round(((i + 1) / n) * width))
        polys[zid] = [(x0, 0), (x1, 0), (x1, height), (x0, height)]
    return polys


def polygon_mask(width: int, height: int, poly: Polygon) -> np.ndarray:
    mask = np.zeros((height, width), dtype=np.uint8)
    pts = np.array(poly, dtype=np.int32).reshape((-1, 1, 2))
    cv2.fillPoly(mask, [pts], 255)
    return mask


@dataclass
class ZoneState:
    density_ema: float = 0.0
    anomaly_ema: float = 0.0


def clamp01(x: float) -> float:
    if x != x:
        return 0.0
    return max(0.0, min(1.0, x))


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Mode-A CCTV→Zones streamer: map CCTV frames into predefined analysis zones and "
            "POST PerceptionFrameResult to backend (/perception)."
        )
    )
    parser.add_argument("--backend", default="http://localhost:8080", help="Backend base URL (default: http://localhost:8080)")
    parser.add_argument("--video", default="0", help="Video source: file path or camera index (default: 0)")
    parser.add_argument("--map", dest="map_path", default=str(Path(__file__).resolve().parents[2] / "backend" / "data" / "map.json"), help="Path to backend map.json (default: ../backend/data/map.json)")
    parser.add_argument("--zones", dest="zones_json", default="", help="Optional JSON mapping config (polygons). If omitted, uses vertical bands.")
    parser.add_argument("--fps", type=float, default=2.0, help="Target processing FPS (default: 2)")
    parser.add_argument("--show", action="store_true", help="Show debug window with zone overlays")
    parser.add_argument("--incidents", action="store_true", help="Emit demo incidents when a zone exceeds thresholds")
    parser.add_argument("--incident-cooldown-sec", type=float, default=25.0, help="Minimum seconds between incidents per zone (default: 25)")
    args = parser.parse_args()

    backend_base = normalize_base_url(args.backend)
    map_path = Path(args.map_path).resolve()
    map_data = load_json(map_path)
    map_id = map_data.get("mapId", "unknown_map")
    analysis_zone_ids = [z.get("id") for z in map_data.get("analysisZones", []) if z.get("id")]

    if not analysis_zone_ids:
        raise SystemExit(f"No analysisZones found in {map_path}")

    # Optional: map analysis zones (AZ_*) -> representative routing zones (Z_*) for incident locations.
    incident_zone_for_az: Dict[str, str] = {}
    try:
        repo_root = map_path.parents[2]
        zone_mapping_path = repo_root / "backend" / "data" / "zoneMapping.json"
        if zone_mapping_path.exists():
            zone_mapping = load_json(zone_mapping_path)
            analysis_to_routing = zone_mapping.get("analysisToRouting") or {}
            for az, rz_list in analysis_to_routing.items():
                if isinstance(rz_list, list) and rz_list:
                    incident_zone_for_az[str(az)] = str(rz_list[0])
    except Exception:
        # Best-effort only; if this fails, incidents will use AZ ids.
        incident_zone_for_az = {}

    # Video source
    cap: cv2.VideoCapture
    if args.video.isdigit():
        cap = cv2.VideoCapture(int(args.video))
    else:
        cap = cv2.VideoCapture(args.video)

    if not cap.isOpened():
        raise SystemExit(f"Unable to open video source: {args.video}")

    ok, frame = cap.read()
    if not ok or frame is None:
        raise SystemExit("Unable to read first frame from video source")

    height, width = frame.shape[:2]

    # Zone polygons mapping
    zone_polys: Dict[str, Polygon]
    if args.zones_json:
        cfg = load_json(Path(args.zones_json).resolve())
        polys = cfg.get("polygons") or {}
        zone_polys = {zid: [(int(p[0]), int(p[1])) for p in pts] for zid, pts in polys.items()}
    else:
        zone_polys = build_vertical_band_polygons(analysis_zone_ids, width, height)

    # Precompute masks for fast stats
    zone_masks: Dict[str, np.ndarray] = {}
    for zid in analysis_zone_ids:
        poly = zone_polys.get(zid)
        if not poly or len(poly) < 3:
            # Fallback: whole frame if missing/invalid
            zone_masks[zid] = np.ones((height, width), dtype=np.uint8) * 255
            continue
        zone_masks[zid] = polygon_mask(width, height, poly)

    # Motion/foreground extractors
    bgsub = cv2.createBackgroundSubtractorMOG2(history=200, varThreshold=32, detectShadows=False)
    prev_gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

    zone_state: Dict[str, ZoneState] = {zid: ZoneState() for zid in analysis_zone_ids}
    last_incident_at: Dict[str, int] = {}
    cooldown_ms = int(max(1.0, args.incident_cooldown_sec) * 1000)

    target_period = 1.0 / max(0.1, args.fps)
    next_tick = time.time()

    print(f"[cctv] mapId={map_id} zones={analysis_zone_ids}")
    print(f"[cctv] streaming to {backend_base}/perception @ ~{args.fps:.2f} fps (video={args.video})")

    while True:
        now = time.time()
        if now < next_tick:
            time.sleep(min(0.01, next_tick - now))
            continue
        next_tick = now + target_period

        ok, frame = cap.read()
        if not ok or frame is None:
            break

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

        # Foreground mask (motion proxy)
        fg = bgsub.apply(gray)
        _, fg = cv2.threshold(fg, 200, 255, cv2.THRESH_BINARY)

        # Frame-diff anomaly proxy
        diff = cv2.absdiff(gray, prev_gray)
        prev_gray = gray
        _, diff = cv2.threshold(diff, 20, 255, cv2.THRESH_BINARY)

        zones_payload = []
        debug_lines = []

        t_ms = int(time.time() * 1000)

        for zid in analysis_zone_ids:
            mask = zone_masks[zid]
            area = float(np.count_nonzero(mask))
            if area <= 1:
                continue

            density_raw = float(np.sum((fg > 0) & (mask > 0))) / area
            anomaly_raw = float(np.sum((diff > 0) & (mask > 0))) / area

            st = zone_state[zid]
            # Mild smoothing to reduce flicker in demo
            st.density_ema = 0.75 * st.density_ema + 0.25 * density_raw
            st.anomaly_ema = 0.75 * st.anomaly_ema + 0.25 * anomaly_raw

            density = clamp01(st.density_ema * 1.25)
            anomaly = clamp01(st.anomaly_ema * 1.6)

            zones_payload.append({"zoneId": zid, "density": density, "anomaly": anomaly, "conf": 0.88})
            debug_lines.append(f"{zid}: dens={density:.2f} anom={anomaly:.2f}")

            if args.incidents:
                # Simple heuristic thresholds (tune per camera)
                if density >= 0.70 and anomaly >= 0.35:
                    last = last_incident_at.get(zid)
                    if last is None or (t_ms - last) >= cooldown_ms:
                        incident = {
                            "incidentId": f"INC_{zid}_{t_ms}",
                            "ts": t_ms,
                            "mapId": map_id,
                            "type": "overcrowding",
                            "severity": "warn" if density < 0.85 else "critical",
                            # Prefer routing-zone IDs so backend routing can react.
                            # Fallback to AZ id if mapping isn't available.
                            "loc": {"zoneId": incident_zone_for_az.get(zid, zid)},
                            "conf": 0.85,
                            "routingImpact": {"radius": 25, "hazardPenalty": 15, "isBlocking": False},
                            "status": "open",
                            "description": "Demo: CCTV-triggered crowding detection (Mode A).",
                        }
                        try:
                            post_json(f"{backend_base}/incident", incident)
                            last_incident_at[zid] = t_ms
                            print(f"[cctv] incident sent for {zid} (dens={density:.2f}, anom={anomaly:.2f})")
                        except Exception as e:
                            print(f"[cctv] incident failed: {e}")

        if zones_payload:
            try:
                post_json(f"{backend_base}/perception", {"ts": t_ms, "frameId": f"cctv_{t_ms}", "zones": zones_payload})
            except Exception as e:
                print(f"[cctv] /perception failed: {e}")

        if args.show:
            overlay = frame.copy()
            for zid, poly in zone_polys.items():
                if not poly or len(poly) < 3:
                    continue
                pts = np.array(poly, dtype=np.int32).reshape((-1, 1, 2))
                cv2.polylines(overlay, [pts], isClosed=True, color=(0, 255, 255), thickness=2)

            y = 24
            for line in debug_lines[:10]:
                cv2.putText(overlay, line, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
                y += 26

            cv2.imshow("SafeFlow Mode-A CCTV Streamer", overlay)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                break

    cap.release()
    if args.show:
        cv2.destroyAllWindows()
    print("[cctv] done")


if __name__ == "__main__":
    main()
