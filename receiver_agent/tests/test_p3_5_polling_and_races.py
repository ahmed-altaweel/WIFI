"""P3-5 failing-first regression tests: MAC caching, memory snapshots, and start/stop/close races."""

from __future__ import annotations

import json
import sys
import threading
import time
import types
from pathlib import Path
from typing import List, Optional

import pytest

TESTS_DIR = Path(__file__).resolve().parent
AGENT_ROOT = TESTS_DIR.parent
for p in (AGENT_ROOT, TESTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from agent.agent import ReceiverAgent  # noqa: E402
from agent.config import AgentConfig  # noqa: E402
from agent.network_scanner import (  # noqa: E402
    WiFiNetworkObservation,
    WiFiScannerAdapter,
    WindowsPyWiFiScanner,
)


class _CountingAdapter(WiFiScannerAdapter):
    def __init__(self):
        self.mac_calls = 0
        self.adapter_calls = 0

    def get_adapter_name(self) -> Optional[str]:
        self.adapter_calls += 1
        return "wlan-count"

    def get_mac_address(self) -> Optional[str]:
        self.mac_calls += 1
        return None  # simulate localized Windows failure

    def scan(self, scan_wait: float = 0.5) -> List[WiFiNetworkObservation]:
        return []


def _make_cfg(tmp_path: Path, name: str = "rx-p3-5") -> AgentConfig:
    return AgentConfig(
        device_id=name,
        device_token="tok-p3-5",
        controller_url="http://127.0.0.1:8000",
        local_data_dir=tmp_path / "ReceiverData",
        log_file=tmp_path / "logs" / "agent.log",
        heartbeat_interval_seconds=5.0,
    )


def test_p3_5_windows_mac_address_caches_failures_and_success_with_refresh_interval(monkeypatch):
    fake_iface = types.SimpleNamespace(name=lambda: "Wi-Fi")
    fake_wifi = types.SimpleNamespace(interfaces=lambda: [fake_iface])
    fake_pywifi = types.SimpleNamespace(PyWiFi=lambda: fake_wifi)
    monkeypatch.setitem(sys.modules, "pywifi", fake_pywifi)

    now = {"t": 100.0}
    monkeypatch.setattr("agent.network_scanner.time.monotonic", lambda: now["t"])

    subproc_calls = {"n": 0, "out": "Localized Physical Address: aa-bb-cc-dd-ee-ff"}

    def _fake_check_output(*_args, **_kwargs):
        subproc_calls["n"] += 1
        return subproc_calls["out"]

    monkeypatch.setattr("agent.network_scanner.subprocess.check_output", _fake_check_output)

    scanner = WindowsPyWiFiScanner()
    # 10 rapid calls while localized netsh doesn't match 'Physical address' -> only 1 subprocess call!
    for _ in range(10):
        assert scanner.get_mac_address() is None
    assert subproc_calls["n"] == 1

    # Advance past TTL -> refreshes once, succeeds, then stays cached
    now["t"] += 61.0
    subproc_calls["out"] = "    Physical address       : AA-BB-CC-DD-EE-FF\n"
    for _ in range(10):
        assert scanner.get_mac_address() == "aa:bb:cc:dd:ee:ff"
    assert subproc_calls["n"] == 2


def test_p3_5_ui_snapshot_served_from_memory_without_disk_or_mac_polling(tmp_path: Path, monkeypatch):
    adapter = _CountingAdapter()
    cfg = _make_cfg(tmp_path)
    agent = ReceiverAgent(cfg, scanner_adapter=adapter)
    monkeypatch.setattr(agent.device_info, "sync_clock", lambda: 0.0)
    monkeypatch.setattr(agent.comm, "start", lambda: None)
    monkeypatch.setattr(agent.comm, "stop", lambda: None)

    agent.start()
    try:
        adapter.mac_calls = 0
        adapter.adapter_calls = 0
        disk_reads = {"n": 0}
        orig_load = agent.storage.load_upload_queue

        def _spy_load():
            disk_reads["n"] += 1
            return orig_load()

        monkeypatch.setattr(agent.storage, "load_upload_queue", _spy_load)

        for _ in range(20):
            snap = agent.get_ui_snapshot()
            assert snap["device_id"] == "rx-p3-5"
            assert "upload" in snap

        assert adapter.mac_calls == 0, "get_ui_snapshot must serve MAC from memory"
        assert adapter.adapter_calls == 0, "get_ui_snapshot must serve adapter_name from memory"
        assert disk_reads["n"] == 0, "get_ui_snapshot must serve upload summary from memory"
    finally:
        agent.stop()


def test_p3_5_partial_start_failure_rolls_back_started_threads(tmp_path: Path, monkeypatch):
    adapter = _CountingAdapter()
    cfg = _make_cfg(tmp_path, name="rx-rollback")
    agent = ReceiverAgent(cfg, scanner_adapter=adapter)
    monkeypatch.setattr(agent.device_info, "sync_clock", lambda: 0.0)

    def _failing_comm_start():
        raise OSError("Broker unreachable")

    monkeypatch.setattr(agent.comm, "start", _failing_comm_start)

    with pytest.raises(OSError, match="Broker unreachable"):
        agent.start()

    # Uploader and command worker started before comm.start() MUST be rolled back!
    assert agent.uploader._thread is None or not agent.uploader._thread.is_alive()
    assert agent._cmd_worker_thread is None or not agent._cmd_worker_thread.is_alive()
    assert agent._hb_thread is None or not agent._hb_thread.is_alive()


def test_p3_5_stop_during_startup_cancels_cleanly_without_hidden_agent(tmp_path: Path, monkeypatch):
    adapter = _CountingAdapter()
    cfg = _make_cfg(tmp_path, name="rx-cancel-start")
    agent = ReceiverAgent(cfg, scanner_adapter=adapter)

    sync_started = threading.Event()
    sync_release = threading.Event()

    def _slow_sync():
        sync_started.set()
        sync_release.wait(timeout=2.0)
        return 0.0

    comm_started = {"called": False}
    monkeypatch.setattr(agent.device_info, "sync_clock", _slow_sync)
    monkeypatch.setattr(agent.comm, "start", lambda: comm_started.__setitem__("called", True))
    monkeypatch.setattr(agent.comm, "stop", lambda: None)

    start_thread = threading.Thread(target=agent.start, daemon=True)
    start_thread.start()
    assert sync_started.wait(timeout=1.0)

    # Stop arrives mid-sync_clock!
    stop_thread = threading.Thread(target=agent.stop, daemon=True)
    stop_thread.start()
    time.sleep(0.05)
    sync_release.set()

    start_thread.join(timeout=3.0)
    stop_thread.join(timeout=3.0)
    assert not start_thread.is_alive()
    assert not stop_thread.is_alive()
    assert comm_started["called"] is False, "Cancelled startup must not start MQTT after stop()"
    assert agent.uploader._thread is None or not agent.uploader._thread.is_alive()
    assert agent._hb_thread is None or not agent._hb_thread.is_alive()


def test_p3_5_gui_stop_during_startup_cancels_cleanly_without_freezing_ui(tmp_path: Path, monkeypatch):
    import tkinter as tk
    from agent.gui import ReceiverAgentGUI

    cfg_path = tmp_path / "agent_config.json"
    try:
        gui = ReceiverAgentGUI(config_path=cfg_path)
    except tk.TclError:
        return  # Skip in headless environment

    sync_started = threading.Event()
    sync_release = threading.Event()
    created_agents: List[ReceiverAgent] = []

    class _FakeReceiverAgent(ReceiverAgent):
        def __init__(self, cfg):
            super().__init__(cfg, scanner_adapter=_CountingAdapter())
            self.device_info.sync_clock = lambda: (sync_started.set(), sync_release.wait(timeout=2.0), 0.0)[2]
            self.comm.start = lambda: None
            self.comm.stop = lambda: None
            created_agents.append(self)

    monkeypatch.setattr("agent.gui.ReceiverAgent", _FakeReceiverAgent)
    monkeypatch.setattr("agent.gui.configure_agent_logging", lambda *_args, **_kwargs: None)

    try:
        assert gui._apply_json_text(
            json.dumps(
                {
                    "device_id": "rx-gui-race",
                    "device_token": "gui-secret-tok",
                    "mqtt_host": "10.0.0.5",
                    "mqtt_port": 1883,
                    "controller_url": "http://10.0.0.5:8000",
                    "local_data_dir": str(tmp_path / "ReceiverData"),
                    "log_file": str(tmp_path / "logs" / "gui.log"),
                }
            )
        )
        gui._on_save_and_start()
        assert gui._starting is True

        # Pump Tk loop until sync_clock is active
        deadline = time.time() + 2.0
        while not sync_started.is_set() and time.time() < deadline:
            gui.root.update()
            time.sleep(0.01)
        assert sync_started.is_set()

        # Click Stop mid-startup: UI thread MUST return immediately (not block on sync_clock)
        t0 = time.perf_counter()
        gui._on_stop()
        assert (time.perf_counter() - t0) < 0.2

        sync_release.set()
        deadline = time.time() + 3.0
        while (gui._starting or gui._stopping) and time.time() < deadline:
            gui.root.update()
            time.sleep(0.01)

        assert gui._starting is False
        assert gui._stopping is False
        assert gui._agent is None
        assert len(created_agents) == 1
        ag = created_agents[0]
        assert ag.uploader._thread is None or not ag.uploader._thread.is_alive()
        assert str(gui._start_btn.cget("state")) == "normal"

        # Test rapid Start -> Close mid-startup cancels and destroys cleanly
        sync_started.clear()
        sync_release.clear()
        gui._on_save_and_start()
        deadline = time.time() + 2.0
        while not sync_started.is_set() and time.time() < deadline:
            gui.root.update()
            time.sleep(0.01)
        assert sync_started.is_set()

        monkeypatch.setattr("agent.gui.messagebox.askyesno", lambda *_a, **_kw: True)
        gui._on_close()
        assert gui._closing is True
        sync_release.set()
        deadline = time.time() + 3.0
        while gui._stopping and time.time() < deadline:
            try:
                gui.root.update()
            except tk.TclError:
                break
            time.sleep(0.01)
        ag2 = created_agents[-1]
        assert ag2.uploader._thread is None or not ag2.uploader._thread.is_alive()
    finally:
        sync_release.set()
        try:
            gui._closing = True
            gui.root.destroy()
        except Exception:
            pass
