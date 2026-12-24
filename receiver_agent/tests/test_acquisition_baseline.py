"""Phase 0 (P0-4) ReceiverAgent deterministic acquisition byte-snapshot baseline tests."""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

TESTS_DIR = Path(__file__).resolve().parent
AGENT_ROOT = TESTS_DIR.parent
for p in (AGENT_ROOT, TESTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from agent.agent import ReceiverAgent  # noqa: E402
from agent.config import AgentConfig  # noqa: E402
from agent.network_scanner import WiFiNetworkObservation, WiFiScannerAdapter  # noqa: E402

SNAPSHOT_PATH = TESTS_DIR / "snapshots" / "acquisition_bytes.json.gz"


class _DeterministicTestAdapter(WiFiScannerAdapter):
    """Test-only deterministic Wi-Fi adapter dropping TX2 on the 2nd scan."""

    def __init__(self, target_scans: int = 2):
        self.scan_calls = 0
        self.target_scans = target_scans
        self._lock = threading.Lock()

    def get_adapter_name(self) -> Optional[str]:
        return "test-wlan0"

    def get_mac_address(self) -> Optional[str]:
        return "02:00:00:00:00:99"

    def scan(self, scan_wait: float = 0.5) -> List[WiFiNetworkObservation]:
        with self._lock:
            self.scan_calls += 1
            call_num = self.scan_calls
        if call_num > self.target_scans:
            return []
        obs = [
            WiFiNetworkObservation(
                ssid="VTW_TX1_2G",
                bssid="aa:bb:cc:dd:ee:01",
                rssi_dbm=-42.5 if call_num == 1 else -44.0,
                frequency_mhz=2437,
                channel=6,
                band="2.4 GHz",
                security="WPA2-PSK",
                adapter_id="test-wlan0",
            )
        ]
        if call_num == 1:
            obs.append(
                WiFiNetworkObservation(
                    ssid="VTW_TX2_5G",
                    bssid="aa:bb:cc:dd:ee:02",
                    rssi_dbm=-59.0,
                    frequency_mhz=5180,
                    channel=36,
                    band="5 GHz",
                    security="WPA2-PSK",
                    adapter_id="test-wlan0",
                )
            )
        return obs


def _fixed_schema_dict() -> Dict:
    return {
        "schema_id": "vtw-default-rssi-v1",
        "version": 1,
        "name": "Baseline Schema",
        "output_formats": ["CSV", "JSON", "JSONL"],
        "fields": [
            {"name": "Timestamp", "label": "Timestamp", "data_type": "DateTime", "required": True, "source_type": "system", "source_key": "timestamp"},
            {"name": "Session_ID", "label": "Session", "data_type": "String", "required": True, "source_type": "session", "source_key": "session_id"},
            {"name": "Recording_ID", "label": "Rec", "data_type": "String", "required": True, "source_type": "session", "source_key": "recording_id"},
            {"name": "Receiver_ID", "label": "RX", "data_type": "String", "required": True, "source_type": "session", "source_key": "receiver_id"},
            {"name": "Transmitter_ID", "label": "TX", "data_type": "String", "required": False, "source_type": "session", "source_key": "transmitter_id"},
            {"name": "SSID", "label": "SSID", "data_type": "String", "required": False, "source_type": "wifi", "source_key": "ssid"},
            {"name": "BSSID", "label": "BSSID", "data_type": "String", "required": True, "source_type": "wifi", "source_key": "bssid"},
            {"name": "RSSI_dBm", "label": "RSSI", "data_type": "Float", "required": False, "source_type": "wifi", "source_key": "rssi_dbm"},
            {"name": "Frequency_MHz", "label": "Freq", "data_type": "Integer", "required": False, "source_type": "wifi", "source_key": "frequency_mhz"},
            {"name": "Channel", "label": "Channel", "data_type": "Integer", "required": False, "source_type": "wifi", "source_key": "channel"},
            {"name": "Scan_ID", "label": "Scan", "data_type": "String", "required": True, "source_type": "system", "source_key": "scan_id"},
            {"name": "Sequence_Number", "label": "Seq", "data_type": "Integer", "required": True, "source_type": "system", "source_key": "sequence_number"},
            {"name": "Adapter_ID", "label": "Adapter", "data_type": "String", "required": True, "source_type": "system", "source_key": "adapter_id"},
            {"name": "Status", "label": "Status", "data_type": "String", "required": True, "source_type": "system", "source_key": "status"},
        ],
    }


def run_deterministic_acquisition(base_dir: Path, monkeypatch) -> Dict[str, bytes]:
    """Run ReceiverAgent acquisition with a fixed clock and deterministic UUIDs."""
    import agent.network_scanner as ns_mod

    tz_plus_3 = timezone(timedelta(hours=3))
    fixed_times = iter(
        [
            datetime(2026, 12, 23, 12, 34, 0, 0, tzinfo=tz_plus_3),
            datetime(2026, 12, 23, 12, 34, 0, 100000, tzinfo=tz_plus_3),
            datetime(2026, 12, 23, 12, 34, 0, 200000, tzinfo=tz_plus_3),
            datetime(2026, 12, 23, 12, 34, 0, 300000, tzinfo=tz_plus_3),
            datetime(2026, 12, 23, 12, 34, 1, 0, tzinfo=tz_plus_3),
            datetime(2026, 12, 23, 12, 34, 1, 100000, tzinfo=tz_plus_3),
            datetime(2026, 12, 23, 12, 34, 1, 200000, tzinfo=tz_plus_3),
            datetime(2026, 12, 23, 12, 34, 2, 0, tzinfo=tz_plus_3),
        ]
    )
    fallback_time = datetime(2026, 12, 23, 12, 34, 2, 0, tzinfo=tz_plus_3)

    def fixed_clock() -> datetime:
        return next(fixed_times, fallback_time)

    uuid_counter = {"n": 0}

    def fixed_uuid4() -> uuid.UUID:
        uuid_counter["n"] += 1
        return uuid.UUID(int=uuid_counter["n"] << 80)

    if monkeypatch is not None:
        monkeypatch.setattr(ns_mod.uuid, "uuid4", fixed_uuid4)
    else:
        ns_mod.uuid.uuid4 = fixed_uuid4  # type: ignore[assignment]

    cfg = AgentConfig(
        device_id="rx-baseline",
        device_token="tok-baseline",
        mqtt_host="127.0.0.1",
        mqtt_port=1883,
        controller_url="http://127.0.0.1:8000",
        local_data_dir=base_dir / "ReceiverData",
    )
    adapter = _DeterministicTestAdapter(target_scans=2)
    agent = ReceiverAgent(cfg, scanner_adapter=adapter)
    agent.device_info.synchronized_now = fixed_clock
    agent.wifi_reader.time_provider = fixed_clock
    agent.recording_manager.time_provider = fixed_clock
    agent.recording_manager.publish_event = lambda _ch, _p: None
    agent.uploader.notify_new_files = lambda: None

    agent.recording_manager.start_recording(
        {
            "session_id": "sess-baseline",
            "recording_id": "rec-baseline",
            "schema": _fixed_schema_dict(),
            "output_formats": ["CSV", "JSON", "JSONL"],
            "networks": [
                {"bssid": "aa:bb:cc:dd:ee:01", "ssid": "VTW_TX1_2G", "transmitter_id": "TX1"},
                {"bssid": "aa:bb:cc:dd:ee:02", "ssid": "VTW_TX2_5G", "transmitter_id": "TX2"},
            ],
            "recording_config": {"scan_interval_seconds": 0.05, "scan_wait_seconds": 0.01, "record_missing_networks": True},
            "controller_utc_offset_seconds": 10800,
        }
    )
    deadline = time.monotonic() + 5.0
    while agent.recording_manager.get_metrics()["measurement_count"] < 4 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert agent.recording_manager.get_metrics()["measurement_count"] == 4
    agent.recording_manager.stop_recording("sess-baseline", "rec-baseline")

    rec_dir = cfg.local_data_dir / "sess-baseline" / "rec-baseline"
    return {
        "RSSI.csv": (rec_dir / "RSSI.csv").read_bytes(),
        "RSSI.json": (rec_dir / "RSSI.json").read_bytes(),
        "RSSI.jsonl": (rec_dir / "RSSI.jsonl").read_bytes(),
    }


def _save_snapshot(outputs: Dict[str, bytes]) -> None:
    SNAPSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        name: {
            "sha256": hashlib.sha256(raw).hexdigest(),
            "b64": base64.b64encode(raw).decode("ascii"),
        }
        for name, raw in sorted(outputs.items())
    }
    SNAPSHOT_PATH.write_bytes(gzip.compress(json.dumps(payload, indent=2).encode("utf-8")))


def _load_snapshot() -> Dict[str, Dict[str, str]]:
    return json.loads(gzip.decompress(SNAPSHOT_PATH.read_bytes()).decode("utf-8"))


def test_receiver_agent_acquisition_bytes_match_snapshot(tmp_path: Path, monkeypatch):
    outputs1 = run_deterministic_acquisition(tmp_path / "run1", monkeypatch)
    outputs2 = run_deterministic_acquisition(tmp_path / "run2", monkeypatch)

    assert outputs1 == outputs2
    snap = _load_snapshot()
    for fname in ("RSSI.csv", "RSSI.json", "RSSI.jsonl"):
        expected_bytes = base64.b64decode(snap[fname]["b64"])
        assert outputs1[fname] == expected_bytes
        assert hashlib.sha256(outputs1[fname]).hexdigest() == snap[fname]["sha256"]


if __name__ == "__main__":
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        out = run_deterministic_acquisition(Path(td), None)
        _save_snapshot(out)
        print("Saved acquisition byte snapshots:", {k: len(v) for k, v in out.items()})
