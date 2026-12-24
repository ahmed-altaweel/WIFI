"""P2-2 regression tests: reconnect reconciliation, pending-stop intent, and safeguards."""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from agent.config import AgentConfig
from app.core.config import Settings
from app.main import ServiceContainer
from app.models.session import ReceiverNetworkTarget, SessionCreate, SessionStartRequest, SessionStopRequest
from integration_tests.sim_adapter import create_simulated_agent


def _wait_until(predicate, timeout: float = 10.0, interval: float = 0.15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        val = predicate()
        if val:
            return val
        time.sleep(interval)
    raise AssertionError("Condition timed out")


def _make_container(tmp_path: Path, grace_seconds: int = 2) -> ServiceContainer:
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
        command_timeout_seconds=2,
        heartbeat_timeout_seconds=2,
        reconcile_grace_seconds=grace_seconds,
        mqtt_credentials_file=data_dir / "mqtt_creds.json",
    )
    container = ServiceContainer(settings)
    container.bootstrap()
    return container


def _setup_online_session_recording(container: ServiceContainer, device_id: str = "rx-rec-1"):
    container.device_manager.provision_device(device_id)
    asyncio.run(
        container.device_manager.handle_registration(
            device_id, {"hostname": "h1", "ip_address": "10.0.0.5", "adapter_info": "wlan0"}
        )
    )
    sess = container.session_manager.create_session(
        SessionCreate(
            name="Reconcile Session",
            selected_receivers=[device_id],
            network_selections={device_id: [ReceiverNetworkTarget(bssid="11:22:33:44:55:66", ssid="AP")]},
            schema_id="vtw-default-rssi-v1",
        )
    )
    container.mqtt_client.publish_command = lambda _dev, _msg: True
    start_res = asyncio.run(container.session_manager.start_session(sess.session_id, SessionStartRequest()))
    rec_id = start_res["recordings"][0]["recording_id"]
    asyncio.run(
        container.comm_manager._handle_device_event(
            device_id,
            {"event": "recording_started", "session_id": sess.session_id, "recording_id": rec_id},
        )
    )
    return sess.session_id, rec_id


def test_p2_2_offline_stop_resends_stop_on_reconnect_heartbeat_including_legacy_metrics(tmp_path: Path):
    container = _make_container(tmp_path, grace_seconds=1)
    try:
        sid, rec_id = _setup_online_session_recording(container, "rx-off-stop")

        # Device disconnects while recording
        asyncio.run(container.device_manager.handle_disconnect_event("rx-off-stop", reason="network cut"))

        # Admin stops session while device is offline -> server marks Stopped and records stop intent
        stop_res = asyncio.run(container.session_manager.stop_session(sid, SessionStopRequest()))
        assert stop_res["session"]["status"] == "Completed"
        with container.db_manager.session() as db:
            intent = container.session_manager.repo.get_stop_intent(db, rec_id)
            assert intent is not None

        # Agent reconnects and sends legacy-style heartbeat (active_recording_id only inside metrics)
        dispatched = []
        container.mqtt_client.publish_command = lambda dev, msg: dispatched.append((dev, msg)) or True
        asyncio.run(
            container.device_manager.handle_heartbeat(
                "rx-off-stop",
                {
                    "status": "Recording",
                    "recording_status": "Recording",
                    "metrics": {"active_recording_id": rec_id, "active_session_id": sid},
                },
            )
        )
        assert len(dispatched) == 1
        assert dispatched[0][0] == "rx-off-stop"
        assert dispatched[0][1]["action"] == "stop_recording"
        assert dispatched[0][1]["payload"]["recording_id"] == rec_id

        # Once agent stops (even if recording_stopped event was lost and only Idle heartbeat arrives),
        # intent must be cleared!
        asyncio.run(
            container.device_manager.handle_heartbeat(
                "rx-off-stop",
                {
                    "status": "Idle",
                    "recording_status": "Idle",
                    "active_recording_id": None,
                    "metrics": {"active_recording_id": None},
                },
            )
        )
        with container.db_manager.session() as db:
            assert container.session_manager.repo.get_stop_intent(db, rec_id) is None
    finally:
        container.db_manager.close()


def test_p2_2_missed_stop_event_closes_stale_recording_after_grace_period(tmp_path: Path):
    container = _make_container(tmp_path, grace_seconds=2)
    try:
        sid, rec_id = _setup_online_session_recording(container, "rx-stale-rec")

        # Within grace period (< 2s since recording_started), an Idle heartbeat must NOT prematurely close
        asyncio.run(
            container.device_manager.handle_heartbeat(
                "rx-stale-rec",
                {"status": "Idle", "recording_status": "Idle", "active_recording_id": None, "metrics": {}},
            )
        )
        assert container.session_manager.list_recordings(sid)[0].status == "Recording"

        # Backdate recording timestamps beyond grace period -> stale row closes cleanly
        with container.db_manager.session() as db:
            rec = container.session_manager.repo.get_recording(db, rec_id)
            assert rec is not None
            rec.started_at = datetime.now(timezone.utc) - timedelta(seconds=10)
            rec.last_reading_at = datetime.now(timezone.utc) - timedelta(seconds=10)
            db.flush()

        asyncio.run(
            container.device_manager.handle_heartbeat(
                "rx-stale-rec",
                {"status": "Idle", "recording_status": "Idle", "active_recording_id": None, "metrics": {}},
            )
        )
        recs = container.session_manager.list_recordings(sid)
        sess = container.session_manager.get_session(sid)
        assert recs[0].status == "Stopped"
        assert sess is not None and sess.status == "Completed"
    finally:
        container.db_manager.close()


