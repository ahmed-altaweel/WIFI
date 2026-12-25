# Vision Through WiFi — Central Controller Application

The **Central Controller** is a standalone server and web management application designed to run exclusively on the central computer. It manages remote Receiver Agents over MQTT and HTTP/WebSocket without performing local RSSI acquisition on behalf of receivers.

The **authenticated MQTT broker is embedded directly inside the Central Controller backend** by default (`VTW_MQTT_EMBEDDED=true`), so you do **not** need to run a separate MQTT server process. (For external Eclipse Mosquitto in large deployments, set `VTW_MQTT_EMBEDDED=false` in `backend/.env` and use the configs in `mqtt_broker/`.)

## Directory Structure

```
central_controller/
├── backend/          FastAPI REST API, embedded MQTT 3.1.1 broker, WebSocket server, SQLAlchemy persistence
├── frontend/         React + Vite + Lucide React management dashboard
├── mqtt_broker/      Optional external Mosquitto configs/ACLs (mosquitto.conf, mosquitto.acl)
└── scripts/          Independent installation and startup scripts
```

## 1. Prerequisites

- Python 3.11+
- Node.js 20+ (`npm`)

## 2. Independent Installation (Windows Central Computer)

From inside `central_controller/`:

```powershell
.\scripts\install.ps1
```

Optional: copy `backend\.env.example` to `backend\.env` and customize ports, storage directories, or database URL (`VTW_DATABASE_URL` for PostgreSQL).

## 3. Running the Central Controller

Open two terminals inside `central_controller/`:

1. **Start Backend API + Embedded MQTT Broker** (listens on HTTP `8000` and MQTT `1883` automatically):
   ```powershell
   .\scripts\start_backend.ps1
   ```
2. **Start Web Frontend:**
   ```powershell
   .\scripts\start_frontend.ps1
   ```

Access the application from the central computer (`http://localhost:5173`) or from any device on the local network (`http://<CENTRAL_IP>:5173`).

## 4. Firewall Ports (Central Computer)

| Port | Protocol | Purpose |
|---|---|---|
| `5173` | TCP | Web Frontend |
| `8000` | TCP | Controller FastAPI, WebSocket (`/ws`), Receiver HTTP Uploads (`/api/uploads/*`) |
| `1883` | TCP | Embedded MQTT Broker |

```powershell
New-NetFirewallRule -DisplayName "VTW Controller API (8000)" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow
New-NetFirewallRule -DisplayName "VTW MQTT Broker (1883)" -Direction Inbound -Protocol TCP -LocalPort 1883 -Action Allow
New-NetFirewallRule -DisplayName "VTW Web Frontend (5173)" -Direction Inbound -Protocol TCP -LocalPort 5173 -Action Allow
```

## 5. Logs, Security & Environment Variables

- Application logs: `central_controller/logs/controller.log` (rotating, with automatic Bearer/JWT redaction)
- Database: `central_controller/data/controller.db` (or PostgreSQL via `VTW_DATABASE_URL`, with UTC-aware timestamps)
- Uploaded datasets: `central_controller/data/recordings/` (or configured allowed storage roots)
- Processing outputs: `central_controller/data/processing_runs/` (configurable via `VTW_PROCESSING_RUNS_DIR`)

### Important Environment Variables (`backend/.env`)
- **`VTW_ADVERTISED_HOST` / `VTW_ADVERTISED_URL`**: Optional LAN hostname/IP and controller HTTP URL embedded into newly provisioned device JSONs when requests traverse a local dev proxy or bind on loopback (`VTW_MQTT_HOST` stays intact for the controller's own MQTT client).
- **`VTW_RECONCILE_GRACE_SECONDS`** (default `5`): Grace period after device reconnect before stale server recording rows are closed if the agent's heartbeat confirms capture stopped.
- **`VTW_MAX_DATASET_FILES`** (default `32`): Maximum CSV files accepted in one `/api/processing/datasets-upload` request (enforced alongside `VTW_MAX_UPLOAD_BYTES` streaming limits returning HTTP `413`).
- **Authentication:** REST endpoints require `Authorization: Bearer <token>` headers only (`?token=` query params return `401`). WebSocket `/ws` authenticates via the first JSON frame `{"type":"auth","token":"<jwt>"}` within 5 seconds.

## 6. Processing & Analytical Features

- **Room Profiles (`/api/room-profiles`):** Save, duplicate, update, and reuse room dimensions, `TX`/`RX` coordinates, and optional pipeline presets.
- **Post-Recording Quality Check:** Vectorized read-only assessment on sessions (`GET /api/sessions/{session_id}/quality-check`) and experiments (`GET /api/processing/experiments/{experiment_id}/quality-check`) flagging missing rates, stuck links, weak links, and Pipeline B `min_valid_links=18` readiness.
- **Live Ground Truth Click-to-Map Logger:** Synchronized with `/api/time` during active `Recording` sessions to log person coordinates and export dual-pipeline Ground Truth CSVs (`POST /api/sessions/{session_id}/ground-truth`).
- **Side-by-Side Run Comparison (`مقارنة تشغيلين`):** Compare any two completed runs (`Run A` vs `Run B`) across configuration diffs, metric deltas, and synchronized Inferno heatmaps without backend recalculation.
- **Offline Arabic PDF Report (`تقرير PDF عربي`):** Print-to-PDF view using locally bundled `@fontsource/ibm-plex-sans-arabic` & `@fontsource/jetbrains-mono` fonts, header-only media fetches, 2× high-contrast canvas snapshots, and a prominent `"حدود الاستنتاج والقيود المنهجية"` section.
