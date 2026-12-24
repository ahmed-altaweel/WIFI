"""P1-5 failing-first regression tests: corrupt manifest recovery, deduplication, and repeat-start protection."""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).resolve().parent
AGENT_ROOT = TESTS_DIR.parent
for p in (AGENT_ROOT, TESTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from agent.local_storage import LocalStorageManager, compute_sha256  # noqa: E402
from agent.network_scanner import NetworkScanner  # noqa: E402
from agent.recording_manager import RecordingManager  # noqa: E402
from agent.wifi_reader import WiFiReader  # noqa: E402
from sim_scanner import SimulatedWiFiScannerAdapter  # noqa: E402


def _schema_dict(formats: list[str] | None = None) -> dict:
    return {
        "schema_id": "vtw-default-rssi-v1",
        "version": 1,
        "name": "P1-5 Test",
        "output_formats": formats or ["CSV"],
        "fields": [
            {"name": "Timestamp", "label": "T", "data_type": "DateTime", "required": True, "source_type": "system", "source_key": "timestamp"},
            {"name": "BSSID", "label": "B", "data_type": "String", "required": True, "source_type": "wifi", "source_key": "bssid"},
            {"name": "RSSI_dBm", "label": "R", "data_type": "Float", "required": False, "source_type": "wifi", "source_key": "rssi_dbm"},
        ],
    }


def _make_recording_manager(data_dir: Path) -> tuple[LocalStorageManager, RecordingManager]:
    storage = LocalStorageManager(data_dir)
    scanner = NetworkScanner(adapter=SimulatedWiFiScannerAdapter(jitter_db=0.0))
    reader = WiFiReader(scanner, lambda: datetime.now(timezone.utc))

    class _DummyUploader:
        def notify_new_files(self):
            pass

    rm = RecordingManager(
        device_id="rx-p1-5",
        wifi_reader=reader,
        storage=storage,
        uploader=_DummyUploader(),
        time_provider=lambda: datetime.now(timezone.utc),
        publish_event=lambda _ch, _p: None,
    )
    return storage, rm


def test_p1_5_corrupt_manifest_backed_up_and_rebuilt_from_metadata(tmp_path: Path):
    data_dir = tmp_path / "ReceiverData"
    storage, rm = _make_recording_manager(data_dir)

    rm.start_recording(
        {
            "session_id": "sess-1",
            "recording_id": "rec-done",
            "schema": _schema_dict(["CSV", "JSON"]),
            "output_formats": ["CSV", "JSON"],
            "networks": [{"bssid": "aa:bb:cc:dd:ee:01", "ssid": "VTW_TX1_2G", "transmitter_id": "TX1"}],
            "recording_config": {"scan_interval_seconds": 0.05, "scan_wait_seconds": 0.01},
        }
    )
    deadline = time.time() + 5.0
    while rm.get_metrics()["measurement_count"] < 1 and time.time() < deadline:
        time.sleep(0.02)
    rm.stop_recording("sess-1", "rec-done")

    original_queue = storage.load_upload_queue()
    assert len(original_queue) == 2

    # Corrupt pending_uploads.json on disk
    storage.manifest_path.write_text("{corrupt json!!!", encoding="utf-8")

    rebuilt = storage.load_upload_queue()
    assert len(rebuilt) == 2
    assert {item["filename"] for item in rebuilt} == {"RSSI.csv", "RSSI.json"}
    assert all(item["recording_id"] == "rec-done" for item in rebuilt)

    backups = list(data_dir.glob("pending_uploads.json.corrupt*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{corrupt json!!!"

    # Rebuilt manifest was persisted cleanly and is valid JSON now
    reloaded = json.loads(storage.manifest_path.read_text(encoding="utf-8"))
    assert len(reloaded) == 2
    assert storage.get_recovery_summary()["manifest_rebuilt"] is True


def test_p1_5_enqueue_deduplicates_by_session_recording_and_filename(tmp_path: Path):
    storage = LocalStorageManager(tmp_path / "ReceiverData")
    f = tmp_path / "RSSI.csv"
    f.write_text("col\n1\n", encoding="utf-8")
    info = {
        "filename": "RSSI.csv",
        "format": "CSV",
        "path": f,
        "checksum": compute_sha256(f),
        "size_bytes": f.stat().st_size,
    }
    first = storage.enqueue_upload("sess-d", "rec-d", info)
    second = storage.enqueue_upload("sess-d", "rec-d", info)
    assert first["filename"] == second["filename"]
    assert len(storage.load_upload_queue()) == 1


def test_p1_5_replay_completed_start_refused_and_preserves_existing_files(tmp_path: Path):
    data_dir = tmp_path / "ReceiverData"
    storage, rm = _make_recording_manager(data_dir)

    payload = {
        "session_id": "sess-replay",
        "recording_id": "rec-replay",
        "schema": _schema_dict(["CSV"]),
        "output_formats": ["CSV"],
        "networks": [{"bssid": "aa:bb:cc:dd:ee:01", "ssid": "VTW_TX1_2G", "transmitter_id": "TX1"}],
        "recording_config": {"scan_interval_seconds": 0.05, "scan_wait_seconds": 0.01},
    }
    rm.start_recording(payload)
    deadline = time.time() + 5.0
    while rm.get_metrics()["measurement_count"] < 2 and time.time() < deadline:
        time.sleep(0.02)
    rm.stop_recording("sess-replay", "rec-replay")

    csv_path = data_dir / "sess-replay" / "rec-replay" / "RSSI.csv"
    meta_path = data_dir / "sess-replay" / "rec-replay" / "Recording_Metadata.json"
    orig_csv_bytes = csv_path.read_bytes()
    orig_meta_bytes = meta_path.read_bytes()

    # Corrupt manifest AND simulate process restart with fresh RecordingManager
    storage.manifest_path.write_text("NOT_A_JSON_LIST", encoding="utf-8")
    storage2, rm2 = _make_recording_manager(data_dir)

    with pytest.raises(RuntimeError, match="already has"):
        rm2.start_recording(payload)

    assert csv_path.read_bytes() == orig_csv_bytes
    assert meta_path.read_bytes() == orig_meta_bytes
    rebuilt = storage2.load_upload_queue()
    assert len(rebuilt) == 1
    assert rebuilt[0]["checksum"] == compute_sha256(csv_path)
