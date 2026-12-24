"""P3-1 failing-first regression tests: non-blocking ordered MQTT command worker, bounded dedup, and confirmed stop."""

from __future__ import annotations

import sys
import threading
import time
from typing import List, Optional
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
AGENT_ROOT = TESTS_DIR.parent
for p in (AGENT_ROOT, TESTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from agent.agent import ReceiverAgent  # noqa: E402
from agent.config import AgentConfig  # noqa: E402
from agent.network_scanner import WiFiNetworkObservation, WiFiScannerAdapter  # noqa: E402


class _SlowScanAdapter(WiFiScannerAdapter):
    """Test adapter whose scan blocks until released or delay expires."""

    def __init__(self, delay: float = 0.0):
        self.delay = delay
        self.scan_calls = 0
        self.gate = threading.Event()
        self.scan_started = threading.Event()

    def get_adapter_name(self) -> Optional[str]:
        return "slow-wlan0"

    def get_mac_address(self) -> Optional[str]:
        return "02:00:00:00:00:11"

    def scan(self, scan_wait: float = 0.5) -> List[WiFiNetworkObservation]:
        self.scan_calls += 1
        self.scan_started.set()
        if self.delay > 0:
            self.gate.wait(timeout=self.delay)
        return [
            WiFiNetworkObservation(
                ssid="VTW_TX1",
                bssid="aa:bb:cc:dd:ee:01",
                rssi_dbm=-45.0,
                frequency_mhz=2437,
                channel=6,
                band="2.4 GHz",
                security="WPA2-PSK",
                adapter_id="slow-wlan0",
            )
        ]


def _make_cfg(tmp_path: Path, name: str = "rx-p3-1") -> AgentConfig:
    return AgentConfig(
        device_id=name,
        device_token="tok-p3-1",
        controller_url="http://127.0.0.1:8000",
        local_data_dir=tmp_path / "ReceiverData",
        log_file=tmp_path / "logs" / "agent.log",
        heartbeat_interval_seconds=0.1,
    )


def _schema_dict() -> dict:
    return {
        "schema_id": "vtw-default-rssi-v1",
        "version": 1,
        "name": "P3-1 Test",
        "output_formats": ["CSV"],
        "fields": [
            {"name": "Timestamp", "label": "T", "data_type": "DateTime", "required": True, "source_type": "system", "source_key": "timestamp"},
            {"name": "BSSID", "label": "B", "data_type": "String", "required": True, "source_type": "wifi", "source_key": "bssid"},
            {"name": "RSSI_dBm", "label": "R", "data_type": "Float", "required": False, "source_type": "wifi", "source_key": "rssi_dbm"},
        ],
    }


def test_p3_1_handle_command_never_blocks_on_slow_refresh_or_stop(tmp_path: Path, monkeypatch):
    adapter = _SlowScanAdapter(delay=0.6)
    cfg = _make_cfg(tmp_path)
    agent = ReceiverAgent(cfg, scanner_adapter=adapter)
    published = []
    monkeypatch.setattr(agent.comm, "publish", lambda ch, p: published.append((ch, p)) or True)
    monkeypatch.setattr(agent.comm, "start", lambda: None)
    monkeypatch.setattr(agent.comm, "stop", lambda: None)
    monkeypatch.setattr(agent.uploader, "start", lambda: None)
    monkeypatch.setattr(agent.uploader, "stop", lambda: None)

    sync_gate = threading.Event()
    sync_started = threading.Event()

    def _slow_sync():
        sync_started.set()
        sync_gate.wait(timeout=1.5)
        return 0.0

    monkeypatch.setattr(agent.device_info, "sync_clock", _slow_sync)

    # First call sync_clock during start() doesn't block us if we release after start, or test post-start refresh_info
    sync_gate.set()
    agent.start()
    try:
        sync_gate.clear()
        sync_started.clear()
        t0 = time.perf_counter()
        agent._handle_command({"command_id": "cmd-refresh-1", "action": "refresh_info", "payload": {}})
        elapsed = time.perf_counter() - t0
        # _handle_command MUST return immediately without waiting on sync_clock
        assert elapsed < 0.15, f"_handle_command blocked for {elapsed:.3f}s"
        assert sync_started.wait(timeout=1.0)
        # Immediate ack 'acknowledged', not yet 'executed' while sync_clock is still blocked
        assert any(
            ch == "ack" and p["command_id"] == "cmd-refresh-1" and p["status"] == "acknowledged"
            for ch, p in published
        )
        assert not any(
            ch == "ack" and p["command_id"] == "cmd-refresh-1" and p["status"] == "executed"
            for ch, p in published
        )
        sync_gate.set()

        deadline = time.time() + 2.0
        while time.time() < deadline:
            if any(
                ch == "ack" and p["command_id"] == "cmd-refresh-1" and p["status"] == "executed"
                for ch, p in published
            ):
                break
            time.sleep(0.02)
        assert any(
            ch == "ack" and p["command_id"] == "cmd-refresh-1" and p["status"] == "executed"
            for ch, p in published
        )
    finally:
        sync_gate.set()
        adapter.gate.set()
        agent.stop()


def test_p3_1_ordered_worker_and_bounded_dedup(tmp_path: Path, monkeypatch):
    adapter = _SlowScanAdapter(delay=0.0)
    cfg = _make_cfg(tmp_path, name="rx-dedup")
    agent = ReceiverAgent(cfg, scanner_adapter=adapter)

    execution_order: List[str] = []
    published = []
    monkeypatch.setattr(agent.comm, "publish", lambda ch, p: published.append((ch, p)) or True)
    monkeypatch.setattr(agent.comm, "start", lambda: None)
    monkeypatch.setattr(agent.comm, "stop", lambda: None)
    monkeypatch.setattr(agent.uploader, "start", lambda: None)
    monkeypatch.setattr(agent.uploader, "stop", lambda: None)
    monkeypatch.setattr(agent.device_info, "sync_clock", lambda: execution_order.append("refresh") or 0.0)

    orig_discover = agent.scanner.discover_networks

    def _ordered_discover(*args, **kwargs):
        time.sleep(0.05)
        execution_order.append("scan")
        return orig_discover(*args, **kwargs)

    monkeypatch.setattr(agent.scanner, "discover_networks", _ordered_discover)

    agent.start()
    try:
        execution_order.clear()
        agent._handle_command({"command_id": "cmd-seq-1", "action": "scan_networks", "payload": {}})
        agent._handle_command({"command_id": "cmd-seq-2", "action": "refresh_info", "payload": {}})
        # Duplicate of cmd-seq-1 MUST be ignored
        agent._handle_command({"command_id": "cmd-seq-1", "action": "scan_networks", "payload": {}})

        deadline = time.time() + 2.0
        while len(execution_order) < 2 and time.time() < deadline:
            time.sleep(0.02)
        time.sleep(0.1)

        assert execution_order == ["scan", "refresh"]
        ack_scan_exec = [
            p for ch, p in published if ch == "ack" and p.get("command_id") == "cmd-seq-1" and p.get("status") == "executed"
        ]
        assert len(ack_scan_exec) == 1

        # Bounded duplicate tracking: > 512 unique command_ids must evict oldest without unbounded growth
        for i in range(600):
            agent._handle_command({"command_id": f"cmd-bound-{i}", "action": "noop_unknown", "payload": {}})
        assert len(agent._seen_commands) <= 512
        assert "cmd-bound-0" not in agent._seen_commands
        assert "cmd-bound-599" in agent._seen_commands
    finally:
        agent.stop()


def test_p3_1_stop_reports_failed_when_thread_still_alive_and_executed_when_stopped(tmp_path: Path, monkeypatch):
    adapter = _SlowScanAdapter(delay=1.5)
    cfg = _make_cfg(tmp_path, name="rx-stop-timeout")
    agent = ReceiverAgent(cfg, scanner_adapter=adapter)

    published = []
    monkeypatch.setattr(agent.comm, "publish", lambda ch, p: published.append((ch, p)) or True)
    monkeypatch.setattr(agent.comm, "start", lambda: None)
    monkeypatch.setattr(agent.comm, "stop", lambda: None)
    monkeypatch.setattr(agent.uploader, "start", lambda: None)
    monkeypatch.setattr(agent.uploader, "stop", lambda: None)
    monkeypatch.setattr(agent.device_info, "sync_clock", lambda: 0.0)

    # Use short join timeout in stop_recording for fast unit test
    orig_stop_rec = agent.recording_manager.stop_recording

    def _fast_timeout_stop(session_id=None, recording_id=None, timeout=0.15):
        return orig_stop_rec(session_id=session_id, recording_id=recording_id, timeout=0.15)

    monkeypatch.setattr(agent.recording_manager, "stop_recording", _fast_timeout_stop)

    agent.start()
    try:
        agent._handle_command(
            {
                "command_id": "cmd-start-slow",
                "action": "start_recording",
                "payload": {
                    "session_id": "sess-slow",
                    "recording_id": "rec-slow",
                    "schema": _schema_dict(),
                    "output_formats": ["CSV"],
                    "networks": [{"bssid": "aa:bb:cc:dd:ee:01", "ssid": "VTW_TX1"}],
                    "recording_config": {"scan_interval_seconds": 0.05, "scan_wait_seconds": 0.01},
                },
            }
        )
        assert adapter.scan_started.wait(timeout=2.0)

        t0 = time.perf_counter()
        agent._handle_command(
            {
                "command_id": "cmd-stop-timeout",
                "action": "stop_recording",
                "payload": {"session_id": "sess-slow", "recording_id": "rec-slow"},
            }
        )
        assert (time.perf_counter() - t0) < 0.1  # non-blocking MQTT dispatch

        deadline = time.time() + 2.0
        while time.time() < deadline:
            if any(
                ch == "ack" and p.get("command_id") == "cmd-stop-timeout" and p.get("status") in ("executed", "failed")
                for ch, p in published
            ):
                break
            time.sleep(0.02)

        stop_acks = [
            p
            for ch, p in published
            if ch == "ack" and p.get("command_id") == "cmd-stop-timeout" and p.get("status") in ("executed", "failed")
        ]
        assert len(stop_acks) == 1
        assert stop_acks[0]["status"] == "failed", "stop_recording must NOT claim 'executed' while recording thread is still alive"

        # Now release the blocked scan so recording exits cleanly, and confirm a subsequent stop reports 'executed'
        adapter.gate.set()
        deadline = time.time() + 2.0
        while agent.recording_manager.status != "Idle" and time.time() < deadline:
            time.sleep(0.02)

        agent._handle_command(
            {
                "command_id": "cmd-stop-clean",
                "action": "stop_recording",
                "payload": {"session_id": "sess-slow", "recording_id": "rec-slow"},
            }
        )
        deadline = time.time() + 2.0
        while time.time() < deadline:
            if any(
                ch == "ack" and p.get("command_id") == "cmd-stop-clean" and p.get("status") == "executed"
                for ch, p in published
            ):
                break
            time.sleep(0.02)
        assert any(
            ch == "ack" and p.get("command_id") == "cmd-stop-clean" and p.get("status") == "executed"
            for ch, p in published
        )
    finally:
        adapter.gate.set()
        agent.stop()
