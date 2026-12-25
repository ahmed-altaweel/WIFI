# Vision Through WiFi — Network Communication Protocol & Schema Contract

This document defines the network-only contract between the two independent applications (**Central Controller** and **Receiver Agent**). Neither application shares code, local filesystems, or runtime processes.

## 1. MQTT Topics & ACLs

All device telemetry and control uses per-device topic namespaces:

| Direction | Topic | QoS | Payload Purpose |
|---|---|---|---|
| Agent → Controller | `vtw/devices/{device_id}/register` | 1 | `device_id`, `hostname`, `ip_address`, `os_info`, `adapter_info`, `mac_address`, `agent_version`, `clock_offset_seconds` |
| Agent → Controller | `vtw/devices/{device_id}/heartbeat` | 1 | `status`, `recording_status`, `active_recording_id`, `active_session_id`, `metrics`, `timestamp`, optional `last_error` |
| Agent → Controller | `vtw/devices/{device_id}/status` | 1 | LWT / clean disconnect `{"status": "Disconnected", "reason": "..."}` |
| Agent → Controller | `vtw/devices/{device_id}/scan_results` | 1 | `scan_id`, `timestamp`, `networks[]` (`ssid`, `bssid`, `rssi_dbm`, `frequency_mhz`, `channel`, `band`, `security`) |
| Controller → Agent | `vtw/devices/{device_id}/command` | 1 | `command_id`, `action` (`scan_networks`, `refresh_info`, `start_recording`, `stop_recording`, `disconnect`), `session_id`, `issued_at`, `payload` |
| Agent → Controller | `vtw/devices/{device_id}/ack` | 1 | `command_id`, `status` (`acknowledged`, `executed`, `failed`), `error`, `recording_id` |
| Agent → Controller | `vtw/devices/{device_id}/events` | 1 | `event` (`recording_started`, `recording_progress`, `recording_stopped`, `upload_error`, `error`), `session_id`, `recording_id`, `measurement_count`, `last_rssi_dbm` |

### Heartbeat Health Metrics & Reconnect Reconciliation (Additive)
- Heartbeat payloads include top-level `active_recording_id` and `active_session_id` (plus `metrics.active_recording_id` fallback) so the Controller reconciles server recording rows against device state after reconnect (controlled by `VTW_RECONCILE_GRACE_SECONDS`, default `5` seconds).
- `metrics` carries optional additive health fields: `clock_source`, `disk_free_bytes`, `upload_queue` (`total`, `pending`, `retry_wait`, `failed`, `completed`, `active`, `current_file`), and `last_upload_error`. Older agents omitting these fields remain fully compatible.
- `upload_error` events (and legacy `error` events prefixed with `Upload failed`) are recorded as upload activity without altering capture recording state (`Recording` / `Stopped`).

### Topic Isolation Rules
- Controller account (`role=controller`) may read/write `vtw/devices/#`.
- Receiver account (`username=device_{device_id}`) may ONLY publish to `vtw/devices/{device_id}/...` and subscribe to `vtw/devices/{device_id}/command`.

## 2. Dynamic Data Schema Contract (`start_recording` payload)

```json
{
  "session_id": "sess-...",
  "recording_id": "rec-...",
  "schema": {
    "schema_id": "vtw-default-rssi-v1",
    "version": 1,
    "name": "Vision Through WiFi - Default RSSI Schema",
    "output_formats": ["CSV"],
    "fields": [
      {
        "name": "Timestamp",
        "label": "Timestamp",
        "data_type": "DateTime",
        "required": true,
        "format": "iso8601_ms",
        "source_type": "system",
        "source_key": "timestamp",
        "is_mandatory": true
      }
    ]
  },
  "output_formats": ["CSV"],
  "networks": [
    {"bssid": "aa:bb:cc:dd:ee:01", "ssid": "AP1", "transmitter_id": "TX1"}
  ],
  "recording_config": {
    "scan_interval_seconds": 0.5,
    "scan_wait_seconds": 0.5,
    "duration_seconds": null,
    "auto_stop": true,
    "record_missing_networks": true,
    "scheduled_start_at": null
  }
}
```

## 3. Authenticated HTTP Upload & Time Sync APIs

Device requests authenticate with `X-Device-ID` and `X-Device-Token` headers:
- `GET /api/time` → `{"utc_iso": "...", "local_iso": "...", "epoch_seconds": ..., "utc_offset_seconds": ..., "timezone_name": "..."}`
- `POST /api/uploads/init` → Returns `upload_id`, `already_completed`, `uploaded_bytes` (resume offset)
- `PUT /api/uploads/{upload_id}/chunk?offset=...` → Appends raw octet-stream chunk
- `POST /api/uploads/{upload_id}/complete` → Verifies SHA-256 checksum and commits file to central storage

## 4. Operator REST, WebSocket & Analytical Contracts

### Header-Only REST Authentication (`P1-10`)
- All operator REST endpoints (`/api/*`, including `/api/processing/runs/{run_id}/media/*` and `/export/*`) require the `Authorization: Bearer <jwt>` request header.
- Query-string tokens (`?token=...`) are rejected on REST endpoints with HTTP `401`.
- Streaming upload limits apply to `/api/processing/datasets-upload` (`VTW_MAX_UPLOAD_BYTES` and `VTW_MAX_DATASET_FILES`, default `32`) and `/api/processing/truth-upload` (`VTW_MAX_UPLOAD_BYTES`), returning HTTP `413` on overflow.

### WebSocket First-Frame Authentication (`/ws`)
- Clients connect to `/ws` without placing tokens in the URL query string and immediately transmit a first JSON text frame within `5.0s`:
  ```json
  {"type": "auth", "token": "<jwt>"}
  ```
- The backend validates the JWT signature, expiration, and active user record (`is_active == true`) before sending the initial `snapshot` frame; invalid/expired/missing auth closes with `1008 Policy Violation`.

### Analytical & Reporting Endpoints
- **Room Profiles:** `GET|POST /api/room-profiles`, `GET|PUT|DELETE /api/room-profiles/{profile_id}`, `POST /api/room-profiles/{profile_id}/duplicate`
- **Quality Check (read-only):** `GET /api/sessions/{session_id}/quality-check?tz=...` and `GET /api/processing/experiments/{experiment_id}/quality-check?target_pipeline=...&tz=...&file_path=...`
- **Live Ground Truth Logger:** `POST /api/sessions/{session_id}/ground-truth` and `GET /api/processing/truth-files?experiment_id=...`
- **Signal Timeline Preview:** `GET /api/processing/experiments/{experiment_id}/signal-preview?tz=...&max_points=...&file_path=...`
- **Run Heatmaps & Exports (reused by Run Comparison & Offline PDF Report):** `GET /api/processing/runs/{run_id}/heatmap?method=...&frame_index=...`, `GET /api/processing/runs/{run_id}/stages/{stage_id}`, `GET /api/processing/runs/{run_id}/media/{rel_path}`
