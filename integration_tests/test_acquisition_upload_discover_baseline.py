"""Phase 0 (P0-4) end-to-end acquisition baseline: register -> start -> stop -> upload -> discover."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path

from agent.agent import ReceiverAgent
from agent.config import AgentConfig
from agent.network_scanner import WiFiNetworkObservation, WiFiScannerAdapter


class _BaselineE2EAdapter(WiFiScannerAdapter):
    def get_adapter_name(self):
        return "sim-baseline-wlan0"

    def get_mac_address(self):
        return "02:00:00:00:00:11"

    def scan(self, scan_wait: float = 0.5):
        return [
            WiFiNetworkObservation(
                ssid="VTW_TX1",
                bssid="aa:bb:cc:dd:ee:01",
                rssi_dbm=-45.0,
                frequency_mhz=2437,
                channel=6,
                band="2.4 GHz",
                security="WPA2-PSK",
                adapter_id="sim-baseline-wlan0",
            )
        ]


def _wait_until(predicate, timeout: float = 10.0, interval: float = 0.15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        val = predicate()
        if val:
            return val
        time.sleep(interval)
    raise AssertionError("Condition timed out")


def test_register_start_stop_upload_discover_baseline(live_stack, tmp_path: Path):
    c = live_stack.client

    # 1. Provision & start ReceiverAgent with test-only adapter
    prov = c.post("/api/devices/provision", json={"device_id": "rx-1"}).json()
    cfg = AgentConfig(
        device_id="rx-1",
        device_token=prov["device_token"],
        mqtt_host="127.0.0.1",
        mqtt_port=live_stack.mqtt_port,
        controller_url=live_stack.base_url,
        local_data_dir=tmp_path / "rx1_data",
        heartbeat_interval_seconds=1.0,
    )
    agent = ReceiverAgent(cfg, scanner_adapter=_BaselineE2EAdapter())
    agent.start()
    try:
        # Register
        _wait_until(lambda: any(d["device_id"] == "rx-1" and d["online"] for d in c.get("/api/devices").json()))

        c.put(
            "/api/devices/rx-1/networks/selections",
            json={
                "selections": [
                    {"bssid": "aa:bb:cc:dd:ee:01", "ssid": "VTW_TX1", "transmitter_id": "TX1", "selected": True}
                ]
            },
        ).raise_for_status()

        # Start
        sess = c.post(
            "/api/sessions",
            json={
                "name": "P0-4 Baseline Session",
                "selected_receivers": ["rx-1"],
                "network_selections": {
                    "rx-1": [{"bssid": "aa:bb:cc:dd:ee:01", "ssid": "VTW_TX1", "transmitter_id": "TX1"}]
                },
                "schema_id": "vtw-default-rssi-v1",
                "output_formats": ["CSV", "JSON", "JSONL"],
                "recording_config": {"scan_interval_seconds": 0.2, "scan_wait_seconds": 0.1},
                "storage_config": {"directory_template": "template_b"},
            },
        ).json()
        sid = sess["session_id"]

        assert c.post(f"/api/sessions/{sid}/start", json={}).status_code == 200
        _wait_until(
            lambda: any(
                r["status"] == "Recording" and r["measurement_count"] >= 2
                for r in c.get(f"/api/sessions/{sid}/recordings").json()
            )
        )

        # Stop
        assert c.post(f"/api/sessions/{sid}/stop", json={}).status_code == 200
        _wait_until(
            lambda: all(r["status"] == "Stopped" for r in c.get(f"/api/sessions/{sid}/recordings").json())
        )

        # Upload
        uploads = _wait_until(
            lambda: (u := c.get("/api/uploads", params={"session_id": sid}).json())
            and len(u) == 3
            and all(item["status"] == "Completed" for item in u)
            and u,
            timeout=15.0,
        )
        for item in uploads:
            dest = Path(item["destination_path"])
            assert dest.is_file()
            assert hashlib.sha256(dest.read_bytes()).hexdigest() == item["actual_checksum"]

        # Discover
        exps = c.get("/api/processing/experiments").json()
        exp = next((e for e in exps if e["experiment_id"] == sid), None)
        assert exp is not None
        assert exp["file_count"] == 1
        assert exp["canonical_receivers"] == ["RX1"]
        assert exp["transmitters"] == ["TX1"]
        assert exp["recommended_status_ok"] == "OK"

        preview = c.get(f"/api/processing/experiments/{sid}/preview").json()
        assert preview["sample"]["total_rows"] >= 2
    finally:
        agent.stop()
