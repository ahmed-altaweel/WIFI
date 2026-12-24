"""P2-1 regression tests: unified command, recording, and session state machine."""

from __future__ import annotations

import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings  # noqa: E402
from app.database.models_orm import CommandORM, RecordingORM, RecordingSessionORM  # noqa: E402
from app.main import ServiceContainer, create_app  # noqa: E402


def _make_settings(tmp_path: Path) -> Settings:
    data_dir = tmp_path / "data"
    storage_root = tmp_path / "recordings"
    return Settings(
        host="127.0.0.1",
        port=0,
        data_dir=data_dir,
        database_url=f"sqlite:///{(data_dir / 'test.db').as_posix()}",
        storage_root=storage_root,
        allowed_storage_roots=[storage_root],
        upload_staging_dir=tmp_path / "staging",
        processing_runs_dir=data_dir / "runs",
        initial_admin_username="admin",
        initial_admin_password="AdminPassword123!",
        mqtt_enabled=False,
        command_timeout_seconds=3,
        mqtt_credentials_file=data_dir / "mqtt_creds.json",
    )


def _setup_container_with_online_device(tmp_path: Path, device_id: str = "rx-sm-1") -> ServiceContainer:
    container = ServiceContainer(_make_settings(tmp_path))
    container.bootstrap()
    container.device_manager.provision_device(device_id)
    asyncio.run(
        container.device_manager.handle_registration(
            device_id,
            {"hostname": "host1", "ip_address": "10.0.0.2", "adapter_info": "wlan0"},
        )
    )
    return container


def _create_session(container: ServiceContainer, device_id: str = "rx-sm-1", name: str = "SM Session"):
    from app.models.session import ReceiverNetworkTarget, SessionCreate

    return container.session_manager.create_session(
        SessionCreate(
            name=name,
            selected_receivers=[device_id],
            network_selections={device_id: [ReceiverNetworkTarget(bssid="11:22:33:44:55:66", ssid="AP")]},
            schema_id="vtw-default-rssi-v1",
        )
    )


def test_p2_1_persist_before_publish_prevents_fast_ack_loss(tmp_path: Path):
    container = _setup_container_with_online_device(tmp_path, "rx-fast-ack")
    try:
        saw_row_in_db = []
        loop = asyncio.new_event_loop()

        def _instant_ack_publish(device_id: str, payload: dict) -> bool:
            cmd_id = payload["command_id"]
            with container.db_manager.session() as db:
                row = container.comm_manager.cmd_repo.get(db, cmd_id)
                saw_row_in_db.append(row is not None and row.status == "pending")
            # Simulate ultra-fast agent ACK arriving before publish_command even returns
            loop.run_until_complete(
                container.comm_manager._handle_command_ack(
                    device_id, {"command_id": cmd_id, "status": "executed"}
                )
            )
            return True

        container.mqtt_client.publish_command = _instant_ack_publish
        try:
            res = container.comm_manager.send_command("rx-fast-ack", "refresh_info", {})
        finally:
            loop.close()

        assert saw_row_in_db == [True]
        assert res.status == "executed"
        with container.db_manager.session() as db:
            persisted = container.comm_manager.cmd_repo.get(db, res.command_id)
            assert persisted is not None and persisted.status == "executed"
    finally:
        container.db_manager.close()


def test_p2_1_broker_down_marks_start_failed_and_retry_creates_new_dispatch(tmp_path: Path):
    from app.models.session import SessionStartRequest

    container = _setup_container_with_online_device(tmp_path, "rx-broker-down")
    try:
        sess = _create_session(container, "rx-broker-down")
        container.mqtt_client.publish_command = lambda _dev, _msg: False

        res1 = asyncio.run(container.session_manager.start_session(sess.session_id, SessionStartRequest()))
        assert res1["session"]["status"] == "Error"
        assert res1["recordings"][0]["status"] == "Error"
        rec_id_1 = res1["recordings"][0]["recording_id"]
        cmd_id_1 = res1["recordings"][0]["command_id"]
        assert "rx-broker-down" in res1["failed_devices"]

        with container.db_manager.session() as db:
            cmd1 = container.comm_manager.cmd_repo.get(db, cmd_id_1)
            assert cmd1 is not None and cmd1.status == "failed"

        # Broker recovers -> retry start_session must create a NEW recording_id & command_id
        published = []
        container.mqtt_client.publish_command = lambda dev, msg: published.append((dev, msg)) or True
        res2 = asyncio.run(container.session_manager.start_session(sess.session_id, SessionStartRequest()))
        assert res2["session"]["status"] == "Configuring"
        active_rec = next(r for r in res2["recordings"] if r["status"] == "Configuring")
        assert active_rec["recording_id"] != rec_id_1
        assert active_rec["command_id"] != cmd_id_1
        assert len(published) == 1
    finally:
        container.db_manager.close()


