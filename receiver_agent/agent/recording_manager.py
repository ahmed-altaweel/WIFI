"""Recording execution manager handling schema validation, scheduled starts, continuous RSSI acquisition, and safe stopping."""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from agent.data_schema import DataSchema
from agent.data_validator import DataValidator
from agent.file_uploader import FileUploader
from agent.local_storage import LocalStorageManager
from agent.wifi_reader import SelectedNetworkTarget, WiFiReader

logger = logging.getLogger("vtw.agent.recording")


class RecordingManager:
    """Executes an isolated RSSI recording session on the Receiver Agent."""

    def __init__(
        self,
        device_id: str,
        wifi_reader: WiFiReader,
        storage: LocalStorageManager,
        uploader: FileUploader,
        time_provider: Callable[[], datetime],
        publish_event: Callable[[str, Dict[str, Any]], None],
        on_controller_tz_offset: Optional[Callable[[int], None]] = None,
    ):
        self.device_id = device_id
        self.wifi_reader = wifi_reader
        self.storage = storage
        self.uploader = uploader
        self.time_provider = time_provider
        self.publish_event = publish_event
        self.on_controller_tz_offset = on_controller_tz_offset

        self._lock = threading.Lock()
        self._active_recording_id: Optional[str] = None
        self._active_session_id: Optional[str] = None
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._status = "Idle"
        self._measurement_count = 0
        self._last_rssi: Optional[float] = None
        self._last_error: Optional[str] = None
        self._started_at: Optional[datetime] = None
        self._target_count = 0

    @property
    def status(self) -> str:
        return self._status

    @property
    def active_recording_id(self) -> Optional[str]:
        return self._active_recording_id

    @property
    def last_error(self) -> Optional[str]:
        return self._last_error

    def get_metrics(self) -> Dict[str, Any]:
        return {
            "active_session_id": self._active_session_id,
            "active_recording_id": self._active_recording_id,
            "measurement_count": self._measurement_count,
            "last_rssi_dbm": self._last_rssi,
        }

    def get_status_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "status": self._status,
                "session_id": self._active_session_id,
                "recording_id": self._active_recording_id,
                "measurement_count": self._measurement_count,
                "last_rssi_dbm": self._last_rssi,
                "last_error": self._last_error,
                "started_at": self._started_at.isoformat() if self._started_at else None,
                "target_count": self._target_count,
            }

    def start_recording(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        session_id = str(payload.get("session_id") or "")
        recording_id = str(payload.get("recording_id") or "")
        if not session_id or not recording_id:
            raise ValueError("Missing session_id or recording_id")

        with self._lock:
            # Idempotent start if same recording_id already running
            if self._active_recording_id == recording_id and self._thread and self._thread.is_alive():
                return {"recording_id": recording_id, "status": self._status, "idempotent": True}
            if self._thread and self._thread.is_alive():
                raise RuntimeError(
                    f"Another recording '{self._active_recording_id}' is already active on this receiver."
                )
            if self.storage.has_existing_recording_output(session_id, recording_id):
                raise RuntimeError(
                    f"Recording '{recording_id}' already has finalized output on disk and cannot be overwritten."
                )

            raw_offset = payload.get("controller_utc_offset_seconds")
            if raw_offset is not None:
                offset_sec = int(raw_offset)
                if self.on_controller_tz_offset is not None:
                    self.on_controller_tz_offset(offset_sec)
                target_tz = timezone(timedelta(seconds=offset_sec))
            else:
                target_tz = self.time_provider().tzinfo

            schema = DataSchema.from_dict(payload["schema"])
            output_formats = [str(f).upper() for f in (payload.get("output_formats") or schema.output_formats)]
            validator = DataValidator(schema, target_tz=target_tz)

            raw_networks = payload.get("networks") or []
            if not raw_networks:
                raise ValueError("No target networks provided for recording")
            targets = [
                SelectedNetworkTarget(
                    bssid=n["bssid"],
                    ssid=n.get("ssid", ""),
                    transmitter_id=n.get("transmitter_id"),
                )
                for n in raw_networks
            ]

            rec_cfg = payload.get("recording_config") or {}
            scan_interval = float(rec_cfg.get("scan_interval_seconds", 0.5))
            scan_wait = float(rec_cfg.get("scan_wait_seconds", 0.5))
            duration_seconds = rec_cfg.get("duration_seconds")
            auto_stop = bool(rec_cfg.get("auto_stop", True))
            record_missing = bool(rec_cfg.get("record_missing_networks", True))
            scheduled_start_raw = rec_cfg.get("scheduled_start_at")

            metadata = {
                "session_id": session_id,
                "recording_id": recording_id,
                "receiver_id": self.device_id,
                "schema_id": schema.schema_id,
                "schema_version": schema.version,
                "output_formats": output_formats,
                "networks": raw_networks,
                "recording_config": rec_cfg,
                "created_at": self.time_provider().isoformat(),
            }
            writer = self.storage.create_recording_session_files(
                session_id=session_id,
                recording_id=recording_id,
                schema=schema,
                formats=output_formats,
                metadata=metadata,
            )

            self._active_session_id = session_id
            self._active_recording_id = recording_id
            self._measurement_count = 0
            self._last_rssi = None
            self._last_error = None
            self._started_at = None
            self._target_count = len(targets)
            self._status = "Configuring"
            self._stop_event.clear()

            self._thread = threading.Thread(
                target=self._run_loop,
                args=(
                    session_id,
                    recording_id,
                    schema,
                    validator,
                    writer,
                    targets,
                    scan_interval,
                    scan_wait,
                    int(duration_seconds) if duration_seconds else None,
                    auto_stop,
                    record_missing,
                    scheduled_start_raw,
                    metadata,
                ),
                name=f"vtw-rec-{recording_id}",
                daemon=True,
            )
            self._thread.start()
            return {"recording_id": recording_id, "status": "Configuring"}

    def stop_recording(
        self,
        session_id: Optional[str] = None,
        recording_id: Optional[str] = None,
        timeout: float = 15.0,
    ) -> Dict[str, Any]:
        with self._lock:
            if not self._thread or not self._thread.is_alive():
                return {"status": "Idle", "idempotent": True, "confirmed": True}
            if recording_id and self._active_recording_id and recording_id != self._active_recording_id:
                return {"status": self._status, "ignored": True, "confirmed": True}
            if session_id and self._active_session_id and session_id != self._active_session_id:
                return {"status": self._status, "ignored": True, "confirmed": True}
            rec_id = self._active_recording_id
            self._status = "Stopping"
            self._stop_event.set()
            thread = self._thread

        thread.join(timeout=timeout)
        if thread.is_alive():
            return {
                "recording_id": rec_id,
                "status": "Stopping",
                "confirmed": False,
                "timed_out": True,
            }
        return {"recording_id": rec_id, "status": "Stopped", "confirmed": True}

    def _run_loop(
        self,
        session_id: str,
        recording_id: str,
        schema: DataSchema,
        validator: DataValidator,
        writer: Any,
        targets: List[SelectedNetworkTarget],
        scan_interval: float,
        scan_wait: float,
        duration_seconds: Optional[int],
        auto_stop: bool,
        record_missing: bool,
        scheduled_start_raw: Optional[str],
        metadata: Dict[str, Any],
    ) -> None:
        seq = 1
        try:
            # Optional synchronized future start
            if scheduled_start_raw:
                target_dt = datetime.fromisoformat(scheduled_start_raw.replace("Z", "+00:00"))
                if target_dt.tzinfo is None:
                    target_dt = target_dt.replace(tzinfo=self.time_provider().tzinfo or timezone.utc)
                while not self._stop_event.is_set():
                    remaining = (target_dt - self.time_provider()).total_seconds()
                    if remaining <= 0:
                        break
                    self._stop_event.wait(timeout=min(remaining, 0.25))
                if self._stop_event.is_set():
                    writer.finalize()
                    self._status = "Idle"
                    return

            self._status = "Recording"
            start_monotonic = time.monotonic()
            started_dt = self.time_provider()
            self._started_at = started_dt
            metadata["started_at"] = started_dt.isoformat()
            self.storage.update_metadata(session_id, recording_id, metadata)

            self.publish_event(
                "events",
                {
                    "event": "recording_started",
                    "session_id": session_id,
                    "recording_id": recording_id,
                    "local_path": str(writer.recording_dir),
                },
            )

            session_context = {
                "session_id": session_id,
                "recording_id": recording_id,
                "receiver_id": self.device_id,
            }

            while not self._stop_event.is_set():
                if duration_seconds and auto_stop:
                    if (time.monotonic() - start_monotonic) >= duration_seconds:
                        logger.info("Duration %ds reached for %s; auto-stopping.", duration_seconds, recording_id)
                        break

                scan_id, measurements, seq = self.wifi_reader.read_selected(
                    targets=targets,
                    scan_wait=scan_wait,
                    record_missing=record_missing,
                    start_sequence=seq,
                )

                cycle_errors: Dict[str, str] = {}
                for m in measurements:
                    bssid = str(m.get("bssid") or "")
                    if validator.is_duplicate(scan_id, bssid):
                        continue
                    try:
                        record = validator.build_record(m, session_context)
                        writer.write_record(record)
                        self._measurement_count += 1
                        if m.get("rssi_dbm") is not None:
                            self._last_rssi = float(m["rssi_dbm"])
                        elif m.get("status") == "MISSING":
                            cycle_errors[bssid] = "Network temporarily unavailable"
                    except Exception as row_exc:
                        cycle_errors[bssid] = str(row_exc)
                        logger.warning("Validation error for record (%s): %s", bssid, row_exc)

                self.publish_event(
                    "events",
                    {
                        "event": "recording_progress",
                        "session_id": session_id,
                        "recording_id": recording_id,
                        "measurement_count": self._measurement_count,
                        "last_rssi_dbm": self._last_rssi,
                        "network_errors": cycle_errors,
                    },
                )

                if self._stop_event.wait(timeout=scan_interval):
                    break

        except Exception as exc:
            self._last_error = str(exc)
            self._status = "Error"
            logger.exception("Recording loop error (%s): %s", recording_id, exc)
            self.publish_event(
                "events",
                {
                    "event": "error",
                    "session_id": session_id,
                    "recording_id": recording_id,
                    "error": str(exc),
                },
            )
        finally:
            try:
                outputs = writer.finalize()
                finalize_errors = getattr(writer, "finalize_errors", {}) or {}
                if finalize_errors:
                    err_detail = "; ".join(f"{fmt}: {msg}" for fmt, msg in finalize_errors.items())
                    self._last_error = (
                        f"{self._last_error}; Finalization failed: {err_detail}"
                        if self._last_error
                        else f"Finalization failed: {err_detail}"
                    )
                    self._status = "Error"
                metadata["stopped_at"] = self.time_provider().isoformat()
                metadata["measurement_count"] = self._measurement_count
                metadata["outputs"] = [
                    {
                        "filename": o["filename"],
                        "format": o["format"],
                        "checksum": o["checksum"],
                        "size_bytes": o["size_bytes"],
                    }
                    for o in outputs
                ]
                if finalize_errors:
                    metadata["finalize_errors"] = dict(finalize_errors)
                self.storage.update_metadata(session_id, recording_id, metadata)

                for out in outputs:
                    self.storage.enqueue_upload(
                        session_id,
                        recording_id,
                        out,
                        created_at=self.time_provider().isoformat(),
                    )
                if outputs:
                    self.uploader.notify_new_files()
            except Exception as fin_exc:
                logger.exception("Failed finalizing recording %s: %s", recording_id, fin_exc)
                self._last_error = f"{self._last_error}; {fin_exc}" if self._last_error else str(fin_exc)
                self._status = "Error"

            self.publish_event(
                "events",
                {
                    "event": "recording_stopped",
                    "session_id": session_id,
                    "recording_id": recording_id,
                    "measurement_count": self._measurement_count,
                    "status": "Error" if self._status == "Error" else "Stopped",
                    "error": self._last_error,
                },
            )
            if self._status != "Error":
                self._status = "Idle"
            self._active_recording_id = None
            self._active_session_id = None
