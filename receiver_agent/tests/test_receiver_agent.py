"""Standalone unit tests for the independent Receiver Agent application."""

from __future__ import annotations

import csv
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
AGENT_ROOT = TESTS_DIR.parent
for p in (AGENT_ROOT, TESTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from agent.config import (  # noqa: E402
    AgentConfig,
    load_raw_config_dict,
    validate_config_input,
)
from agent.data_schema import DataSchema  # noqa: E402
from agent.data_validator import DataValidator  # noqa: E402
from agent.local_storage import LocalStorageManager, compute_sha256  # noqa: E402
from agent.network_scanner import (  # noqa: E402
    NetworkScanner,
    derive_channel_and_band,
    normalize_bssid,
    normalize_frequency_mhz,
)
from agent.wifi_reader import SelectedNetworkTarget, WiFiReader  # noqa: E402
from sim_scanner import SimulatedWiFiScannerAdapter  # noqa: E402


def test_bssid_and_frequency_normalization():
    assert normalize_bssid("82:93:56:56:C0:A3:") == "82:93:56:56:c0:a3"
    assert normalize_frequency_mhz(2452000) == 2452
    assert normalize_frequency_mhz(5220000) == 5220
    assert normalize_frequency_mhz(2437) == 2437

    ch2, band2 = derive_channel_and_band(2437)
    assert ch2 == 6 and band2 == "2.4 GHz"
    ch5, band5 = derive_channel_and_band(5180)
    assert ch5 == 36 and band5 == "5 GHz"


def test_wifi_reader_preserves_missing_network_without_fabrication():
    adapter = SimulatedWiFiScannerAdapter(jitter_db=0.0)
    adapter.drop_bssid("aa:bb:cc:dd:ee:02")
    scanner = NetworkScanner(adapter=adapter)
    reader = WiFiReader(scanner, lambda: datetime.now(timezone.utc))

    targets = [
        SelectedNetworkTarget(bssid="aa:bb:cc:dd:ee:01", ssid="VTW_TX1_2G", transmitter_id="TX1"),
        SelectedNetworkTarget(bssid="aa:bb:cc:dd:ee:02", ssid="VTW_TX2_5G", transmitter_id="TX2"),
    ]
    scan_id, rows, next_seq = reader.read_selected(targets, scan_wait=0.01, record_missing=True, start_sequence=1)
    assert scan_id.startswith("scan-")
    assert next_seq == 3
    assert len(rows) == 2

    tx1 = next(r for r in rows if r["bssid"] == "aa:bb:cc:dd:ee:01")
    tx2 = next(r for r in rows if r["bssid"] == "aa:bb:cc:dd:ee:02")
    assert tx1["status"] == "OK"
    assert tx1["rssi_dbm"] == -42.0
    assert tx1["transmitter_id"] == "TX1"

    assert tx2["status"] == "MISSING"
    assert tx2["rssi_dbm"] is None
    assert tx2["transmitter_id"] == "TX2"


def test_data_validator_and_multi_format_local_storage(tmp_path: Path):
    schema = DataSchema.from_dict(
        {
            "schema_id": "test-schema",
            "version": 1,
            "name": "Test Schema",
            "output_formats": ["CSV", "JSON", "JSONL"],
            "fields": [
                {"name": "Timestamp", "label": "Timestamp", "data_type": "DateTime", "required": True, "source_type": "system", "source_key": "timestamp"},
                {"name": "Session_ID", "label": "Session", "data_type": "String", "required": True, "source_type": "session", "source_key": "session_id"},
                {"name": "Recording_ID", "label": "Rec", "data_type": "String", "required": True, "source_type": "session", "source_key": "recording_id"},
                {"name": "Receiver_ID", "label": "RX", "data_type": "String", "required": True, "source_type": "session", "source_key": "receiver_id"},
                {"name": "BSSID", "label": "BSSID", "data_type": "String", "required": True, "source_type": "wifi", "source_key": "bssid"},
                {"name": "RSSI_dBm", "label": "RSSI", "data_type": "Float", "required": False, "source_type": "wifi", "source_key": "rssi_dbm"},
                {"name": "Status", "label": "Status", "data_type": "String", "required": True, "source_type": "system", "source_key": "status"},
                {"name": "Experiment_Tag", "label": "Tag", "data_type": "String", "required": True, "default_value": "LOS", "source_type": "custom"},
            ],
        }
    )

    validator = DataValidator(schema)
    assert not validator.is_duplicate("scan-1", "aa:bb:cc:dd:ee:01")
    assert validator.is_duplicate("scan-1", "aa:bb:cc:dd:ee:01")

    storage = LocalStorageManager(tmp_path / "ReceiverData")
    writer = storage.create_recording_session_files(
        session_id="sess-1",
        recording_id="rec-1",
        schema=schema,
        formats=["CSV", "JSON", "JSONL"],
        metadata={"session_id": "sess-1", "recording_id": "rec-1"},
    )
    rec = validator.build_record(
        {
            "timestamp": datetime.now(timezone.utc),
            "bssid": "aa:bb:cc:dd:ee:01",
            "rssi_dbm": -45.5,
            "status": "OK",
        },
        {"session_id": "sess-1", "recording_id": "rec-1", "receiver_id": "rx-01"},
    )
    writer.write_record(rec)
    outputs = writer.finalize()
    assert len(outputs) == 3

    rec_dir = tmp_path / "ReceiverData" / "sess-1" / "rec-1"
    assert (rec_dir / "Schema.json").exists()
    assert (rec_dir / "Recording_Metadata.json").exists()

    with open(rec_dir / "RSSI.csv", "r", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 1
    assert rows[0]["Experiment_Tag"] == "LOS"
    assert rows[0]["RSSI_dBm"] == "-45.5"

    json_rows = json.loads((rec_dir / "RSSI.json").read_text(encoding="utf-8"))
    assert len(json_rows) == 1 and json_rows[0]["BSSID"] == "aa:bb:cc:dd:ee:01"

    for out in outputs:
        assert compute_sha256(out["path"]) == out["checksum"]


def test_config_roundtrip_and_validation(tmp_path: Path):
    cfg_path = tmp_path / "agent_config.json"

    # Missing config loads editable defaults
    initial = load_raw_config_dict(cfg_path)
    assert initial["mqtt_port"] == 1883
    assert initial["device_id"] == ""

    valid_cfg = validate_config_input(
        {
            "device_id": "rx-lab_01",
            "device_token": "tok_secret_123",
            "mqtt_host": "192.168.1.50",
            "mqtt_port": "1883",
            "controller_url": "http://192.168.1.50:8000/",
            "local_data_dir": str(tmp_path / "ReceiverData"),
            "log_file": str(tmp_path / "logs" / "agent.log"),
            "heartbeat_interval_seconds": "5.0",
            "upload_chunk_size": "524288",
            "upload_retry_base_seconds": "2.0",
            "upload_retry_max_seconds": "60.0",
            "ntp_server": "pool.ntp.org",
            "preferred_interface": None,
            "delete_local_after_upload": False,
            "log_level": "INFO",
        }
    )
    assert valid_cfg.mqtt_username == "device_rx-lab_01"
    assert valid_cfg.mqtt_password == "tok_secret_123"
    assert valid_cfg.controller_url == "http://192.168.1.50:8000"

    valid_cfg.to_file(cfg_path)
    reloaded = AgentConfig.from_file(cfg_path)
    assert reloaded.device_id == "rx-lab_01"
    assert reloaded.device_token == "tok_secret_123"
    assert reloaded.mqtt_host == "192.168.1.50"
    assert reloaded.local_data_dir == (tmp_path / "ReceiverData").resolve()


def test_validate_config_input_rejects_invalid_values():
    base = load_raw_config_dict(Path("__missing__"))
    base.update({"device_id": "rx-01", "device_token": "valid-token", "mqtt_host": "192.168.1.10"})

    bad_id = dict(base, device_id="bad id!")
    try:
        validate_config_input(bad_id)
        assert False, "Expected ValueError for invalid device_id"
    except ValueError:
        pass

    placeholder_tok = dict(base, device_token="PASTE_PROVISIONED_DEVICE_TOKEN_HERE")
    try:
        validate_config_input(placeholder_tok)
        assert False, "Expected ValueError for placeholder token"
    except ValueError:
        pass

    bad_port = dict(base, mqtt_port="70000")
    try:
        validate_config_input(bad_port)
        assert False, "Expected ValueError for out-of-range port"
    except ValueError:
        pass


def test_gui_form_populate_and_save(tmp_path: Path):
    import tkinter as tk
    from agent.gui import ReceiverAgentGUI

    cfg_path = tmp_path / "agent_config.json"
    try:
        gui = ReceiverAgentGUI(config_path=cfg_path)
    except tk.TclError:
        return  # Skip in headless environment without display

    try:
        assert gui._apply_json_text(
            json.dumps(
                {
                    "device_id": "rx-gui-01",
                    "device_token": "gui-secret-tok",
                    "mqtt_host": "10.0.0.5",
                    "mqtt_port": 1883,
                    "controller_url": "http://10.0.0.5:8000",
                    "local_data_dir": str(tmp_path / "ReceiverData"),
                    "log_file": str(tmp_path / "logs" / "gui.log"),
                }
            )
        )
        cfg = validate_config_input(gui._collect_raw_dict())
        cfg.to_file(cfg_path)
        assert cfg_path.exists()
        saved = json.loads(cfg_path.read_text(encoding="utf-8"))
        assert saved["device_id"] == "rx-gui-01"
        assert saved["mqtt_host"] == "10.0.0.5"
    finally:
        gui.root.destroy()


def test_validate_config_input_rejects_url_in_mqtt_host():
    base = load_raw_config_dict(Path("__missing__"))
    base.update(
        {
            "device_id": "rx-01",
            "device_token": "valid-token",
            "mqtt_host": "http://192.168.1.10",
        }
    )
    try:
        validate_config_input(base)
        assert False, "Expected ValueError when mqtt_host includes scheme"
    except ValueError:
        pass


def test_local_storage_atomic_update_and_retry_summary(tmp_path: Path):
    storage = LocalStorageManager(tmp_path / "ReceiverData")
    f1 = tmp_path / "a.csv"
    f2 = tmp_path / "b.csv"
    f1.write_text("col\n1\n", encoding="utf-8")
    f2.write_text("col\n2\n", encoding="utf-8")

    storage.enqueue_upload(
        "sess-1",
        "rec-1",
        {"filename": "a.csv", "format": "CSV", "path": f1, "checksum": compute_sha256(f1), "size_bytes": f1.stat().st_size},
    )
    # Simulate concurrent enqueue of rec-2 while rec-1 is being updated
    storage.enqueue_upload(
        "sess-1",
        "rec-2",
        {"filename": "b.csv", "format": "CSV", "path": f2, "checksum": compute_sha256(f2), "size_bytes": f2.stat().st_size},
    )
    assert storage.update_upload_item("sess-1", "rec-1", "a.csv", {"status": "completed", "last_error": None})
    assert storage.update_upload_item("sess-1", "rec-2", "b.csv", {"status": "retry_wait", "next_attempt_ts": 9999999999.0})

    summary = storage.get_upload_summary()
    assert summary == {"total": 2, "pending": 0, "retry_wait": 1, "completed": 1, "failed": 0}

    reset = storage.retry_waiting_uploads()
    assert reset == 1
    summary_after = storage.get_upload_summary()
    assert summary_after == {"total": 2, "pending": 1, "retry_wait": 0, "completed": 1, "failed": 0}


def test_gui_log_filtering_and_dirty_state(tmp_path: Path):
    import tkinter as tk
    from agent.gui import LOG_FILTERS, ReceiverAgentGUI

    cfg_path = tmp_path / "agent_config.json"
    try:
        gui = ReceiverAgentGUI(config_path=cfg_path)
    except tk.TclError:
        return

    try:
        assert gui._dirty is False
        gui.vars["device_id"].set("rx-dirty-test")
        assert gui._dirty is True

        gui._append_log_batch(["2026-01-01 [INFO] test: hello", "2026-01-01 [ERROR] test: boom"])
        gui._log_filter_var.set(LOG_FILTERS[2])  # ERROR only
        gui._rerender_logs()
        text = gui._log_box.get("1.0", tk.END)
        assert "boom" in text
        assert "hello" not in text

        gui._show_banner("اختبار", level="success")
        assert gui._banner_label.cget("text") == "اختبار"
    finally:
        gui.root.destroy()


def test_data_validator_uses_target_controller_timezone():
    schema = DataSchema.from_dict(
        {
            "schema_id": "tz-test",
            "version": 1,
            "name": "TZ Test",
            "output_formats": ["CSV"],
            "fields": [
                {"name": "Timestamp", "label": "Timestamp", "data_type": "DateTime", "required": True, "source_type": "system", "source_key": "timestamp"},
                {"name": "Day", "label": "Day", "data_type": "Date", "required": True, "source_type": "system", "source_key": "timestamp"},
                {"name": "BSSID", "label": "BSSID", "data_type": "String", "required": True, "source_type": "wifi", "source_key": "bssid"},
            ],
        }
    )

    tz_plus_3 = timezone(timedelta(hours=3))
    validator = DataValidator(schema, target_tz=tz_plus_3)
    rec = validator.build_record(
        {"timestamp": datetime(2026, 12, 24, 22, 15, 30, 123000, tzinfo=timezone.utc), "bssid": "aa:bb:cc:dd:ee:01"},
        {},
    )
    assert rec["Timestamp"] == "2026-12-25T01:15:30.123+03:00"
    assert rec["Day"] == "2026-12-25"

    # Without target_tz, aware datetimes preserve their original timezone
    preserving_validator = DataValidator(schema)
    rec2 = preserving_validator.build_record(
        {"timestamp": datetime(2026, 12, 24, 22, 15, 30, 500000, tzinfo=tz_plus_3), "bssid": "aa:bb:cc:dd:ee:01"},
        {},
    )
    assert rec2["Timestamp"] == "2026-12-24T22:15:30.500+03:00"


def test_recording_manager_records_controller_local_time_in_files(tmp_path: Path):
    import time as time_mod
    from agent.device_info import DeviceInfo
    from agent.recording_manager import RecordingManager

    adapter = SimulatedWiFiScannerAdapter(jitter_db=0.0)
    scanner = NetworkScanner(adapter=adapter)
    dev_info = DeviceInfo(device_id="rx-tz", controller_url="http://127.0.0.1:9", local_data_dir=tmp_path / "ReceiverData")
    reader = WiFiReader(scanner, dev_info.synchronized_now)
    storage = LocalStorageManager(tmp_path / "ReceiverData")

    class _DummyUploader:
        def notify_new_files(self):
            pass

    rm = RecordingManager(
        device_id="rx-tz",
        wifi_reader=reader,
        storage=storage,
        uploader=_DummyUploader(),
        time_provider=dev_info.synchronized_now,
        publish_event=lambda _ch, _p: None,
        on_controller_tz_offset=dev_info.set_controller_utc_offset,
    )

    schema_dict = {
        "schema_id": "vtw-default-rssi-v1",
        "version": 1,
        "name": "Test",
        "output_formats": ["CSV", "JSON"],
        "fields": [
            {"name": "Timestamp", "label": "Timestamp", "data_type": "DateTime", "required": True, "source_type": "system", "source_key": "timestamp"},
            {"name": "BSSID", "label": "BSSID", "data_type": "String", "required": True, "source_type": "wifi", "source_key": "bssid"},
            {"name": "RSSI_dBm", "label": "RSSI", "data_type": "Float", "required": False, "source_type": "wifi", "source_key": "rssi_dbm"},
        ],
    }

    # Use a distinct offset (-05:00 = -18000s) to ensure controller offset overrides host timezone
    rm.start_recording(
        {
            "session_id": "sess-tz",
            "recording_id": "rec-tz",
            "schema": schema_dict,
            "output_formats": ["CSV", "JSON"],
            "networks": [{"bssid": "aa:bb:cc:dd:ee:01", "ssid": "VTW_TX1_2G", "transmitter_id": "TX1"}],
            "recording_config": {"scan_interval_seconds": 0.05, "scan_wait_seconds": 0.01},
            "controller_utc_offset_seconds": -18000,
        }
    )
    deadline = time_mod.time() + 5.0
    while rm.get_metrics()["measurement_count"] < 1 and time_mod.time() < deadline:
        time_mod.sleep(0.05)
    rm.stop_recording("sess-tz", "rec-tz")

    rec_dir = tmp_path / "ReceiverData" / "sess-tz" / "rec-tz"
    with open(rec_dir / "RSSI.csv", "r", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) >= 1
    assert rows[0]["Timestamp"].endswith("-05:00")

    json_rows = json.loads((rec_dir / "RSSI.json").read_text(encoding="utf-8"))
    assert json_rows[0]["Timestamp"].endswith("-05:00")

    meta = json.loads((rec_dir / "Recording_Metadata.json").read_text(encoding="utf-8"))
    assert meta["created_at"].endswith("-05:00")
    assert meta["started_at"].endswith("-05:00")
    assert meta["stopped_at"].endswith("-05:00")

    queue = storage.load_upload_queue()
    assert len(queue) == 2
    assert queue[0]["created_at"].endswith("-05:00")
