"""P5-4 tests: Streaming JSON finalization without in-memory record accumulation."""

from __future__ import annotations

import json
import sys
import tracemalloc
from collections import OrderedDict
from pathlib import Path

AGENT_DIR = Path(__file__).resolve().parents[1]
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

from agent.data_schema import DataSchema, SchemaField  # noqa: E402
from agent.local_storage import RecordingWriterSession  # noqa: E402

TEST_SCHEMA = DataSchema(
    schema_id="test-stream-v1",
    version=1,
    name="Stream Test",
    output_formats=["CSV", "JSON", "JSONL"],
    fields=[
        SchemaField(name="Timestamp", label="Time", data_type="DateTime"),
        SchemaField(name="Session_ID", label="Session", data_type="String"),
        SchemaField(name="Recording_ID", label="Rec", data_type="String"),
        SchemaField(name="Receiver_ID", label="RX", data_type="String"),
        SchemaField(name="Transmitter_ID", label="TX", data_type="String"),
        SchemaField(name="SSID", label="SSID", data_type="String"),
        SchemaField(name="BSSID", label="BSSID", data_type="String"),
        SchemaField(name="RSSI_dBm", label="RSSI", data_type="Float"),
        SchemaField(name="Frequency_MHz", label="Freq", data_type="Integer"),
        SchemaField(name="Channel", label="Ch", data_type="Integer"),
        SchemaField(name="Band", label="Band", data_type="String"),
        SchemaField(name="Scan_ID", label="Scan", data_type="String"),
        SchemaField(name="Sequence_Number", label="Seq", data_type="Integer"),
        SchemaField(name="Adapter_ID", label="Adapter", data_type="String"),
        SchemaField(name="Status", label="Status", data_type="String"),
    ],
)


def _make_record(i: int) -> OrderedDict:
    return OrderedDict(
        [
            ("Timestamp", f"2026-12-25T10:00:{i % 60:02d}+00:00"),
            ("Session_ID", "sess-stream"),
            ("Recording_ID", "rec-stream"),
            ("Receiver_ID", "rx-01"),
            ("Transmitter_ID", f"TX{(i % 6) + 1}"),
            ("SSID", f"AP_{i % 6}"),
            ("BSSID", f"aa:bb:cc:dd:ee:{i % 6:02x}"),
            ("RSSI_dBm", -50.0 - (i % 15)),
            ("Frequency_MHz", 2437),
            ("Channel", 6),
            ("Band", "2.4GHz"),
            ("Scan_ID", f"scan-{i // 6}"),
            ("Sequence_Number", i + 1),
            ("Adapter_ID", "wlan0"),
            ("Status", "OK"),
        ]
    )


def test_p5_4_streaming_json_finalize_byte_exact_and_bounded_memory(tmp_path: Path):
    # 1. Empty 0-record session -> exact "[]"
    empty_dir = tmp_path / "empty"
    w_empty = RecordingWriterSession(empty_dir, TEST_SCHEMA, ["JSON"])
    outs_empty = w_empty.finalize()
    assert len(outs_empty) == 1
    assert (empty_dir / "RSSI.json").read_bytes() == b"[]"
    assert not (empty_dir / "RSSI.json.journal.tmp").exists()

    # 2. Multi-record session -> exact byte-for-byte parity with json.dumps(..., indent=2, ensure_ascii=False)
    rec_dir = tmp_path / "multi"
    w = RecordingWriterSession(rec_dir, TEST_SCHEMA, ["CSV", "JSON", "JSONL"])
    records = [_make_record(i) for i in range(50)]
    for r in records:
        w.write_record(r)

    # Must NOT accumulate records list in memory on the writer instance
    assert not hasattr(w, "_json_records"), "RecordingWriterSession must not buffer all JSON records in memory"

    outputs = w.finalize()
    assert {o["format"] for o in outputs} == {"CSV", "JSON", "JSONL"}
    assert not (rec_dir / "RSSI.json.journal.tmp").exists()

    expected_json_bytes = json.dumps([dict(r) for r in records], indent=2, ensure_ascii=False).encode("utf-8")
    assert (rec_dir / "RSSI.json").read_bytes() == expected_json_bytes

    # 3. Long-run memory remains bounded across 2500 records
    long_dir = tmp_path / "long"
    tracemalloc.start()
    try:
        w_long = RecordingWriterSession(long_dir, TEST_SCHEMA, ["JSON"])
        snap_before = tracemalloc.take_snapshot()
        for i in range(2500):
            w_long.write_record(_make_record(i))
        snap_after = tracemalloc.take_snapshot()
        diff_stats = snap_after.compare_to(snap_before, "lineno")
        added_bytes = sum(max(0, st.size_diff) for st in diff_stats)
        assert added_bytes < 512 * 1024, f"Streaming write buffered {added_bytes} bytes in RAM"
        w_long.finalize()
    finally:
        tracemalloc.stop()

    parsed = json.loads((long_dir / "RSSI.json").read_text(encoding="utf-8"))
    assert len(parsed) == 2500
