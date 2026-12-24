"""P3-6 failing-first regression tests: idle-only clock resync, local warning, masked token, config permissions, and telemetry."""

from __future__ import annotations

import logging
import os
import stat
import sys
from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).resolve().parent
AGENT_ROOT = TESTS_DIR.parent
for p in (AGENT_ROOT, TESTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from agent.agent import ReceiverAgent  # noqa: E402
from agent.config import AgentConfig  # noqa: E402
from agent.device_info import DeviceInfo  # noqa: E402
from sim_scanner import SimulatedWiFiScannerAdapter  # noqa: E402


def test_p3_6_idle_only_resync_never_jumps_during_recording_and_warns_on_local(tmp_path: Path, monkeypatch, caplog):
    now = {"mono": 100.0}
    monkeypatch.setattr("agent.device_info.time.monotonic", lambda: now["mono"])

    dev = DeviceInfo(
        device_id="rx-clock",
        controller_url="http://127.0.0.1:9",
        ntp_server="invalid.ntp.local",
        local_data_dir=tmp_path / "ReceiverData",
    )

    # First sync fails both controller and NTP -> falls back to local and logs WARNING
    with caplog.at_level(logging.WARNING, logger="vtw.agent.device_info"):
        offset = dev.sync_clock()
    assert offset == 0.0
    assert dev.clock_source == "local"
    assert any("local" in rec.message.lower() for rec in caplog.records if rec.levelno >= logging.WARNING)

    # Now controller becomes reachable with offset +1.25s
    sync_calls = {"n": 0}

    def _fake_ctrl_sync(timeout: float = 3.0, allow_update=None):
        sync_calls["n"] += 1
        if allow_update is not None and not allow_update():
            return None
        dev.clock_offset_seconds = 1.25
        dev.clock_source = "controller_http"
        dev._last_sync_monotonic = now["mono"]
        return 1.25

    monkeypatch.setattr(dev, "sync_clock_from_controller", _fake_ctrl_sync)

    # Advance fake clock by 400s while recording is ACTIVE (is_idle=False) -> must NOT resync
    now["mono"] += 400.0
    assert dev.resync_if_idle(is_idle=lambda: False, interval_seconds=300.0) is False
    assert sync_calls["n"] == 0
    assert dev.clock_offset_seconds == 0.0

    # Before interval elapses while idle -> no resync
    assert dev.resync_if_idle(is_idle=lambda: True, interval_seconds=500.0) is False
    assert sync_calls["n"] == 0

    # Once idle AND past interval -> resync runs and updates offset
    assert dev.resync_if_idle(is_idle=lambda: True, interval_seconds=300.0) is True
    assert sync_calls["n"] == 1
    assert dev.clock_offset_seconds == 1.25
    assert dev.clock_source == "controller_http"


def test_p3_6_agent_mqtt_reconnect_does_not_resync_while_recording(tmp_path: Path, monkeypatch):
    cfg = AgentConfig(
        device_id="rx-rec-clk",
        device_token="tok",
        controller_url="http://127.0.0.1:8000",
        local_data_dir=tmp_path / "ReceiverData",
        log_file=tmp_path / "logs" / "agent.log",
    )
    agent = ReceiverAgent(cfg, scanner_adapter=SimulatedWiFiScannerAdapter(jitter_db=0.0))
    agent.device_info.clock_source = "local"
    agent.device_info.clock_offset_seconds = 0.0

    called = {"n": 0}
    monkeypatch.setattr(
        agent.device_info,
        "sync_clock_from_controller",
        lambda **_kw: called.__setitem__("n", called["n"] + 1) or 2.0,
    )
    monkeypatch.setattr(agent.comm, "publish", lambda *_args, **_kwargs: True)

    agent.recording_manager._status = "Recording"
    agent.recording_manager._active_recording_id = "rec-active"
    agent._on_mqtt_connected()
    assert called["n"] == 0, "Reconnect mid-recording must not resync clock"


def test_p3_6_config_to_file_restricts_permissions_where_supported(tmp_path: Path, monkeypatch):
    cfg = AgentConfig(
        device_id="rx-sec",
        device_token="super-secret-token",
        controller_url="http://127.0.0.1:8000",
        local_data_dir=tmp_path / "ReceiverData",
        log_file=tmp_path / "logs" / "sec.log",
    )
    chmod_calls = []
    orig_chmod = os.chmod

    def _spy_chmod(path, mode):
        chmod_calls.append((Path(path), mode))
        return orig_chmod(path, mode)

    monkeypatch.setattr("agent.config.os.chmod", _spy_chmod)
    out_path = cfg.to_file(tmp_path / "agent_config.json")
    assert out_path.exists()
    assert any(p == out_path and mode == 0o600 for p, mode in chmod_calls)
    if os.name == "posix":
        assert stat.S_IMODE(out_path.stat().st_mode) == 0o600


def test_p3_6_gui_masks_token_by_default_and_displays_actionable_status(tmp_path: Path):
    import tkinter as tk
    from agent.gui import ReceiverAgentGUI

    cfg_path = tmp_path / "agent_config.json"
    try:
        gui = ReceiverAgentGUI(config_path=cfg_path)
    except tk.TclError:
        return  # Skip in headless environment

    try:
        assert gui._token_visible is False
        assert str(gui._token_entry.cget("show")) == "•"
        assert str(gui._toggle_token_btn.cget("text")) == "إظهار"

        gui._toggle_token_visibility()
        assert gui._token_visible is True
        assert str(gui._token_entry.cget("show")) == ""
        assert str(gui._toggle_token_btn.cget("text")) == "إخفاء"

        gui._toggle_token_visibility()
        assert gui._token_visible is False
        assert str(gui._token_entry.cget("show")) == "•"

        # Telemetry: local clock warning + recording error + permanent upload failure
        gui._update_running_telemetry(
            {
                "device_id": "rx-ui",
                "ip_address": "10.0.0.5",
                "adapter_name": "wlan0",
                "mac_address": "00:11:22:33:44:55",
                "clock_source": "local",
                "clock_offset_seconds": 0.0,
                "clock_warning": True,
                "recording": {
                    "status": "Error",
                    "recording_id": "rec-err",
                    "measurement_count": 5,
                    "last_rssi_dbm": -50.0,
                    "last_error": "Wi-Fi adapter disconnected",
                },
                "upload": {
                    "active": False,
                    "current_file": None,
                    "last_error": "Authentication failed (HTTP 401)",
                    "total": 1,
                    "pending": 0,
                    "retry_wait": 0,
                    "completed": 0,
                    "failed": 1,
                },
                "recovery": {
                    "recovered_recordings": 0,
                    "recovered_files": 0,
                    "manifest_rebuilt": False,
                },
                "metrics": {"cpu_percent": 10.0, "memory_percent": 20.0, "disk_free_mb": 2048.0},
            }
        )
        assert "محلية" in gui._tel_resources.get()
        assert "خطأ" in gui._tel_recording.get()
        assert "Wi-Fi" in gui._tel_recording.get() or "Wi-Fi" in gui._tel_rssi.get()
        assert "إعادة الرفع الآن" in gui._tel_upload_detail.get()

        # Telemetry: startup recovery message surfaced when recovered items are queued
        gui._update_running_telemetry(
            {
                "device_id": "rx-ui",
                "ip_address": "10.0.0.5",
                "adapter_name": "wlan0",
                "mac_address": "00:11:22:33:44:55",
                "clock_source": "controller_http",
                "clock_offset_seconds": 0.002,
                "clock_warning": False,
                "recording": {
                    "status": "Idle",
                    "recording_id": None,
                    "measurement_count": 0,
                    "last_rssi_dbm": None,
                    "last_error": None,
                },
                "upload": {
                    "active": False,
                    "current_file": None,
                    "last_error": None,
                    "total": 2,
                    "pending": 2,
                    "retry_wait": 0,
                    "completed": 0,
                    "failed": 0,
                },
                "recovery": {
                    "recovered_recordings": 1,
                    "recovered_files": 2,
                    "manifest_rebuilt": False,
                },
                "metrics": {"cpu_percent": 10.0, "memory_percent": 20.0, "disk_free_mb": 2048.0},
            }
        )
        assert "استعادة" in gui._tel_upload_detail.get()
    finally:
        try:
            gui._closing = True
            gui.root.destroy()
        except Exception:
            pass