def test_p2_1_acknowledged_timeout_updates_recording_and_session_and_rejects_late_events(tmp_path: Path):
    from app.models.session import SessionStartRequest

    container = _setup_container_with_online_device(tmp_path, "rx-ack-timeout")
    try:
        sess = _create_session(container, "rx-ack-timeout")
        container.mqtt_client.publish_command = lambda _dev, _msg: True

        start_res = asyncio.run(container.session_manager.start_session(sess.session_id, SessionStartRequest()))
        rec_id = start_res["recordings"][0]["recording_id"]
        cmd_id = start_res["recordings"][0]["command_id"]

        # Agent sends "acknowledged" but crashes before "executed"
        asyncio.run(
            container.comm_manager._handle_command_ack(
                "rx-ack-timeout", {"command_id": cmd_id, "status": "acknowledged"}
            )
        )
        with container.db_manager.session() as db:
            cmd = container.comm_manager.cmd_repo.get(db, cmd_id)
            assert cmd is not None and cmd.status == "acknowledged"
            cmd.timeout_at = datetime.now(timezone.utc) - timedelta(seconds=5)
            db.flush()

        timed_out = asyncio.run(container.comm_manager.sweep_command_timeouts())
        assert cmd_id in timed_out

        # Recording and session must move out of Configuring -> Error
        sess_after = container.session_manager.get_session(sess.session_id)
        recs_after = container.session_manager.list_recordings(sess.session_id)
        assert sess_after is not None and sess_after.status == "Error"
        assert recs_after[0].status == "Error"

        # Late ACK and late recording_started/progress must NOT reopen terminal states
        asyncio.run(
            container.comm_manager._handle_command_ack(
                "rx-ack-timeout", {"command_id": cmd_id, "status": "executed"}
            )
        )
        asyncio.run(
            container.comm_manager._handle_device_event(
                "rx-ack-timeout",
                {"event": "recording_started", "session_id": sess.session_id, "recording_id": rec_id},
            )
        )
        asyncio.run(
            container.comm_manager._handle_device_event(
                "rx-ack-timeout",
                {
                    "event": "recording_progress",
                    "session_id": sess.session_id,
                    "recording_id": rec_id,
                    "measurement_count": 5,
                },
            )
        )

        with container.db_manager.session() as db:
            cmd_final = container.comm_manager.cmd_repo.get(db, cmd_id)
            rec_final = container.session_manager.repo.get_recording(db, rec_id)
            sess_final = container.session_manager.repo.get_session(db, sess.session_id)
            assert cmd_final is not None and cmd_final.status == "timed_out"
            assert rec_final is not None and rec_final.status == "Error"
            assert rec_final.measurement_count == 0
            assert sess_final is not None and sess_final.status == "Error"
    finally:
        container.db_manager.close()


def test_p2_1_block_edits_while_active_and_prevent_cross_session_device_overlap(tmp_path: Path):
    import pytest
    from app.models.session import SessionStartRequest, SessionStopRequest, SessionUpdate

    container = _setup_container_with_online_device(tmp_path, "rx-busy")
    try:
        container.mqtt_client.publish_command = lambda _dev, _msg: True
        sess_a = _create_session(container, "rx-busy", name="Session A")
        sess_b = _create_session(container, "rx-busy", name="Session B")

        # Start Session A -> Configuring
        start_a = asyncio.run(container.session_manager.start_session(sess_a.session_id, SessionStartRequest()))
        assert start_a["session"]["status"] == "Configuring"

        # Edits must be blocked while Configuring (not only Recording!)
        with pytest.raises(ValueError):
            container.session_manager.update_session(sess_a.session_id, SessionUpdate(name="Edited Too Early"))

        # Starting Session B on the same active device must be rejected
        with pytest.raises(ValueError):
            asyncio.run(container.session_manager.start_session(sess_b.session_id, SessionStartRequest()))

        # Duplicate start on Session A while active must be idempotent (reuse active recording, no second publish)
        published_extra = []
        container.mqtt_client.publish_command = lambda dev, msg: published_extra.append((dev, msg)) or True
        dup_a = asyncio.run(container.session_manager.start_session(sess_a.session_id, SessionStartRequest()))
        assert dup_a["recordings"][0]["recording_id"] == start_a["recordings"][0]["recording_id"]
        assert published_extra == []

        # Stop Session A -> Stopping (edits still blocked while Stopping)
        stop_1 = asyncio.run(container.session_manager.stop_session(sess_a.session_id, SessionStopRequest()))
        assert stop_1["session"]["status"] == "Stopping"
        assert len(stop_1["commands"]) == 1
        with pytest.raises(ValueError):
            container.session_manager.update_session(sess_a.session_id, SessionUpdate(name="Edited While Stopping"))

        # Double stop while stop command is active -> idempotent, no second stop command
        stop_2 = asyncio.run(container.session_manager.stop_session(sess_a.session_id, SessionStopRequest()))
        assert len(stop_2["commands"]) == 0

        # Simulate stop command timeout -> moves Stopping -> Stopped and Completed (no permanent Stopping)
        stop_cmd_id = stop_1["commands"][0]["command_id"]
        with container.db_manager.session() as db:
            cmd = container.comm_manager.cmd_repo.get(db, stop_cmd_id)
            assert cmd is not None
            cmd.timeout_at = datetime.now(timezone.utc) - timedelta(seconds=5)
            db.flush()
        asyncio.run(container.comm_manager.sweep_command_timeouts())

        sess_a_done = container.session_manager.get_session(sess_a.session_id)
        recs_a_done = container.session_manager.list_recordings(sess_a.session_id)
        assert sess_a_done is not None and sess_a_done.status == "Completed"
        assert recs_a_done[0].status == "Stopped"

        # Now Session A can be edited and Session B can start
        edited = container.session_manager.update_session(sess_a.session_id, SessionUpdate(name="Edited Safe"))
        assert edited.name == "Edited Safe"
        start_b = asyncio.run(container.session_manager.start_session(sess_b.session_id, SessionStartRequest()))
        assert start_b["session"]["status"] == "Configuring"
    finally:
        container.db_manager.close()


def test_p2_1_empty_session_reconcile_never_marks_error(tmp_path: Path):
    container = _setup_container_with_online_device(tmp_path, "rx-empty-sess")
    try:
        sess = _create_session(container, "rx-empty-sess", name="Empty Draft")
        with container.db_manager.session() as db:
            reconciled = container.session_manager.repo.reconcile_session_status(db, sess.session_id)
            assert reconciled is not None
            assert reconciled.status == "Draft"
    finally:
        container.db_manager.close()
