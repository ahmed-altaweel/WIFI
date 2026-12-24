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

## 5. Logs & Persistence

- Application logs: `central_controller/logs/controller.log` (rotating)
- Database: `central_controller/data/controller.db` (or PostgreSQL via `VTW_DATABASE_URL`)
- Uploaded datasets: `central_controller/data/recordings/` (or configured allowed storage roots)
