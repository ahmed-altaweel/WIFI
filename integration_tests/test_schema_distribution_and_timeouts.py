"""Tests for Schema Distribution Validation Errors, Command Timeouts, and Authenticated WebSockets."""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from websockets.sync.client import connect as ws_connect

from agent.config import AgentConfig
from integration_tests.sim_adapter import create_simulated_agent


def test_agent_rejects_invalid_schema_and_reports_error(live_stack, tmp_path: Path):
    c = live_stack.client
    prov = c.post("/api/devices/provision", json={"device_id": "rx-bad-schema"}).json()
    cfg = AgentConfig(
        device_id="rx-bad-schema",
        device_token=prov["device_token"],
        mqtt_host="127.0.0.1",
        mqtt_port=live_stack.mqtt_port,
        controller_url=live_stack.base_url,
        local_data_dir=tmp_path / "rx_bad_schema",
        heartbeat_interval_seconds=1.0,
    )
    agent = create_simulated_agent(cfg)
    agent.start()
    try:
        deadline = time.time() + 8.0
        while time.time() < deadline:
            if c.get("/api/devices/rx-bad-schema").json()["online"]:
                break
            time.sleep(0.1)

        # Send start_recording directly with an invalid schema (unsupported field type)
        cmd = live_stack.app.state.container.comm_manager.send_command(
            device_id="rx-bad-schema",
            action="start_recording",
            payload={
                "session_id": "sess-invalid",
                "recording_id": "rec-invalid",
                "schema": {
                    "schema_id": "bad",
                    "version": 1,
                    "name": "Bad",
                    "output_formats": ["CSV"],
                    "fields": [
                        {"name": "X", "label": "X", "data_type": "INVALID_TYPE", "required": True}
                    ],
                },
                "networks": [{"bssid": "aa:bb:cc:dd:ee:01", "ssid": "AP"}],
            },
        )

        # Wait for agent to report failed ack
        deadline = time.time() + 6.0
        cmd_state = None
        while time.time() < deadline:
            cmds = c.get("/api/devices/commands/recent").json()
            found = next((x for x in cmds if x["command_id"] == cmd.command_id), None)
            if found and found["status"] == "failed":
                cmd_state = found
                break
            time.sleep(0.1)

        assert cmd_state is not None
        assert "Unsupported field data_type" in (cmd_state.get("error_message") or "")
        assert agent.recording_manager.status == "Idle"
    finally:
        agent.stop()


def test_command_timeout_and_authenticated_websocket(live_stack):
    c = live_stack.client
    c.post("/api/devices/provision", json={"device_id": "rx-timeout-dev"})

    # Send command to offline device and set timeout_at in the past to trigger sweep
    cmd = live_stack.app.state.container.comm_manager.send_command(
        device_id="rx-timeout-dev",
        action="scan_networks",
        payload={},
    )
    with live_stack.app.state.container.db_manager.session() as db:
        row = live_stack.app.state.container.comm_manager.cmd_repo.get(db, cmd.command_id)
        row.timeout_at = datetime.now(timezone.utc) - timedelta(seconds=5)
        db.flush()

    # Wait for background monitor loop (2s interval) to mark timed_out
    deadline = time.time() + 6.0
    timed_out_cmd = None
    while time.time() < deadline:
        cmds = c.get("/api/devices/commands/recent").json()
        found = next((x for x in cmds if x["command_id"] == cmd.command_id), None)
        if found and found["status"] == "timed_out":
            timed_out_cmd = found
            break
        time.sleep(0.2)
    assert timed_out_cmd is not None

    # Authenticated WebSocket connects and receives initial snapshot
    ws_url = live_stack.base_url.replace("http://", "ws://") + f"/ws?token={live_stack.admin_token}"
    with ws_connect(ws_url, open_timeout=5.0, proxy=None) as ws:
        msg = json.loads(ws.recv(timeout=5.0))
        assert msg["event"] == "snapshot"
        assert "devices" in msg["data"]
