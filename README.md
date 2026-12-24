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

- **[`docs/PROTOCOL_CONTRACT.md`](docs/PROTOCOL_CONTRACT.md)** — Network protocol, MQTT topic ACLs, Data Schema JSON contract, and HTTP upload API specification.
- **`receiver_agent/tests/`** — Standalone unit tests for the Receiver Agent.
- **`integration_tests/`** — Cross-application integration tests verifying end-to-end communication over live MQTT + HTTP.
