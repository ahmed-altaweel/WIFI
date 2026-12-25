# Vision Through WiFi — Distributed RSSI Acquisition System

> **للدليل العربي الكامل (خطوات العمل، آلية التشغيل، وشروط إضافة الأجهزة):** راجع [`README_AR.md`](README_AR.md).

This workspace contains **two completely independent applications** communicating exclusively over authenticated MQTT, HTTP/REST, and WebSocket protocols:

1. **[`central_controller/`](central_controller/README.md)** — **Central Controller Application**
   - Runs exclusively on the central computer.
   - Contains its own FastAPI backend (`central_controller/backend/`), React + Vite web frontend (`central_controller/frontend/`), MQTT broker (`central_controller/mqtt_broker/`), scripts, configuration, and logging.
2. **[`receiver_agent/`](receiver_agent/README.md)** — **Receiver Agent Application**
   - Standalone background Python application installed independently on each Windows or Linux receiver computer.
   - Has zero dependency on the Central Controller codebase, frontend, or local filesystem.

## Protocol & Testing

- **[`docs/PROTOCOL_CONTRACT.md`](docs/PROTOCOL_CONTRACT.md)** — Network protocol, MQTT topic ACLs, Data Schema JSON contract, header-only REST auth, WebSocket first-frame auth, and HTTP upload/analytical APIs.
- **[`docs/PROCESSING_PIPELINES.md`](docs/PROCESSING_PIPELINES.md)** — Protected scientific processing pipelines (`Pipeline A: V5` and `Pipeline B: Comprehensive`) and regression baseline inventory.
- **`central_controller/backend/tests/`** — Backend unit, security, Stage 4A analytical, and 10 golden localization regression tests.
- **`central_controller/frontend/tests/`** — Frontend unit & component tests (including Stage 2 UX, Stage 3 Arabic RTL localization, Stage 4A, and Stage 4B Run Comparison & Offline Arabic PDF Report).
- **`receiver_agent/tests/`** — Standalone unit tests & acquisition byte-parity baselines for the Receiver Agent.
- **`integration_tests/`** — Cross-application integration tests verifying end-to-end communication over live MQTT + HTTP.

## Key Capabilities

- **Distributed Acquisition & Resilient Recovery:** Remote Wi-Fi RSSI recording, crash-safe JSON disk journaling and orphan recovery, chunked SHA-256 uploads, reconnect reconciliation (`VTW_RECONCILE_GRACE_SECONDS`), and live device health telemetry (`upload_queue`, `clock_source`, `disk_free_bytes`, `last_upload_error`).
- **Hardened Authentication & Provisioning:** Header-only REST JWT (`Authorization: Bearer`), WebSocket first-frame auth (`{"type":"auth","token":"..."}`), login attempt throttling, log token redaction, and LAN address advertisement (`VTW_ADVERTISED_HOST`, `VTW_ADVERTISED_URL`).
- **Analytical & Offline Reporting Suite:** Reusable Room Profiles (`/api/room-profiles`), Post-Recording Quality Checker (`min_valid_links=18` readiness), Live Click-to-Map Ground Truth Logger, Side-by-Side Run Comparison (`Run A` vs `Run B` config diff, metrics delta, and synchronized Inferno heatmaps), and Offline Arabic Print-to-PDF Report (`تقرير PDF عربي`) with prominent inference-limitations documentation.
