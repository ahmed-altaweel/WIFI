"""P6-1 failing-first tests: Receiver health & upload queue metrics across mixed-version agents."""

from __future__ import annotations

import asyncio
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

AGENT_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "central_controller" / "backend"
TESTS_DIR = Path(__file__).resolve().parent
for p in (AGENT_DIR, TESTS_DIR, BACKEND_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from agent.agent import ReceiverAgent  # noqa: E402
from agent.config import AgentConfig  # noqa: E402
from sim_scanner import SimulatedWiFiScannerAdapter  # noqa: E402

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


def _make_settings(tmp_path: Path) -> Settings:
    data_dir = tmp_path / "data"
    storage_root = tmp_path / "recordings"
    return Settings(
        host="127.0.0.1",
        port=0,
        data_dir=data_dir,
        database_url=f"sqlite:///{(data_dir / 'controller.db').as_posix()}",
        storage_root=storage_root,
        allowed_storage_roots=[storage_root],
        upload_staging_dir=tmp_path / "staging",
        processing_runs_dir=data_dir / "runs",
        initial_admin_username="admin",
        initial_admin_password="AdminPassword123!",
        mqtt_enabled=False,
        mqtt_credentials_file=data_dir / "mqtt_creds.json",
    )


def _auth_headers(client: TestClient) -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"username": "admin", "password": "AdminPassword123!"})
    resp.raise_for_status()
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_p6_1_heartbeat_emits_queue_counts_and_upload_error(tmp_path: Path, monkeypatch):
    data_dir = tmp_path / "ReceiverData"
    cfg = AgentConfig(
        device_id="rx-health-01",
        device_token="tok-health",
        controller_url="http://127.0.0.1:8000",
        local_data_dir=data_dir,
        log_file=tmp_path / "logs" / "agent.log",
        heartbeat_interval_seconds=0.05,
    )
    agent = ReceiverAgent(cfg, scanner_adapter=SimulatedWiFiScannerAdapter(jitter_db=0.0))

    # Queue one item and simulate forced-outage retry_wait state + last_error in uploader
    rec_dir = data_dir / "sess-1" / "rec-1"
    rec_dir.mkdir(parents=True, exist_ok=True)
    csv_path = rec_dir / "RSSI.csv"
    csv_path.write_text("a,b\n1,2\n", encoding="utf-8")
    agent.storage.enqueue_upload(
        "sess-1",
        "rec-1",
        {
            "filename": "RSSI.csv",
            "format": "CSV",
            "path": csv_path,
            "checksum": "a" * 64,
            "size_bytes": csv_path.stat().st_size,
        },
    )
    agent.storage.update_upload_item(
        "sess-1",
        "rec-1",
        "RSSI.csv",
        {"status": "retry_wait", "attempts": 2, "next_attempt_ts": time.time() + 60.0},
    )
    with agent.uploader._lock:
        agent.uploader._last_error = "Upload failed (RSSI.csv): forced outage connection refused"

    published: list[tuple[str, dict]] = []
    monkeypatch.setattr(agent.comm, "_connected", True)
    monkeypatch.setattr(type(agent.comm), "is_connected", property(lambda self: True))
    monkeypatch.setattr(agent.device_info, "resync_if_idle", lambda *args, **kwargs: False)
    monkeypatch.setattr(agent.device_info, "get_ip_address", lambda *args, **kwargs: "127.0.0.1")

    def fake_publish(subtopic: str, payload: dict):
        published.append((subtopic, payload))
        if subtopic == "heartbeat" and len([p for t, p in published if t == "heartbeat"]) >= 2:
            agent._stop_event.set()

    monkeypatch.setattr(agent.comm, "publish", fake_publish)

    agent._stop_event.clear()
    agent._heartbeat_loop()

    heartbeats = [p for topic, p in published if topic == "heartbeat"]
    assert len(heartbeats) >= 1
    hb = heartbeats[0]
    metrics = hb["metrics"]

    assert "clock_source" in metrics
    assert metrics.get("disk_free_mb") is not None
    assert "upload_queue" in metrics, "Heartbeat metrics must include upload_queue counts"
    assert metrics["upload_queue"]["retry_wait"] == 1
    assert metrics["upload_queue"]["pending"] == 0
    assert metrics["upload_queue"]["failed"] == 0
    assert metrics["upload_queue"]["completed"] == 0
    assert metrics["upload_queue"]["total"] == 1
    assert metrics.get("last_upload_error") == "Upload failed (RSSI.csv): forced outage connection refused"

    # Also verify get_ui_snapshot exposes matching info consistently
    snap = agent.get_ui_snapshot()
    assert snap["metrics"]["upload_queue"]["retry_wait"] == 1
    assert snap["upload"]["last_error"] == "Upload failed (RSSI.csv): forced outage connection refused"


def test_p6_1_mixed_version_agent_heartbeats_supported_on_controller(tmp_path: Path):
    app = create_app(_make_settings(tmp_path))
    with TestClient(app) as client:
        headers = _auth_headers(client)
        client.post("/api/devices/provision", json={"device_id": "rx-modern"}, headers=headers).raise_for_status()
        client.post("/api/devices/provision", json={"device_id": "rx-legacy"}, headers=headers).raise_for_status()

        dm = app.state.container.device_manager

        async def _send_both():
            await dm.handle_registration("rx-modern", {"device_id": "rx-modern", "agent_version": "1.5.0"})
            await dm.handle_registration("rx-legacy", {"device_id": "rx-legacy", "agent_version": "1.0.0"})
            await dm.handle_heartbeat(
                "rx-modern",
                {
                    "status": "Idle",
                    "recording_status": "Idle",
                    "metrics": {
                        "clock_source": "controller_http",
                        "clock_offset_seconds": -0.004,
                        "disk_free_mb": 4096.2,
                        "upload_queue": {"total": 3, "pending": 1, "retry_wait": 1, "failed": 0, "completed": 1},
                        "last_upload_error": "Upload failed (RSSI.csv): temporary outage",
                    },
                },
            )
            await dm.handle_heartbeat(
                "rx-legacy",
                {
                    "status": "Idle",
                    "recording_status": "Idle",
                    "metrics": {"cpu_percent": 15.0},
                },
            )

        asyncio.run(_send_both())

        devices = {d["device_id"]: d for d in client.get("/api/devices", headers=headers).json()}
        assert devices["rx-modern"]["metrics"]["upload_queue"]["pending"] == 1
        assert devices["rx-modern"]["metrics"]["upload_queue"]["retry_wait"] == 1
        assert devices["rx-modern"]["metrics"]["last_upload_error"] == "Upload failed (RSSI.csv): temporary outage"

        assert "upload_queue" not in devices["rx-legacy"]["metrics"]
        assert "clock_source" not in devices["rx-legacy"]["metrics"]
        assert "disk_free_mb" not in devices["rx-legacy"]["metrics"]
