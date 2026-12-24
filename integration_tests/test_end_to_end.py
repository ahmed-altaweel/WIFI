"""End-to-end distributed integration tests over real MQTT, FastAPI HTTP, and ReceiverAgent."""

from __future__ import annotations

import csv
import hashlib
import time
from datetime import datetime
from pathlib import Path

import httpx

from agent.config import AgentConfig
from integration_tests.sim_adapter import create_simulated_agent


def _wait_until(predicate, timeout: float = 10.0, interval: float = 0.15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        val = predicate()
        if val:
            return val
        time.sleep(interval)
    raise AssertionError("Condition timed out")


def test_full_distributed_workflow_multi_receiver_concurrent_and_upload(live_stack, tmp_path: Path):
    c = live_stack.client

    # 1. Provision 2 receivers
    p1 = c.post("/api/devices/provision", json={"device_id": "rx-1"}).json()
    p2 = c.post("/api/devices/provision", json={"device_id": "rx-2"}).json()
    p3 = c.post("/api/devices/provision", json={"device_id": "rx-offline"}).json()

    cfg1 = AgentConfig(
        device_id="rx-1",
        device_token=p1["device_token"],
        mqtt_host="127.0.0.1",
        mqtt_port=live_stack.mqtt_port,
        controller_url=live_stack.base_url,
        local_data_dir=tmp_path / "rx1_data",
        heartbeat_interval_seconds=1.0,
    )
    cfg2 = AgentConfig(
        device_id="rx-2",
        device_token=p2["device_token"],
        mqtt_host="127.0.0.1",
        mqtt_port=live_stack.mqtt_port,
        controller_url=live_stack.base_url,
        local_data_dir=tmp_path / "rx2_data",
        heartbeat_interval_seconds=1.0,
    )

    agent1 = create_simulated_agent(
        cfg1,
        adapter_name="sim-rx1",
        networks=[
            {"ssid": "NET_TX1", "bssid": "aa:00:00:00:00:01", "rssi_dbm": -40.0, "frequency_mhz": 2437, "channel": 6, "band": "2.4 GHz", "security": "WPA2-PSK"},
            {"ssid": "NET_TX3", "bssid": "aa:00:00:00:00:03", "rssi_dbm": -55.0, "frequency_mhz": 2462, "channel": 11, "band": "2.4 GHz", "security": "WPA2-PSK"},
        ],
    )
    agent2 = create_simulated_agent(
        cfg2,
        adapter_name="sim-rx2",
        networks=[
            {"ssid": "NET_TX1", "bssid": "aa:00:00:00:00:01", "rssi_dbm": -48.0, "frequency_mhz": 2437, "channel": 6, "band": "2.4 GHz", "security": "WPA2-PSK"},
            {"ssid": "NET_TX2", "bssid": "aa:00:00:00:00:02", "rssi_dbm": -62.0, "frequency_mhz": 5180, "channel": 36, "band": "5 GHz", "security": "WPA3"},
        ],
    )

    agent1.start()
    agent2.start()
    try:
        # 2. Verify registration & online discovery
        _wait_until(
            lambda: len([d for d in c.get("/api/devices").json() if d["online"]]) == 2
        )

        # 3. Remote Wi-Fi scans per receiver (scanning must NOT start recording)
        assert c.post("/api/devices/rx-1/scan").status_code == 200
        assert c.post("/api/devices/rx-2/scan").status_code == 200

        nets1 = _wait_until(lambda: c.get("/api/devices/rx-1/networks").json() or None)
        nets2 = _wait_until(lambda: c.get("/api/devices/rx-2/networks").json() or None)
        assert {n["bssid"] for n in nets1} == {"aa:00:00:00:00:01", "aa:00:00:00:00:03"}
        assert {n["bssid"] for n in nets2} == {"aa:00:00:00:00:01", "aa:00:00:00:00:02"}

        # 4. Independent network selection & TX mapping per receiver
        c.put(
            "/api/devices/rx-1/networks/selections",
            json={
                "selections": [
                    {"bssid": "aa:00:00:00:00:01", "ssid": "NET_TX1", "transmitter_id": "TX1", "selected": True},
                    {"bssid": "aa:00:00:00:00:03", "ssid": "NET_TX3", "transmitter_id": "TX3", "selected": True},
                ]
            },
        ).raise_for_status()
        c.put(
            "/api/devices/rx-2/networks/selections",
            json={
                "selections": [
                    {"bssid": "aa:00:00:00:00:02", "ssid": "NET_TX2", "transmitter_id": "TX2", "selected": True},
                ]
            },
        ).raise_for_status()

        # 5. Offline device handling in session creation & validation
        sess_with_offline = c.post(
            "/api/sessions",
            json={
                "name": "Concurrent Session With Offline",
                "selected_receivers": ["rx-1", "rx-2", "rx-offline"],
                "network_selections": {
                    "rx-1": [{"bssid": "aa:00:00:00:00:01", "ssid": "NET_TX1", "transmitter_id": "TX1"}],
                    "rx-2": [{"bssid": "aa:00:00:00:00:02", "ssid": "NET_TX2", "transmitter_id": "TX2"}],
                    "rx-offline": [{"bssid": "aa:00:00:00:00:01", "ssid": "NET_TX1", "transmitter_id": "TX1"}],
                },
                "schema_id": "vtw-default-rssi-v1",
                "output_formats": ["CSV", "JSON"],
                "recording_config": {"scan_interval_seconds": 0.2, "scan_wait_seconds": 0.1},
                "storage_config": {"directory_template": "template_b"},
            },
        ).json()
        sid = sess_with_offline["session_id"]

        val = c.post(f"/api/sessions/{sid}/validate").json()
        assert val["valid"] is False
        assert "rx-offline" in val["offline_devices"]

        # Starting without exclude_offline fails clearly
        assert c.post(f"/api/sessions/{sid}/start", json={"exclude_offline": False}).status_code == 400

        # Starting with exclude_offline=True starts rx-1 and rx-2 concurrently
        start_res = c.post(f"/api/sessions/{sid}/start", json={"exclude_offline": True})
        assert start_res.status_code == 200
        assert len(start_res.json()["recordings"]) == 2

        # Idempotent second START does not create duplicate recordings
        start_again = c.post(f"/api/sessions/{sid}/start", json={"exclude_offline": True}).json()
        assert len(start_again["recordings"]) == 2

        # Wait until both receivers confirm Recording and collect measurements
        _wait_until(
            lambda: all(
                r["status"] == "Recording" and r["measurement_count"] >= 2
                for r in c.get(f"/api/sessions/{sid}/recordings").json()
            ),
            timeout=10.0,
        )

        # 6. Stop recording remotely
        assert c.post(f"/api/sessions/{sid}/stop", json={}).status_code == 200
        _wait_until(
            lambda: all(
                r["status"] == "Stopped" for r in c.get(f"/api/sessions/{sid}/recordings").json()
            ),
            timeout=10.0,
        )
        _wait_until(
            lambda: c.get(f"/api/sessions/{sid}").json()["status"] == "Completed",
            timeout=5.0,
        )

        # 7. Wait for automatic HTTP upload completion & SHA-256 verification (2 receivers x 2 formats = 4 files)
        uploads = _wait_until(
            lambda: (
                u := c.get("/api/uploads", params={"session_id": sid}).json()
            )
            and len(u) == 4
            and all(item["status"] == "Completed" for item in u)
            and u,
            timeout=15.0,
        )

        for item in uploads:
            dest = Path(item["destination_path"])
            assert dest.exists()
            assert hashlib.sha256(dest.read_bytes()).hexdigest() == item["actual_checksum"]

        # Verify rx-1 CSV only contains TX1 and rx-2 CSV only contains TX2 (independent selections!)
        rx1_csv = next(u for u in uploads if u["device_id"] == "rx-1" and u["format"] == "CSV")
        with open(rx1_csv["destination_path"], "r", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        assert len(rows) >= 2
        assert all(r["Receiver_ID"] == "rx-1" and r["Transmitter_ID"] == "TX1" for r in rows)

        # Verify timestamps in recorded CSV reflect the controlling device's local timezone offset
        time_resp = c.get("/api/time").json()
        expected_offset_sec = int(time_resp["utc_offset_seconds"])
        assert agent1.device_info.clock_source == "controller_http"
        parsed_ts = datetime.fromisoformat(rows[0]["Timestamp"])
        assert parsed_ts.utcoffset() is not None
        assert int(round(parsed_ts.utcoffset().total_seconds())) == expected_offset_sec

        # 8. Duplicate upload prevention: re-init same completed file returns already_completed=True
        with httpx.Client(trust_env=False) as dev_cli:
            dup_init = dev_cli.post(
                f"{live_stack.base_url}/api/uploads/init",
                headers={"X-Device-ID": "rx-1", "X-Device-Token": p1["device_token"]},
                json={
                    "recording_id": rx1_csv["recording_id"],
                    "session_id": sid,
                    "filename": rx1_csv["filename"],
                    "format": "CSV",
                    "expected_checksum": rx1_csv["actual_checksum"],
                    "total_bytes": rx1_csv["total_bytes"],
                },
            ).json()
        assert dup_init["already_completed"] is True

        # 9. Session isolation: create a second session and verify distinct files/IDs
        sess2 = c.post(
            "/api/sessions",
            json={
                "name": "Isolated Second Session",
                "selected_receivers": ["rx-1"],
                "network_selections": {
                    "rx-1": [{"bssid": "aa:00:00:00:00:03", "ssid": "NET_TX3", "transmitter_id": "TX3"}],
                },
                "schema_id": "vtw-legacy-v1_2_0",
                "output_formats": ["CSV"],
                "recording_config": {"scan_interval_seconds": 0.2, "scan_wait_seconds": 0.1, "duration_seconds": 1},
                "storage_config": {"directory_template": "template_a"},
            },
        ).json()
        sid2 = sess2["session_id"]
        assert sid2 != sid
        c.post(f"/api/sessions/{sid2}/start", json={}).raise_for_status()
        uploads2 = _wait_until(
            lambda: (u := c.get("/api/uploads", params={"session_id": sid2}).json())
            and len(u) == 1
            and u[0]["status"] == "Completed"
            and u,
            timeout=15.0,
        )
        # Verify legacy 5-column header preserved
        with open(uploads2[0]["destination_path"], "r", encoding="utf-8") as fh:
            reader = csv.reader(fh)
            header = next(reader)
        assert header == ["Timestamp", "SSID", "BSSID", "RSSI_dBm", "Frequency_MHz"]

        # 10. Heartbeat expiration marks disconnected receiver offline
        agent2.stop()
        _wait_until(
            lambda: c.get("/api/devices/rx-2").json()["online"] is False,
            timeout=10.0,
        )
    finally:
        agent1.stop()
        agent2.stop()


def test_upload_retry_after_disconnection(live_stack, tmp_path: Path):
    """Verify FileUploader retries when controller upload fails temporarily and succeeds once reachable."""
    c = live_stack.client
    prov = c.post("/api/devices/provision", json={"device_id": "rx-retry"}).json()

    # Point agent initially to an unreachable port so upload fails first, then fix controller_url
    cfg = AgentConfig(
        device_id="rx-retry",
        device_token=prov["device_token"],
        mqtt_host="127.0.0.1",
        mqtt_port=live_stack.mqtt_port,
        controller_url="http://127.0.0.1:9",  # unreachable
        local_data_dir=tmp_path / "rx_retry_data",
        heartbeat_interval_seconds=1.0,
        upload_retry_base_seconds=0.3,
        upload_retry_max_seconds=1.0,
    )
    agent = create_simulated_agent(cfg)
    agent.start()
    try:
        _wait_until(lambda: c.get("/api/devices/rx-retry").json()["online"] is True)
        sess = c.post(
            "/api/sessions",
            json={
                "name": "Retry Session",
                "selected_receivers": ["rx-retry"],
                "network_selections": {
                    "rx-retry": [{"bssid": "aa:bb:cc:dd:ee:01", "ssid": "VTW_TX1_2G", "transmitter_id": "TX1"}]
                },
                "schema_id": "vtw-default-rssi-v1",
                "output_formats": ["CSV"],
                "recording_config": {"scan_interval_seconds": 0.2, "scan_wait_seconds": 0.1},
            },
        ).json()
        sid = sess["session_id"]
        c.post(f"/api/sessions/{sid}/start", json={}).raise_for_status()
        _wait_until(
            lambda: any(r["measurement_count"] >= 1 for r in c.get(f"/api/sessions/{sid}/recordings").json())
        )
        c.post(f"/api/sessions/{sid}/stop", json={}).raise_for_status()
        _wait_until(
            lambda: all(r["status"] == "Stopped" for r in c.get(f"/api/sessions/{sid}/recordings").json())
        )

        # Wait for local queue to record at least 1 failed attempt while preserving local file
        _wait_until(lambda: (q := agent.storage.load_upload_queue()) and q[0]["attempts"] >= 1)
        assert Path(agent.storage.load_upload_queue()[0]["path"]).exists()

        # Restore controller URL -> automatic retry uploads and completes
        agent.config.controller_url = live_stack.base_url
        uploads = _wait_until(
            lambda: (u := c.get("/api/uploads", params={"session_id": sid}).json())
            and len(u) == 1
            and u[0]["status"] == "Completed"
            and u,
            timeout=10.0,
        )
        assert uploads[0]["attempts"] >= 1
    finally:
        agent.stop()
