"""P1-3 regression tests: upload errors stay independent of recording/capture status."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

from agent.config import AgentConfig
from app.core.config import Settings
from app.database.models_orm import DeviceORM, RecordingORM, RecordingSessionORM
from app.main import ServiceContainer
from integration_tests.sim_adapter import create_simulated_agent


def _wait_until(predicate, timeout: float = 10.0, interval: float = 0.15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        val = predicate()
        if val:
            return val
        time.sleep(interval)
    raise AssertionError("Condition timed out")


def test_p1_3_backend_treats_upload_error_and_legacy_upload_failed_as_activity_only(tmp_path: Path):
    data_dir = tmp_path / "data"
    storage_root = tmp_path / "recordings"
    settings = Settings(
        host="127.0.0.1",
        port=0,
        data_dir=data_dir,
        database_url=f"sqlite:///{(data_dir / 'test.db').as_posix()}",
        storage_root=storage_root,
        allowed_storage_roots=[storage_root],
        upload_staging_dir=tmp_path / "staging",
        processing_runs_dir=data_dir / "runs",
        mqtt_enabled=False,
        mqtt_credentials_file=data_dir / "mqtt_creds.json",
    )
    container = ServiceContainer(settings)
    container.bootstrap()
    try:
        with container.db_manager.session() as db:
            db.add(
                DeviceORM(
                    device_id="rx-ev",
                    status="Idle",
                    recording_status="Idle",
                    online=True,
                    token_hash="hash",
                    mqtt_username="u",
                )
            )
            db.add(
                RecordingSessionORM(
                    session_id="sess-ev",
                    name="Event Test",
                    status="Completed",
                    schema_id="vtw-default-rssi-v1",
                    schema_version=1,
                )
            )
            db.flush()
            db.add(
                RecordingORM(
                    recording_id="rec-ev",
                    session_id="sess-ev",
                    device_id="rx-ev",
                    status="Stopped",
                    schema_version=1,
                )
            )
            db.add(
                RecordingORM(
                    recording_id="rec-active",
                    session_id="sess-ev",
                    device_id="rx-ev",
                    status="Recording",
                    schema_version=1,
                )
            )

        # 1. Distinct upload_error event leaves recording Stopped and device Idle
        asyncio.run(
            container.comm_manager._handle_device_event(
                "rx-ev",
                {
                    "event": "upload_error",
                    "recording_id": "rec-ev",
                    "session_id": "sess-ev",
                    "error": "Local file missing for upload: RSSI.csv",
                },
            )
        )
        # 2. Legacy "error" event starting with "Upload failed" also leaves recording Stopped and device Idle
        asyncio.run(
            container.comm_manager._handle_device_event(
                "rx-ev",
                {
                    "event": "error",
                    "recording_id": "rec-ev",
                    "session_id": "sess-ev",
                    "error": "Upload failed (RSSI.csv): connection refused",
                },
            )
        )

        with container.db_manager.session() as db:
            rec = container.comm_manager.session_repo.get_recording(db, "rec-ev")
            dev = container.comm_manager.device_repo.get(db, "rx-ev")
            assert rec is not None and rec.status == "Stopped"
            assert dev is not None and dev.status == "Idle"
            assert dev.recording_status == "Idle"

        recent = container.ws_manager.get_recent_activity(limit=10)
        assert len([a for a in recent if a["event_type"] == "upload_failed"]) == 2

        # 3. Genuine device/capture error marks an active recording and device as Error,
        # while terminal Stopped recordings remain untouched.
        asyncio.run(
            container.comm_manager._handle_device_event(
                "rx-ev",
                {
                    "event": "error",
                    "recording_id": "rec-ev",
                    "session_id": "sess-ev",
                    "error": "Wi-Fi scan failed: adapter unavailable",
                },
            )
        )
        asyncio.run(
            container.comm_manager._handle_device_event(
                "rx-ev",
                {
                    "event": "error",
                    "recording_id": "rec-active",
                    "session_id": "sess-ev",
                    "error": "Wi-Fi scan failed: adapter unavailable",
                },
            )
        )
        with container.db_manager.session() as db:
            rec_stopped = container.comm_manager.session_repo.get_recording(db, "rec-ev")
            rec_active = container.comm_manager.session_repo.get_recording(db, "rec-active")
            dev = container.comm_manager.device_repo.get(db, "rx-ev")
            assert rec_stopped is not None and rec_stopped.status == "Stopped"
            assert rec_active is not None and rec_active.status == "Error"
            assert dev is not None and dev.status == "Error"
    finally:
        container.db_manager.close()


def test_p1_3_agent_publishes_upload_error_event(tmp_path: Path):
    cfg = AgentConfig(
        device_id="rx-agent-ev",
        device_token="tok",
        mqtt_host="127.0.0.1",
        mqtt_port=1883,
        controller_url="http://127.0.0.1:8000",
        local_data_dir=tmp_path / "agent_data",
    )
    agent = create_simulated_agent(cfg)
    published = []
    agent.comm.publish = lambda channel, payload: published.append((channel, payload))

    agent._handle_upload_status("Error", {"error": "Upload failed (RSSI.csv): timeout", "recording_id": "rec-1"})
    assert published == [
        ("events", {"event": "upload_error", "error": "Upload failed (RSSI.csv): timeout", "recording_id": "rec-1"})
    ]


def test_p1_3_live_upload_failure_keeps_recording_stopped(live_stack, tmp_path: Path):
    c = live_stack.client
    prov = c.post("/api/devices/provision", json={"device_id": "rx-p1-3"}).json()
    cfg = AgentConfig(
        device_id="rx-p1-3",
        device_token=prov["device_token"],
        mqtt_host="127.0.0.1",
        mqtt_port=live_stack.mqtt_port,
        controller_url="http://127.0.0.1:9",  # unreachable HTTP upload endpoint while MQTT stays connected
        local_data_dir=tmp_path / "rx_p1_3_data",
        heartbeat_interval_seconds=0.5,
        upload_retry_base_seconds=0.2,
        upload_retry_max_seconds=0.5,
    )
    agent = create_simulated_agent(cfg)
    agent.start()
    try:
        _wait_until(lambda: c.get("/api/devices/rx-p1-3").json()["online"] is True)
        sess = c.post(
            "/api/sessions",
            json={
                "name": "Upload Error Independence",
                "selected_receivers": ["rx-p1-3"],
                "network_selections": {
                    "rx-p1-3": [{"bssid": "aa:bb:cc:dd:ee:01", "ssid": "VTW_TX1_2G", "transmitter_id": "TX1"}]
                },
                "schema_id": "vtw-default-rssi-v1",
                "output_formats": ["CSV"],
                "recording_config": {"scan_interval_seconds": 0.2, "scan_wait_seconds": 0.1},
            },
        ).json()
        sid = sess["session_id"]

        c.post(f"/api/sessions/{sid}/start", json={}).raise_for_status()
        _wait_until(lambda: any(r["measurement_count"] >= 1 for r in c.get(f"/api/sessions/{sid}/recordings").json()))
        c.post(f"/api/sessions/{sid}/stop", json={}).raise_for_status()
        _wait_until(lambda: all(r["status"] == "Stopped" for r in c.get(f"/api/sessions/{sid}/recordings").json()))

        # Wait for at least two upload failure attempts to be reported over MQTT
        _wait_until(lambda: (q := agent.storage.load_upload_queue()) and q[0]["attempts"] >= 2)
        _wait_until(
            lambda: any(
                a["device_id"] == "rx-p1-3" and a["event_type"] in ("upload_failed", "device_error")
                for a in c.get("/api/activity").json()
            )
        )

        # Recording must still be Stopped, device must not be Error, and activity must log upload_failed
        recs = c.get(f"/api/sessions/{sid}/recordings").json()
        assert len(recs) == 1
        assert recs[0]["status"] == "Stopped"
        dev = c.get("/api/devices/rx-p1-3").json()
        assert dev["status"] != "Error"
        assert dev["recording_status"] != "Error"
        assert any(
            a["event_type"] == "upload_failed" and a["device_id"] == "rx-p1-3"
            for a in c.get("/api/activity").json()
        )
    finally:
        agent.stop()
