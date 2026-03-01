# SafeFlow (DLW26) — Runnable Demo (Mode A)

This repo contains a **runnable end-to-end demo** of SafeFlow:

- `backend/`: Node/TS backend (REST + raw WebSocket) for risk fusion, incidents, and routing
- `frontend/web/`: Staff/controller web UI (React)
- `frontend/mobile/`: User mobile demo app (Expo)
- `ml-service/`: ML pipeline + **Mode A** CCTV→zone mapping bridge scripts

Mode A = the **map/floorplan is known** (zones + routing graph are predefined) and CCTV footage is **mapped into those known zones** to produce `PerceptionFrameResult` frames.

## Quickstart (runnable demo)

### 1) Start backend

```bash
cd backend
npm install
npm run dev
```

Backend defaults to `http://localhost:8080` and WebSocket `ws://localhost:8080`.

### 2) Start staff web UI

```bash
cd frontend/web
npm install
npm start
```

Open `http://localhost:3000`, enter any username/password, then you’ll land on the staff page.

### 3) Send ML perception frames (mock, fastest)

This streams mock `PerceptionFrameResult` frames into the backend and optionally creates incidents to trigger staff assist requests.

```bash
cd ml-service
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-demo.txt
python bridge/send_mock_frames.py --backend http://localhost:8080 --incidents
```

You should see:
- backend broadcasting `risk_update`
- staff UI receiving `assist_request` when incidents are created

## Mode A (CCTV→Zones) streamer

This reads a webcam/video file, computes simple motion-based density/anomaly per zone, and posts frames to `/perception`.

### Webcam, automatic zone mapping (vertical bands)

```bash
cd ml-service
source .venv/bin/activate
python bridge/stream_cctv_mode_a.py --video 0 --show --incidents
```

### Video file, explicit zone polygons

Edit `ml-service/bridge/zones.example.json` to match your camera frame size and zone layout, then:

```bash
cd ml-service
source .venv/bin/activate
python bridge/stream_cctv_mode_a.py --video /path/to/video.mp4 --zones bridge/zones.example.json --show --incidents
```

Press `q` to quit the debug window.

## Optional: run the full ML pipeline (YOLO + anomaly) and stream JSONL

If you want to use the existing ML pipeline (heavier dependencies like `torch`/`ultralytics`), you can:

1) Run inference → JSONL (zone IDs match backend via `zones_mode_a_example.json`)

```bash
cd ml-service
python infer/infer_video.py \
  --video /path/to/video.mp4 \
  --zones zones_mode_a_example.json \
  --out artifacts/infer/video.jsonl
```

2) Stream JSONL into the backend

```bash
cd ml-service
source .venv/bin/activate
python bridge/stream_jsonl_to_backend.py --jsonl artifacts/infer/video.jsonl --backend http://localhost:8080
```

## Mobile demo (optional)

```bash
cd frontend/mobile
npm install
npx expo start
```

If you’re not running everything on the same machine, set:
- `EXPO_PUBLIC_API_BASE_URL`
- `EXPO_PUBLIC_WS_BASE_URL`

## Environment variables

Web:
- `REACT_APP_API_BASE_URL` (default: `http://localhost:8080`)
- `REACT_APP_WS_BASE_URL` (default: `ws://localhost:8080`)

Mobile:
- `EXPO_PUBLIC_API_BASE_URL` (default: `http://<host>:8080`)
- `EXPO_PUBLIC_WS_BASE_URL` (default: `ws://<host>:8080`)