def test_p2_2_scheduled_recording_never_closed_as_stale_before_scheduled_time(tmp_path: Path):
    container = _make_container(tmp_path, grace_seconds=1)
    try:
        container.device_manager.provision_device("rx-sched")
        asyncio.run(
            container.device_manager.handle_registration(
                "rx-sched", {"hostname": "h1", "ip_address": "10.0.0.5", "adapter_info": "wlan0"}
            )
        )
        future_start = datetime.now(timezone.utc) + timedelta(minutes=5)
        from app.models.session import RecordingConfig

        sess = container.session_manager.create_session(
            SessionCreate(
                name="Scheduled Guard Session",
                selected_receivers=["rx-sched"],
                network_selections={"rx-sched": [ReceiverNetworkTarget(bssid="11:22:33:44:55:66", ssid="AP")]},
                schema_id="vtw-default-rssi-v1",
                recording_config=RecordingConfig(scheduled_start_at=future_start),
            )
        )
        container.mqtt_client.publish_command = lambda _dev, _msg: True
        start_res = asyncio.run(container.session_manager.start_session(sess.session_id, SessionStartRequest()))
        cmd_id = start_res["recordings"][0]["command_id"]
        asyncio.run(
            container.comm_manager._handle_command_ack(
                "rx-sched", {"command_id": cmd_id, "status": "executed"}
            )
        )
        assert container.session_manager.list_recordings(sess.session_id)[0].status == "Scheduled"

        # Even if heartbeat arrives with Idle / active_recording_id=None (e.g. older agent),
        # a future scheduled recording must NOT be closed as stale!
        asyncio.run(
            container.device_manager.handle_heartbeat(
                "rx-sched",
                {"status": "Idle", "recording_status": "Idle", "active_recording_id": None, "metrics": {}},
            )
        )
        assert container.session_manager.list_recordings(sess.session_id)[0].status == "Scheduled"
        assert container.session_manager.get_session(sess.session_id).status == "Scheduled"
    finally:
        container.db_manager.close()


def test_p2_2_orphan_or_timed_out_active_recording_on_agent_gets_stopped_and_heartbeat_exposes_top_level_id(
    live_stack, tmp_path: Path
):
    c = live_stack.client
    prov = c.post("/api/devices/provision", json={"device_id": "rx-reconcile-live"}).json()
    cfg = AgentConfig(
        device_id="rx-reconcile-live",
        device_token=prov["device_token"],
        mqtt_host="127.0.0.1",
        mqtt_port=live_stack.mqtt_port,
        controller_url=live_stack.base_url,
        local_data_dir=tmp_path / "rx_reconcile_live",
        heartbeat_interval_seconds=0.4,
    )
    agent = create_simulated_agent(cfg)
    published_hbs = []
    orig_publish = agent.comm.publish

    def _spy_publish(channel, payload):
        if channel == "heartbeat":
            published_hbs.append(payload)
        return orig_publish(channel, payload)

    agent.comm.publish = _spy_publish
    agent.start()
    try:
        _wait_until(lambda: c.get("/api/devices/rx-reconcile-live").json()["online"] is True)
        sess = c.post(
            "/api/sessions",
            json={
                "name": "Live Reconcile",
                "selected_receivers": ["rx-reconcile-live"],
                "network_selections": {
                    "rx-reconcile-live": [{"bssid": "aa:bb:cc:dd:ee:01", "ssid": "VTW_TX1_2G", "transmitter_id": "TX1"}]
                },
                "schema_id": "vtw-default-rssi-v1",
                "output_formats": ["CSV"],
                "recording_config": {"scan_interval_seconds": 0.2, "scan_wait_seconds": 0.1},
            },
        ).json()
        sid = sess["session_id"]
        c.post(f"/api/sessions/{sid}/start", json={}).raise_for_status()
        _wait_until(
            lambda: any(r["status"] == "Recording" for r in c.get(f"/api/sessions/{sid}/recordings").json())
        )

        # Confirm agent heartbeat includes top-level active_recording_id
        _wait_until(lambda: any(hb.get("active_recording_id") for hb in published_hbs))
        rec_id = c.get(f"/api/sessions/{sid}/recordings").json()[0]["recording_id"]

        # Simulate network cut on server side (mark device offline), then stop session while offline
        asyncio.run(
            live_stack.app.state.container.device_manager.handle_disconnect_event("rx-reconcile-live", "cut")
        )
        c.post(f"/api/sessions/{sid}/stop", json={}).raise_for_status()
        assert c.get(f"/api/sessions/{sid}").json()["status"] == "Completed"
        # Agent was never told to stop while marked offline, so agent is still recording
        assert agent.recording_manager.active_recording_id == rec_id

        # Next agent heartbeat triggers backend reconnect reconciliation -> resends stop_recording -> agent stops!
        _wait_until(lambda: agent.recording_manager.status == "Idle", timeout=10.0)
        assert agent.recording_manager.active_recording_id is None
        _wait_until(
            lambda: (
                (r := c.get(f"/api/sessions/{sid}/recordings").json()[0])["status"] == "Stopped"
                and r["measurement_count"] >= 1
            ),
            timeout=10.0,
        )
    finally:
        agent.stop()
