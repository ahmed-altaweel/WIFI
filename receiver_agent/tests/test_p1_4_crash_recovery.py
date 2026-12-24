"""P1-4 failing-first regression tests: JSON journaling, crash recovery, and per-format finalization."""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
import time
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
AGENT_ROOT = TESTS_DIR.parent
for p in (AGENT_ROOT, TESTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from agent.agent import ReceiverAgent  # noqa: E402
from agent.config import AgentConfig  # noqa: E402
from agent.data_schema import DataSchema  # noqa: E402
from agent.data_validator import DataValidator  # noqa: E402
from agent.local_storage import LocalStorageManager, compute_sha256  # noqa: E402
from agent.network_scanner import NetworkScanner  # noqa: E402
from agent.recording_manager import RecordingManager  # noqa: E402
from agent.wifi_reader import WiFiReader  # noqa: E402
from sim_scanner import SimulatedWiFiScannerAdapter  # noqa: E402


def _make_schema(formats: list[str]) -> DataSchema:
    return DataSchema.from_dict(
        {
            "schema_id": "p1-4-test",
            "version": 1,
            "name": "P1-4 Test Schema",
            "output_formats": formats,
            "fields": [
                {
                    "name": "Timestamp",
                    "label": "Timestamp",
                    "data_type": "DateTime",
                    "required": True,
                    "source_type": "system",
                    "source_key": "timestamp",
                },
                {
                    "name": "Session_ID",
                    "label": "Session",
                    "data_type": "String",
                    "required": True,
                    "source_type": "session",
                    "source_key": "session_id",
                },
                {
                    "name": "Recording_ID",
                    "label": "Rec",
                    "data_type": "String",
                    "required": True,
                    "source_type": "session",
                    "source_key": "recording_id",
                },
                {
                    "name": "Receiver_ID",
                    "label": "RX",
                    "data_type": "String",
                    "required": True,
                    "source_type": "session",
                    "source_key": "receiver_id",
                },
                {
                    "name": "BSSID",
                    "label": "BSSID",
                    "data_type": "String",
                    "required": True,
                    "source_type": "wifi",
                    "source_key": "bssid",
                },
                {
                    "name": "RSSI_dBm",
                    "label": "RSSI",
                    "data_type": "Float",
                    "required": False,
                    "source_type": "wifi",
                    "source_key": "rssi_dbm",
                },
                {
                    "name": "Status",
                    "label": "Status",
                    "data_type": "String",
                    "required": True,
                    "source_type": "system",
                    "source_key": "status",
                },
            ],
        }
    )


def _sample_record(validator: DataValidator, seq: int, rssi: float) -> OrderedDict:
    return validator.build_record(
        {
            "timestamp": datetime(2026, 12, 25, 1, 0, seq, tzinfo=timezone.utc),
            "bssid": "aa:bb:cc:dd:ee:01",
            "rssi_dbm": rssi,
            "status": "OK",
        },
        {"session_id": "sess-crash", "recording_id": "rec-crash", "receiver_id": "rx-01"},
    )


def test_p1_4_json_only_rows_are_journaled_and_recovered_on_agent_start(tmp_path: Path, monkeypatch):
    data_dir = tmp_path / "ReceiverData"
    storage = LocalStorageManager(data_dir)
    schema = _make_schema(["JSON"])
    validator = DataValidator(schema)

    writer = storage.create_recording_session_files(
        session_id="sess-json",
        recording_id="rec-json-only",
        schema=schema,
        formats=["JSON"],
        metadata={"session_id": "sess-json", "recording_id": "rec-json-only", "output_formats": ["JSON"]},
    )
    writer.write_record(_sample_record(validator, 1, -41.0))
    writer.write_record(_sample_record(validator, 2, -43.5))
    # Simulate sudden process kill without finalize(): close handle manually without calling finalize()
    journal_file = getattr(writer, "_json_journal_file", None)
    assert journal_file is not None, "JSON rows must be journaled to disk during recording"
    journal_file.write('{"Timestamp": "2026-12-25T01:00:03')  # incomplete last line
    journal_file.flush()
    journal_file.close()

    cfg = AgentConfig(
        device_id="rx-01",
        device_token="tok-123",
        controller_url="http://127.0.0.1:8000",
        local_data_dir=data_dir,
        log_file=tmp_path / "logs" / "agent.log",
    )
    agent = ReceiverAgent(cfg, scanner_adapter=SimulatedWiFiScannerAdapter(jitter_db=0.0))
    monkeypatch.setattr(agent.device_info, "sync_clock", lambda: 0.0)
    monkeypatch.setattr(agent.uploader, "start", lambda: None)
    monkeypatch.setattr(agent.comm, "start", lambda: None)
    monkeypatch.setattr(agent.uploader, "stop", lambda: None)
    monkeypatch.setattr(agent.comm, "stop", lambda: None)

    agent.start()
    try:
        rec_dir = data_dir / "sess-json" / "rec-json-only"
        final_json = rec_dir / "RSSI.json"
        assert final_json.exists()
        rows = json.loads(final_json.read_text(encoding="utf-8"))
        assert len(rows) == 2
        assert rows[0]["RSSI_dBm"] == -41.0
        assert rows[1]["RSSI_dBm"] == -43.5
        assert not (rec_dir / "RSSI.json.journal.tmp").exists()

        meta = json.loads((rec_dir / "Recording_Metadata.json").read_text(encoding="utf-8"))
        assert meta.get("recovered") is True
        assert meta.get("measurement_count") == 2
        assert len(meta.get("outputs", [])) == 1

        queue = storage.load_upload_queue()
        assert len(queue) == 1
        assert queue[0]["filename"] == "RSSI.json"
        assert queue[0]["checksum"] == compute_sha256(final_json)
    finally:
        agent.stop()

    # Restarting a second time must be idempotent (already-recovered skipped, queued once)
    recovered_second = storage.recover_orphaned_recordings()
    assert recovered_second == []
    assert len(storage.load_upload_queue()) == 1


def test_p1_4_crash_recovery_drops_only_incomplete_last_line_across_all_formats(tmp_path: Path):
    data_dir = tmp_path / "ReceiverData"
    storage = LocalStorageManager(data_dir)
    schema = _make_schema(["CSV", "JSONL", "JSON"])
    validator = DataValidator(schema)

    writer = storage.create_recording_session_files(
        session_id="sess-all",
        recording_id="rec-all",
        schema=schema,
        formats=["CSV", "JSONL", "JSON"],
        metadata={"session_id": "sess-all", "recording_id": "rec-all", "output_formats": ["CSV", "JSONL", "JSON"]},
    )
    writer.write_record(_sample_record(validator, 1, -40.0))
    writer.write_record(_sample_record(validator, 2, -45.0))

    # Close open writers cleanly, then append truncated last lines to simulate crash mid-write
    writer._csv_file.close()
    writer._jsonl_file.close()
    writer._json_journal_file.close()

    rec_dir = data_dir / "sess-all" / "rec-all"
    with open(rec_dir / "RSSI.csv.tmp", "ab") as fh:
        fh.write(b"2026-12-25T01:00:03.000+00:00,sess-all,rec-all")  # no newline, truncated
    with open(rec_dir / "RSSI.jsonl.tmp", "ab") as fh:
        fh.write(b'{"Timestamp": "partial')  # no newline, invalid JSON
    with open(rec_dir / "RSSI.json.journal.tmp", "ab") as fh:
        fh.write(b'{"Timestamp": "partial\n')  # newline present, invalid JSON

    recovered = storage.recover_orphaned_recordings()
    assert len(recovered) == 1

    with open(rec_dir / "RSSI.csv", "r", encoding="utf-8", newline="") as fh:
        csv_rows = list(csv.DictReader(fh))
    assert len(csv_rows) == 2

    jsonl_lines = (rec_dir / "RSSI.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(jsonl_lines) == 2
    assert json.loads(jsonl_lines[1])["RSSI_dBm"] == -45.0

    json_rows = json.loads((rec_dir / "RSSI.json").read_text(encoding="utf-8"))
    assert len(json_rows) == 2

    queue = storage.load_upload_queue()
    assert {item["filename"] for item in queue} == {"RSSI.csv", "RSSI.jsonl", "RSSI.json"}


def test_p1_4_empty_orphaned_recording_cleaned_without_enqueueing(tmp_path: Path):
    data_dir = tmp_path / "ReceiverData"
    storage = LocalStorageManager(data_dir)
    schema = _make_schema(["CSV", "JSONL", "JSON"])

    writer = storage.create_recording_session_files(
        session_id="sess-empty",
        recording_id="rec-empty",
        schema=schema,
        formats=["CSV", "JSONL", "JSON"],
        metadata={"session_id": "sess-empty", "recording_id": "rec-empty", "output_formats": ["CSV", "JSONL", "JSON"]},
    )
    # Crash before first scan writes any data rows
    writer._csv_file.close()
    writer._jsonl_file.close()
    writer._json_journal_file.close()

    recovered = storage.recover_orphaned_recordings()
    assert len(recovered) == 1

    rec_dir = data_dir / "sess-empty" / "rec-empty"
    assert not (rec_dir / "RSSI.csv.tmp").exists()
    assert not (rec_dir / "RSSI.jsonl.tmp").exists()
    assert not (rec_dir / "RSSI.json.journal.tmp").exists()
    assert not (rec_dir / "RSSI.csv").exists()
    assert not (rec_dir / "RSSI.jsonl").exists()
    assert not (rec_dir / "RSSI.json").exists()

    meta = json.loads((rec_dir / "Recording_Metadata.json").read_text(encoding="utf-8"))
    assert meta.get("recovered") is True
    assert meta.get("outputs") == []
    assert storage.load_upload_queue() == []


def test_p1_4_subprocess_kill_recovers_all_formats(tmp_path: Path):
    data_dir = tmp_path / "ReceiverData"
    script = f"""
import sys, time
from datetime import datetime, timezone
sys.path.insert(0, {str(AGENT_ROOT)!r})
from agent.data_schema import DataSchema
from agent.data_validator import DataValidator
from agent.local_storage import LocalStorageManager

storage = LocalStorageManager({str(data_dir)!r})
schema = DataSchema.from_dict({{
    "schema_id": "subproc-test",
    "version": 1,
    "name": "Subproc Test",
    "output_formats": ["CSV", "JSONL", "JSON"],
    "fields": [
        {{"name": "Timestamp", "label": "T", "data_type": "DateTime", "required": True, "source_type": "system", "source_key": "timestamp"}},
        {{"name": "BSSID", "label": "B", "data_type": "String", "required": True, "source_type": "wifi", "source_key": "bssid"}},
        {{"name": "RSSI_dBm", "label": "R", "data_type": "Float", "required": False, "source_type": "wifi", "source_key": "rssi_dbm"}},
    ],
}})
val = DataValidator(schema)
w = storage.create_recording_session_files("sess-kill", "rec-kill", schema, ["CSV", "JSONL", "JSON"], {{"session_id": "sess-kill", "recording_id": "rec-kill"}})
for i in range(3):
    w.write_record(val.build_record({{"timestamp": datetime(2026, 12, 25, 2, 0, i, tzinfo=timezone.utc), "bssid": "aa:bb:cc:dd:ee:01", "rssi_dbm": -40.0 - i}}, {{}}))
print("WRITTEN", flush=True)
time.sleep(30)
"""
    proc = subprocess.Popen(
        [sys.executable, "-c", script],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        line = proc.stdout.readline().strip()
        assert line == "WRITTEN"
        proc.kill()
        proc.wait(timeout=5.0)
    finally:
        if proc.poll() is None:
            proc.kill()

    storage = LocalStorageManager(data_dir)
    recovered = storage.recover_orphaned_recordings()
    assert len(recovered) == 1
    rec_dir = data_dir / "sess-kill" / "rec-kill"
    assert len(json.loads((rec_dir / "RSSI.json").read_text(encoding="utf-8"))) == 3
    assert len((rec_dir / "RSSI.jsonl").read_text(encoding="utf-8").splitlines()) == 3
    with open(rec_dir / "RSSI.csv", "r", encoding="utf-8", newline="") as fh:
        assert len(list(csv.DictReader(fh))) == 3


def test_p1_4_finalize_error_on_one_format_still_queues_others_and_reports_error(tmp_path: Path, monkeypatch):
    data_dir = tmp_path / "ReceiverData"
    storage = LocalStorageManager(data_dir)
    adapter = SimulatedWiFiScannerAdapter(jitter_db=0.0)
    scanner = NetworkScanner(adapter=adapter)
    reader = WiFiReader(scanner, lambda: datetime.now(timezone.utc))

    events = []

    class _DummyUploader:
        def notify_new_files(self):
            pass

    rm = RecordingManager(
        device_id="rx-fin-err",
        wifi_reader=reader,
        storage=storage,
        uploader=_DummyUploader(),
        time_provider=lambda: datetime.now(timezone.utc),
        publish_event=lambda ch, payload: events.append((ch, payload)),
    )

    real_replace = os.replace

    def _failing_jsonl_replace(src, dst):
        if str(dst).endswith("RSSI.jsonl"):
            raise PermissionError("Simulated disk error finalizing JSONL")
        return real_replace(src, dst)

    monkeypatch.setattr("agent.local_storage.os.replace", _failing_jsonl_replace)

    schema_dict = {
        "schema_id": "vtw-default-rssi-v1",
        "version": 1,
        "name": "Test",
        "output_formats": ["CSV", "JSONL", "JSON"],
        "fields": [
            {"name": "Timestamp", "label": "T", "data_type": "DateTime", "required": True, "source_type": "system", "source_key": "timestamp"},
            {"name": "BSSID", "label": "B", "data_type": "String", "required": True, "source_type": "wifi", "source_key": "bssid"},
            {"name": "RSSI_dBm", "label": "R", "data_type": "Float", "required": False, "source_type": "wifi", "source_key": "rssi_dbm"},
        ],
    }

    rm.start_recording(
        {
            "session_id": "sess-fin",
            "recording_id": "rec-fin",
            "schema": schema_dict,
            "output_formats": ["CSV", "JSONL", "JSON"],
            "networks": [{"bssid": "aa:bb:cc:dd:ee:01", "ssid": "VTW_TX1_2G", "transmitter_id": "TX1"}],
            "recording_config": {"scan_interval_seconds": 0.05, "scan_wait_seconds": 0.01},
        }
    )
    deadline = time.time() + 5.0
    while rm.get_metrics()["measurement_count"] < 1 and time.time() < deadline:
        time.sleep(0.02)
    rm.stop_recording("sess-fin", "rec-fin")

    # Succeeded formats (CSV and JSON) MUST still be queued
    queued_names = {item["filename"] for item in storage.load_upload_queue()}
    assert queued_names == {"RSSI.csv", "RSSI.json"}

    # Finalize failure MUST report status == Error (never silent Stopped)
    assert rm.status == "Error"
    stopped_events = [p for _ch, p in events if p.get("event") == "recording_stopped"]
    assert len(stopped_events) == 1
    assert stopped_events[0]["status"] == "Error"
    assert stopped_events[0]["error"]
