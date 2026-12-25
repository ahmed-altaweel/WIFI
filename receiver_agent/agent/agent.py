"""Top-level ReceiverAgent class orchestrating scanning, recording, heartbeats, and uploads."""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from agent.communication_client import CommunicationClient
from agent.config import AgentConfig
from agent.device_info import DeviceInfo
from agent.file_uploader import FileUploader
from agent.local_storage import LocalStorageManager
from agent.network_scanner import NetworkScanner, WiFiScannerAdapter
from agent.recording_manager import RecordingManager
from agent.wifi_reader import WiFiReader

logger = logging.getLogger("vtw.agent")


class _StartupCancelled(Exception):
    """Internal sentinel raised when stop() cancels an in-flight start()."""


class ReceiverAgent:
    """Autonomous Wi-Fi receiver agent communicating exclusively with the Central Controller."""

    def __init__(self, config: AgentConfig, scanner_adapter: Optional[WiFiScannerAdapter] = None):
        self.config = config
        self.device_info = DeviceInfo(
            device_id=config.device_id,
            controller_url=config.controller_url,
            ntp_server=config.ntp_server,
            local_data_dir=config.local_data_dir,
            allow_clock_update=self._is_recording_idle,
        )
        self.scanner = NetworkScanner(
            preferred_interface=config.preferred_interface,
            adapter=scanner_adapter,
        )
        self.wifi_reader = WiFiReader(self.scanner, self.device_info.synchronized_now)
        self.storage = LocalStorageManager(config.local_data_dir)
        self._stop_event = threading.Event()
        self._stop_lock = threading.Lock()
        self._stopped = False
        self._starting = False
        self._started = False
        self._start_cancelled = False
        self._startup_done_event = threading.Event()
        self._startup_done_event.set()
        self._hb_thread: Optional[threading.Thread] = None
        self._cmd_lock = threading.Lock()
        self._cmd_queue: "queue.Queue[Optional[Dict[str, Any]]]" = queue.Queue()
        self._cmd_worker_thread: Optional[threading.Thread] = None
        self._seen_commands: OrderedDict[str, float] = OrderedDict()
        self._seen_commands_max = 512
        self._scanning = False
        self._upload_status: Optional[str] = None
        self.remote_disconnected = False
        self.remote_disconnect_reason: Optional[str] = None
        self._metrics_lock = threading.Lock()
        self._last_metrics: Dict[str, Any] = {}
        self._cached_ip: str = self.device_info.get_ip_address(config.controller_url)
        self._cached_adapter_name: Optional[str] = self.scanner.adapter_name()
        self._cached_mac_address: Optional[str] = None

        self.uploader = FileUploader(
            config=config,
            storage=self.storage,
            on_status_change=self._handle_upload_status,
        )
        self.comm = CommunicationClient(
            config=config,
            on_command=self._handle_command,
            on_connected=self._on_mqtt_connected,
        )
        self.recording_manager = RecordingManager(
            device_id=config.device_id,
            wifi_reader=self.wifi_reader,
            storage=self.storage,
            uploader=self.uploader,
            time_provider=self.device_info.synchronized_now,
            publish_event=lambda ch, p: self.comm.publish(ch, p),
            on_controller_tz_offset=self.device_info.set_controller_utc_offset,
        )

    def _check_start_cancelled(self) -> None:
        if self._start_cancelled or self._stop_event.is_set():
            raise _StartupCancelled()

    def _rollback_start(
        self,
        started_hb: bool,
        started_comm: bool,
        started_cmd_worker: bool,
        started_uploader: bool,
    ) -> None:
        self._stop_event.set()
        if started_hb and self._hb_thread and self._hb_thread is not threading.current_thread():
            try:
                self._hb_thread.join(timeout=3.0)
            except Exception:
                pass
        if started_comm:
            try:
                self.comm.stop()
            except Exception:
                pass
        if started_cmd_worker:
            try:
                self._stop_command_worker()
            except Exception:
                pass
        if started_uploader:
            try:
                self.uploader.stop()
            except Exception:
                pass
        with self._stop_lock:
            self._stopped = True
            self._started = False

    def start(self) -> None:
        with self._stop_lock:
            if self._starting or self._started:
                return
            self._starting = True
            self._stopped = False
            self._start_cancelled = False
            self._stop_event.clear()
            self._startup_done_event.clear()
            self.remote_disconnected = False
            self.remote_disconnect_reason = None

        started_uploader = False
        started_cmd_worker = False
        started_comm = False
        started_hb = False
        try:
            logger.info(
                "Starting ReceiverAgent '%s' (adapter=%s)",
                self.config.device_id,
                self._cached_adapter_name,
            )
            self._check_start_cancelled()
            recovered = self.storage.recover_orphaned_recordings()
            if recovered:
                logger.info("Recovered %d orphaned recording(s) at startup.", len(recovered))
            self.storage.get_upload_summary()

            self._check_start_cancelled()
            self.device_info.sync_clock()
            if self.device_info._last_sync_monotonic is None:
                self.device_info._last_sync_monotonic = time.monotonic()
            self._cached_adapter_name = self.scanner.adapter_name()
            self._cached_mac_address = self.scanner.mac_address()
            with self._metrics_lock:
                self._last_metrics = self.device_info.collect_metrics()

            self._check_start_cancelled()
            self.uploader.start()
            started_uploader = True

            self._check_start_cancelled()
            self._ensure_command_worker()
            started_cmd_worker = True

            self._check_start_cancelled()
            self.comm.start()
            started_comm = True

            self._check_start_cancelled()
            self._hb_thread = threading.Thread(target=self._heartbeat_loop, name="vtw-heartbeat", daemon=True)
            self._hb_thread.start()
            started_hb = True

            with self._stop_lock:
                self._check_start_cancelled()
                self._started = True
        except _StartupCancelled:
            logger.info("Startup cancelled for ReceiverAgent '%s'; rolling back.", self.config.device_id)
            self._rollback_start(started_hb, started_comm, started_cmd_worker, started_uploader)
        except Exception:
            logger.exception("Startup failed for ReceiverAgent '%s'; rolling back.", self.config.device_id)
            self._rollback_start(started_hb, started_comm, started_cmd_worker, started_uploader)
            raise
        finally:
            with self._stop_lock:
                self._starting = False
                self._startup_done_event.set()

    def stop(self) -> None:
        wait_for_startup = False
        with self._stop_lock:
            self._start_cancelled = True
            self._stop_event.set()
            if self._starting:
                wait_for_startup = True
            elif self._stopped:
                return
            else:
                self._stopped = True

        if wait_for_startup:
            self._startup_done_event.wait(timeout=10.0)
            with self._stop_lock:
                if self._stopped and not self._started:
                    return
                self._stopped = True
                self._started = False

        logger.info("Stopping ReceiverAgent '%s'...", self.config.device_id)
        self._stop_command_worker()
        self.recording_manager.stop_recording()
        self.uploader.stop()
        self.comm.stop()
        if self._hb_thread and self._hb_thread is not threading.current_thread():
            self._hb_thread.join(timeout=3.0)
        with self._stop_lock:
            self._started = False

    def wait_forever(self) -> None:
        while not self._stop_event.is_set():
            self._stop_event.wait(timeout=1.0)

    def retry_uploads_now(self) -> int:
        return self.uploader.retry_now()

    def get_ui_snapshot(self) -> Dict[str, Any]:
        """Return a thread-safe operational snapshot served strictly from memory."""
        with self._metrics_lock:
            metrics = dict(self._last_metrics)
        rec = self.recording_manager.get_status_snapshot()
        upl = self.uploader.get_status_snapshot()
        return {
            "device_id": self.config.device_id,
            "ip_address": self._cached_ip,
            "adapter_name": self._cached_adapter_name,
            "mac_address": self._cached_mac_address,
            "clock_source": self.device_info.clock_source,
            "clock_offset_seconds": self.device_info.clock_offset_seconds,
            "clock_warning": self.device_info.clock_source == "local",
            "mqtt_connected": self.comm.is_connected,
            "mqtt_last_error": self.comm.last_error,
            "mqtt_reconnect_count": self.comm.reconnect_count,
            "status": self._current_status(),
            "scanning": self._scanning,
            "stopped": self._stopped or self._stop_event.is_set(),
            "remote_disconnected": self.remote_disconnected,
            "remote_disconnect_reason": self.remote_disconnect_reason,
            "metrics": metrics,
            "recording": rec,
            "upload": upl,
            "recovery": self.storage.get_recovery_summary(),
        }

    def _is_recording_idle(self) -> bool:
        return (
            self.recording_manager.status == "Idle"
            and self.recording_manager.active_recording_id is None
        )

    def _current_status(self) -> str:
        if self.recording_manager.status in ("Configuring", "Recording", "Stopping", "Error"):
            return self.recording_manager.status
        if self._scanning:
            return "Scanning"
        if self.uploader.is_uploading:
            return "Uploading"
        if self._upload_status == "Upload Complete":
            return "Upload Complete"
        return "Idle"

    def _on_mqtt_connected(self) -> None:
        if self._is_recording_idle() and self.device_info.clock_source != "controller_http":
            self.device_info.sync_clock_from_controller(timeout=1.5)
        self._cached_adapter_name = self.scanner.adapter_name()
        self._cached_mac_address = self.scanner.mac_address()
        reg_payload = self.device_info.collect_registration_info(
            adapter_name=self._cached_adapter_name,
            mac_address=self._cached_mac_address,
        )
        self.comm.publish("register", reg_payload)

    def _handle_upload_status(self, state: str, details: Dict[str, Any]) -> None:
        self._upload_status = state
        if state == "Error":
            self.comm.publish("events", {"event": "upload_error", **details})

    def _heartbeat_loop(self) -> None:
        while not self._stop_event.is_set():
            self.device_info.resync_if_idle(self._is_recording_idle)
            self._cached_ip = self.device_info.get_ip_address(self.config.controller_url)
            self._cached_adapter_name = self.scanner.adapter_name()
            if self._cached_mac_address is None:
                self._cached_mac_address = self.scanner.mac_address()
            metrics = self.device_info.collect_metrics()
            metrics.update(self.recording_manager.get_metrics())
            upload_snap = self.uploader.get_status_snapshot()
            metrics["upload_queue"] = {
                "total": int(upload_snap.get("total", 0)),
                "pending": int(upload_snap.get("pending", 0)),
                "retry_wait": int(upload_snap.get("retry_wait", 0)),
                "failed": int(upload_snap.get("failed", 0)),
                "completed": int(upload_snap.get("completed", 0)),
                "active": bool(upload_snap.get("active", False)),
                "current_file": upload_snap.get("current_file"),
            }
            metrics["last_upload_error"] = upload_snap.get("last_error")
            with self._metrics_lock:
                self._last_metrics = dict(metrics)
            if self.comm.is_connected:
                status = self._current_status()
                hb_payload: Dict[str, Any] = {
                    "status": status,
                    "recording_status": self.recording_manager.status,
                    "active_recording_id": metrics.get("active_recording_id"),
                    "active_session_id": metrics.get("active_session_id"),
                    "metrics": metrics,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }
                if status == "Error" and self.recording_manager.last_error:
                    hb_payload["last_error"] = self.recording_manager.last_error
                self.comm.publish("heartbeat", hb_payload)
            self._stop_event.wait(timeout=self.config.heartbeat_interval_seconds)

    def _ensure_command_worker(self) -> None:
        with self._cmd_lock:
            if self._cmd_worker_thread and self._cmd_worker_thread.is_alive():
                return
            self._cmd_queue = queue.Queue()
            self._cmd_worker_thread = threading.Thread(
                target=self._command_worker_loop, name="vtw-cmd-worker", daemon=True
            )
            self._cmd_worker_thread.start()

    def _stop_command_worker(self) -> None:
        with self._cmd_lock:
            worker = self._cmd_worker_thread
            cmd_queue = self._cmd_queue
        if worker and worker.is_alive():
            cmd_queue.put(None)
            if worker is not threading.current_thread():
                worker.join(timeout=3.0)

    def _command_worker_loop(self) -> None:
        while True:
            cmd = self._cmd_queue.get()
            try:
                if cmd is None:
                    return
                self._execute_command(cmd)
            except Exception as exc:
                logger.exception("Unhandled error in command worker: %s", exc)
            finally:
                self._cmd_queue.task_done()

    def _handle_command(self, cmd: Dict[str, Any]) -> None:
        cmd_id = cmd.get("command_id")
        action = cmd.get("action")
        logger.info("Received command %s (%s)", action, cmd_id)

        cmd_key = str(cmd_id).strip() if cmd_id is not None else ""
        with self._cmd_lock:
            if cmd_key:
                if cmd_key in self._seen_commands:
                    logger.info("Ignoring duplicate command %s (%s)", action, cmd_key)
                    return
                self._seen_commands[cmd_key] = time.monotonic()
                while len(self._seen_commands) > self._seen_commands_max:
                    self._seen_commands.popitem(last=False)
            if self._stopped:
                return
            if not (self._cmd_worker_thread and self._cmd_worker_thread.is_alive()):
                self._cmd_queue = queue.Queue()
                self._cmd_worker_thread = threading.Thread(
                    target=self._command_worker_loop, name="vtw-cmd-worker", daemon=True
                )
                self._cmd_worker_thread.start()
            target_queue = self._cmd_queue

        if cmd_id:
            self.comm.publish("ack", {"command_id": cmd_id, "status": "acknowledged"})
        target_queue.put(cmd)

    def _execute_command(self, cmd: Dict[str, Any]) -> None:
        cmd_id = cmd.get("command_id")
        action = cmd.get("action")
        payload = cmd.get("payload") or {}

        try:
            if action == "refresh_info":
                if self._is_recording_idle():
                    self.device_info.sync_clock()
                self._on_mqtt_connected()
                if cmd_id:
                    self.comm.publish("ack", {"command_id": cmd_id, "status": "executed"})

            elif action == "scan_networks":
                self._execute_scan_command(cmd_id)

            elif action == "start_recording":
                res = self.recording_manager.start_recording(payload)
                if cmd_id:
                    self.comm.publish(
                        "ack",
                        {
                            "command_id": cmd_id,
                            "status": "executed",
                            "recording_id": res.get("recording_id"),
                        },
                    )

            elif action == "stop_recording":
                res = self.recording_manager.stop_recording(
                    session_id=payload.get("session_id"),
                    recording_id=payload.get("recording_id"),
                )
                if res.get("timed_out") or res.get("confirmed") is False:
                    raise TimeoutError(
                        f"Recording '{res.get('recording_id') or payload.get('recording_id')}' did not stop within timeout"
                    )
                if cmd_id:
                    self.comm.publish("ack", {"command_id": cmd_id, "status": "executed"})

            elif action == "disconnect":
                reason = str(payload.get("reason") or "Disconnected by Central Controller")
                self.remote_disconnected = True
                self.remote_disconnect_reason = reason
                if cmd_id:
                    self.comm.publish("ack", {"command_id": cmd_id, "status": "executed"})
                self._stop_event.set()
                threading.Thread(target=self.stop, name="vtw-remote-disconnect", daemon=True).start()

            else:
                raise ValueError(f"Unsupported command action '{action}'")

        except Exception as exc:
            logger.error("Command %s failed: %s", action, exc)
            if cmd_id:
                self.comm.publish(
                    "ack",
                    {
                        "command_id": cmd_id,
                        "status": "failed",
                        "error": str(exc),
                        "recording_id": payload.get("recording_id"),
                    },
                )

    def _execute_scan_command(self, cmd_id: Optional[str]) -> None:
        self._scanning = True
        try:
            scan_id, observations = self.scanner.discover_networks(scan_wait=0.5)
            self.comm.publish(
                "scan_results",
                {
                    "scan_id": scan_id,
                    "timestamp": self.device_info.synchronized_now().isoformat(),
                    "networks": [
                        {
                            "ssid": o.ssid,
                            "bssid": o.bssid,
                            "rssi_dbm": o.rssi_dbm,
                            "frequency_mhz": o.frequency_mhz,
                            "channel": o.channel,
                            "band": o.band,
                            "security": o.security,
                        }
                        for o in observations
                    ],
                },
            )
            if cmd_id:
                self.comm.publish("ack", {"command_id": cmd_id, "status": "executed"})
        except Exception as exc:
            logger.error("Network scan failed: %s", exc)
            if cmd_id:
                self.comm.publish("ack", {"command_id": cmd_id, "status": "failed", "error": str(exc)})
            self.comm.publish("events", {"event": "error", "error": f"Wi-Fi scan failed: {exc}"})
        finally:
            self._scanning = False
