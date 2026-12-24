"""MQTT command dispatch, acknowledgment tracking, timeout sweeping, and telemetry routing."""

from __future__ import annotations

import json
import logging
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.core.config import Settings
from app.database.connection import DatabaseManager
from app.database.models_orm import CommandORM
from app.database.repositories.command_repo import CommandRepository
from app.database.repositories.device_repo import DeviceRepository
from app.database.repositories.session_repo import (
    SessionRepository,
    TERMINAL_RECORDING_STATUSES,
)
from app.models.recording import CommandStatusResponse
from app.mqtt.broker_client import ControllerMQTTClient
from app.mqtt.topics import parse_device_topic
from app.services.device_manager import DeviceManager
from app.services.network_manager import NetworkManager
from app.services.websocket_manager import WebSocketManager

logger = logging.getLogger("vtw.controller.comm")


class CommunicationManager:
    """Coordinates commands and incoming device events over MQTT."""

    def __init__(
        self,
        db_manager: DatabaseManager,
        settings: Settings,
        mqtt_client: ControllerMQTTClient,
        device_manager: DeviceManager,
        network_manager: NetworkManager,
        ws_manager: WebSocketManager,
        state_lock: Optional[threading.RLock] = None,
    ):
        self.db_manager = db_manager
        self.settings = settings
        self.mqtt_client = mqtt_client
        self.device_manager = device_manager
        self.network_manager = network_manager
        self.ws_manager = ws_manager
        self._state_lock = state_lock or threading.RLock()
        self.cmd_repo = CommandRepository()
        self.device_repo = DeviceRepository()
        self.session_repo = SessionRepository()

    @staticmethod
    def _cmd_to_response(cmd: CommandORM) -> CommandStatusResponse:
        return CommandStatusResponse(
            command_id=cmd.command_id,
            device_id=cmd.device_id,
            session_id=cmd.session_id,
            action=cmd.action,
            status=cmd.status,
            error_message=cmd.error_message,
            sent_at=cmd.sent_at,
            acked_at=cmd.acked_at,
            timeout_at=cmd.timeout_at,
        )

    def send_command(
        self,
        device_id: str,
        action: str,
        payload: Dict[str, Any],
        session_id: Optional[str] = None,
        command_id: Optional[str] = None,
        db=None,
        publish: bool = True,
    ) -> CommandStatusResponse:
        cmd_id = command_id or f"cmd-{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc)
        timeout_at = now + timedelta(seconds=self.settings.command_timeout_seconds)

        if db is not None and publish:
            raise ValueError("publish must be False when supplying an uncommitted database session")

        def _persist(session_db) -> CommandStatusResponse:
            cmd = self.cmd_repo.create(
                session_db,
                command_id=cmd_id,
                device_id=device_id,
                action=action,
                payload=payload,
                timeout_at=timeout_at,
                session_id=session_id,
                status="pending",
            )
            return self._cmd_to_response(cmd)

        if db is not None:
            return _persist(db)

        # Persist BEFORE publishing so fast ACKs never race ahead of DB commit.
        with self._state_lock, self.db_manager.session() as own_db:
            resp = _persist(own_db)

        if publish:
            self.publish_prepared_command(
                command_id=cmd_id,
                device_id=device_id,
                action=action,
                payload=payload,
                session_id=session_id,
            )
            with self._state_lock, self.db_manager.session() as own_db:
                updated = self.cmd_repo.get(own_db, cmd_id)
                if updated:
                    return self._cmd_to_response(updated)

        return resp

    def publish_prepared_command(
        self,
        command_id: str,
        device_id: str,
        action: str,
        payload: Dict[str, Any],
        session_id: Optional[str] = None,
    ) -> bool:
        now = datetime.now(timezone.utc)
        message = {
            "command_id": command_id,
            "action": action,
            "session_id": session_id,
            "issued_at": now.isoformat(),
            "payload": payload,
        }
        published = self.mqtt_client.publish_command(device_id, message)
        with self._state_lock, self.db_manager.session() as db:
            cmd = self.cmd_repo.get(db, command_id)
            if published:
                if cmd and cmd.status == "pending":
                    self.cmd_repo.update_status(db, command_id, "delivered")
            else:
                err_msg = "MQTT broker unavailable; command not published"
                if cmd and cmd.status == "pending":
                    self.cmd_repo.update_status(db, command_id, "failed", error_message=err_msg)
                rec_id = payload.get("recording_id")
                if rec_id:
                    rec = self.session_repo.get_recording(db, rec_id)
                    if action == "start_recording" and rec and rec.status in ("Configuring", "Scheduled"):
                        self.session_repo.transition_recording_status(
                            db,
                            rec_id,
                            "Error",
                            error_message=err_msg,
                            stopped_at=now,
                        )
                        self.session_repo.reconcile_session_status(db, rec.session_id)
                    elif action == "stop_recording" and rec and rec.status == "Stopping":
                        self.session_repo.transition_recording_status(
                            db,
                            rec_id,
                            "Stopped",
                            error_message=err_msg,
                            stopped_at=now,
                        )
                        self.session_repo.reconcile_session_status(db, rec.session_id)
        return published

    def list_commands(self, limit: int = 100) -> List[CommandStatusResponse]:
        with self.db_manager.session() as db:
            return [self._cmd_to_response(c) for c in self.cmd_repo.list_recent(db, limit=limit)]

    async def sweep_command_timeouts(self) -> List[str]:
        now = datetime.now(timezone.utc)
        timed_out_ids: List[str] = []
        updates: List[CommandStatusResponse] = []
        rec_broadcasts: List[Dict[str, Any]] = []
        sess_broadcasts: Dict[str, str] = {}

        with self._state_lock, self.db_manager.session() as db:
            expired = self.cmd_repo.list_pending_expired(db, now)
            for cmd in expired:
                updated_cmd = self.cmd_repo.update_status(
                    db,
                    cmd.command_id,
                    "timed_out",
                    error_message="Command acknowledgment timed out (execution status unknown)",
                )
                if not updated_cmd:
                    continue
                timed_out_ids.append(updated_cmd.command_id)
                updates.append(self._cmd_to_response(updated_cmd))

                try:
                    payload_data = json.loads(updated_cmd.payload_json or "{}")
                except Exception:
                    payload_data = {}
                rec_id = payload_data.get("recording_id")
                if not rec_id:
                    continue
                rec = self.session_repo.get_recording(db, rec_id)
                if not rec:
                    continue

                if updated_cmd.action == "start_recording" and rec.status in ("Configuring", "Scheduled"):
                    if self.session_repo.transition_recording_status(
                        db,
                        rec.recording_id,
                        "Error",
                        error_message="Start command timed out",
                        stopped_at=now,
                    ):
                        rec_broadcasts.append(
                            {
                                "recording_id": rec.recording_id,
                                "session_id": rec.session_id,
                                "device_id": rec.device_id,
                                "status": "Error",
                            }
                        )
                        sess = self.session_repo.reconcile_session_status(db, rec.session_id)
                        if sess:
                            sess_broadcasts[sess.session_id] = sess.status
                elif updated_cmd.action == "stop_recording" and rec.status == "Stopping":
                    if self.session_repo.transition_recording_status(
                        db,
                        rec.recording_id,
                        "Stopped",
                        error_message="Stop command timed out; device confirmation pending",
                        stopped_at=now,
                    ):
                        rec_broadcasts.append(
                            {
                                "recording_id": rec.recording_id,
                                "session_id": rec.session_id,
                                "device_id": rec.device_id,
                                "status": "Stopped",
                            }
                        )
                        sess = self.session_repo.reconcile_session_status(db, rec.session_id)
                        if sess:
                            sess_broadcasts[sess.session_id] = sess.status

        for u in updates:
            await self.ws_manager.broadcast("command_updated", u.model_dump(mode="json"))
            await self.ws_manager.emit_activity(
                "device_error",
                f"Command '{u.action}' ({u.command_id}) to '{u.device_id}' timed out.",
                device_id=u.device_id,
            )
        for rb in rec_broadcasts:
            await self.ws_manager.broadcast("recording_updated", rb)
        for sid, s_status in sess_broadcasts.items():
            await self.ws_manager.broadcast("session_updated", {"session_id": sid, "status": s_status})
        return timed_out_ids

    async def handle_mqtt_message(self, topic: str, payload: Dict[str, Any]) -> None:
        parsed = parse_device_topic(topic)
        if not parsed:
            return
        device_id = parsed.device_id
        channel = parsed.channel

        # Verify device exists in DB (ignore rogue unprovisioned IDs)
        if not self.device_manager.get_device(device_id):
            logger.warning("Ignoring MQTT message from unknown device_id=%s channel=%s", device_id, channel)
            return

        if channel == "register":
            await self.device_manager.handle_registration(device_id, payload)
        elif channel == "heartbeat":
            await self.device_manager.handle_heartbeat(device_id, payload)
        elif channel == "status":
            state = payload.get("status")
            if state == "Disconnected":
                await self.device_manager.handle_disconnect_event(
                    device_id, reason=payload.get("reason", "MQTT LWT disconnect")
                )
            else:
                await self.device_manager.handle_heartbeat(device_id, payload)
        elif channel == "scan_results":
            await self.network_manager.handle_scan_results(device_id, payload)
        elif channel == "ack":
            await self._handle_command_ack(device_id, payload)
        elif channel == "events":
            await self._handle_device_event(device_id, payload)

    async def _handle_command_ack(self, device_id: str, payload: Dict[str, Any]) -> None:
        command_id = payload.get("command_id")
        ack_status = payload.get("status", "acknowledged")  # acknowledged | executed | failed
        error_message = payload.get("error")
        if not command_id:
            return

        now = datetime.now(timezone.utc)
        cmd_resp: Optional[CommandStatusResponse] = None
        rec_broadcast: Optional[Dict[str, Any]] = None
        sess_broadcast: Optional[Dict[str, Any]] = None

        with self._state_lock, self.db_manager.session() as db:
            cmd = self.cmd_repo.update_status(db, command_id, ack_status, error_message=error_message)
            if not cmd:
                return
            cmd_resp = self._cmd_to_response(cmd)

            try:
                cmd_payload = json.loads(cmd.payload_json or "{}")
            except Exception:
                cmd_payload = {}
            rec_id = payload.get("recording_id") or cmd_payload.get("recording_id")

            if ack_status == "executed" and cmd.action == "start_recording" and rec_id:
                sched_raw = (cmd_payload.get("recording_config") or {}).get("scheduled_start_at")
                if sched_raw:
                    rec = self.session_repo.get_recording(db, rec_id)
                    if rec and rec.status == "Configuring":
                        if self.session_repo.transition_recording_status(db, rec_id, "Scheduled"):
                            rec_broadcast = {
                                "recording_id": rec.recording_id,
                                "session_id": rec.session_id,
                                "device_id": rec.device_id,
                                "status": "Scheduled",
                            }
                            sess = self.session_repo.reconcile_session_status(db, rec.session_id)
                            if sess:
                                sess_broadcast = {"session_id": sess.session_id, "status": sess.status}

            elif ack_status == "failed" and cmd.action in ("start_recording", "stop_recording") and rec_id:
                rec = self.session_repo.get_recording(db, rec_id)
                if rec and (
                    (cmd.action == "start_recording" and rec.status in ("Configuring", "Scheduled"))
                    or (cmd.action == "stop_recording" and rec.status == "Stopping")
                ):
                    default_err = "Start failed" if cmd.action == "start_recording" else "Stop failed"
                    if self.session_repo.transition_recording_status(
                        db,
                        rec_id,
                        "Error",
                        error_message=error_message or default_err,
                        stopped_at=now,
                    ):
                        rec_broadcast = {
                            "recording_id": rec.recording_id,
                            "session_id": rec.session_id,
                            "device_id": rec.device_id,
                            "status": "Error",
                        }
                        sess = self.session_repo.reconcile_session_status(db, rec.session_id)
                        if sess:
                            sess_broadcast = {"session_id": sess.session_id, "status": sess.status}

        if cmd_resp:
            await self.ws_manager.broadcast("command_updated", cmd_resp.model_dump(mode="json"))
            if rec_broadcast:
                await self.ws_manager.broadcast("recording_updated", rec_broadcast)
            if sess_broadcast:
                await self.ws_manager.broadcast("session_updated", sess_broadcast)
            if ack_status == "failed":
                await self.ws_manager.emit_activity(
                    "device_error",
                    f"Command '{cmd_resp.action}' failed on '{device_id}': {error_message}",
                    device_id=device_id,
                )

    async def _handle_device_event(self, device_id: str, payload: Dict[str, Any]) -> None:
        event_type = payload.get("event")
        recording_id = payload.get("recording_id")
        session_id = payload.get("session_id")
        now = datetime.now(timezone.utc)

        if event_type == "recording_started" and recording_id:
            sess_broadcast: Optional[Dict[str, Any]] = None
            accepted = False
            with self._state_lock, self.db_manager.session() as db:
                rec = self.session_repo.get_recording(db, recording_id)
                intent = self.session_repo.get_stop_intent(db, recording_id)
                if not rec or rec.status in TERMINAL_RECORDING_STATUSES or rec.status == "Stopping" or intent is not None:
                    logger.warning(
                        "Ignoring recording_started for %s in state=%s (stop_intent=%s)",
                        recording_id,
                        rec.status if rec else "missing",
                        intent is not None,
                    )
                    return
                updated = self.session_repo.transition_recording_status(
                    db,
                    recording_id,
                    "Recording",
                    local_path=payload.get("local_path"),
                    started_at=rec.started_at or now,
                    clear_error=True,
                )
                if updated:
                    accepted = True
                    sess = self.session_repo.reconcile_session_status(db, updated.session_id)
                    if sess:
                        sess_broadcast = {"session_id": sess.session_id, "status": sess.status}
                    self.device_repo.update_heartbeat(
                        db,
                        device_id,
                        status="Recording",
                        recording_status="Recording",
                        metrics=payload.get("metrics", {}),
                    )
            if not accepted:
                return
            await self.ws_manager.broadcast(
                "recording_updated",
                {"recording_id": recording_id, "session_id": session_id, "device_id": device_id, "status": "Recording"},
            )
            if sess_broadcast:
                await self.ws_manager.broadcast("session_updated", sess_broadcast)
            await self.ws_manager.emit_activity(
                "recording_started",
                f"Recording started on '{device_id}' (session {session_id}).",
                device_id=device_id,
                details={"recording_id": recording_id, "session_id": session_id},
            )

        elif event_type == "recording_progress" and recording_id:
            sess_broadcast = None
            accepted = False
            with self._state_lock, self.db_manager.session() as db:
                rec = self.session_repo.get_recording(db, recording_id)
                if not rec or rec.status in TERMINAL_RECORDING_STATUSES:
                    return
                next_status = "Recording" if rec.status in ("Configuring", "Scheduled") else None
                updated = self.session_repo.update_recording_progress(
                    db,
                    recording_id,
                    status=next_status,
                    started_at=now if next_status == "Recording" and not rec.started_at else None,
                    measurement_count=payload.get("measurement_count"),
                    last_rssi_dbm=payload.get("last_rssi_dbm"),
                    last_reading_at=now,
                )
                if updated:
                    accepted = True
                    if next_status == "Recording":
                        sess = self.session_repo.reconcile_session_status(db, updated.session_id)
                        if sess:
                            sess_broadcast = {"session_id": sess.session_id, "status": sess.status}
            if not accepted:
                return
            if sess_broadcast:
                await self.ws_manager.broadcast("session_updated", sess_broadcast)
            await self.ws_manager.broadcast(
                "recording_progress",
                {
                    "recording_id": recording_id,
                    "session_id": session_id,
                    "device_id": device_id,
                    "measurement_count": payload.get("measurement_count", 0),
                    "last_rssi_dbm": payload.get("last_rssi_dbm"),
                    "last_reading_at": now.isoformat(),
                    "network_errors": payload.get("network_errors", {}),
                },
            )

        elif event_type == "recording_stopped" and recording_id:
            rec_status = "Error" if payload.get("status") == "Error" else "Stopped"
            dev_status = "Error" if rec_status == "Error" else "Idle"
            sess_broadcast = None
            accepted = False
            with self._state_lock, self.db_manager.session() as db:
                rec = self.session_repo.get_recording(db, recording_id)
                if not rec:
                    return
                had_intent = self.session_repo.clear_stop_intent(db, recording_id)
                if rec.status in TERMINAL_RECORDING_STATUSES:
                    # Reconciled stop confirmation after offline/timed-out stop: keep terminal Stopped, backfill count if missing.
                    if rec.status == "Stopped" and had_intent:
                        mc = payload.get("measurement_count")
                        if mc is not None and (rec.measurement_count or 0) == 0:
                            rec.measurement_count = int(mc)
                        if payload.get("error") is None and rec.error_message and "offline" in rec.error_message.lower():
                            rec.error_message = None
                        self.device_repo.update_heartbeat(
                            db,
                            device_id,
                            status=dev_status,
                            recording_status=dev_status,
                            metrics=payload.get("metrics", {}),
                        )
                        db.flush()
                        accepted = True
                    else:
                        return
                else:
                    updated = self.session_repo.transition_recording_status(
                        db,
                        recording_id,
                        rec_status,
                        measurement_count=payload.get("measurement_count"),
                        error_message=payload.get("error") if rec_status == "Error" else None,
                        clear_error=(rec_status != "Error"),
                        stopped_at=now,
                    )
                    if updated:
                        accepted = True
                        sess = self.session_repo.reconcile_session_status(db, updated.session_id)
                        if sess:
                            sess_broadcast = {"session_id": sess.session_id, "status": sess.status}
                        self.device_repo.update_heartbeat(
                            db,
                            device_id,
                            status=dev_status,
                            recording_status=dev_status,
                            metrics=payload.get("metrics", {}),
                            last_error=payload.get("error") if rec_status == "Error" else None,
                        )
            if not accepted:
                return
            await self.ws_manager.broadcast(
                "recording_updated",
                {
                    "recording_id": recording_id,
                    "session_id": session_id,
                    "device_id": device_id,
                    "status": rec_status,
                    "measurement_count": payload.get("measurement_count"),
                },
            )
            if sess_broadcast:
                await self.ws_manager.broadcast("session_updated", sess_broadcast)
            await self.ws_manager.emit_activity(
                "recording_stopped",
                f"Recording stopped on '{device_id}' ({payload.get('measurement_count', 0)} measurements).",
                device_id=device_id,
                details={"recording_id": recording_id, "session_id": session_id},
            )

        elif event_type == "upload_error" or (
            event_type == "error" and str(payload.get("error") or "").startswith("Upload failed")
        ):
            err = payload.get("error", "Unknown upload error")
            await self.ws_manager.emit_activity(
                "upload_failed",
                f"Upload failed on '{device_id}': {err}",
                device_id=device_id,
                details={"recording_id": recording_id, "session_id": session_id},
            )

        elif event_type == "error":
            err = payload.get("error", "Unknown device error")
            sess_broadcast = None
            rec_broadcast: Optional[Dict[str, Any]] = None
            with self._state_lock, self.db_manager.session() as db:
                if recording_id:
                    rec = self.session_repo.get_recording(db, recording_id)
                    if rec and rec.status not in TERMINAL_RECORDING_STATUSES:
                        if self.session_repo.transition_recording_status(
                            db,
                            recording_id,
                            "Error",
                            error_message=err,
                            stopped_at=now,
                        ):
                            rec_broadcast = {
                                "recording_id": rec.recording_id,
                                "session_id": rec.session_id,
                                "device_id": rec.device_id,
                                "status": "Error",
                            }
                            sess = self.session_repo.reconcile_session_status(db, rec.session_id)
                            if sess:
                                sess_broadcast = {"session_id": sess.session_id, "status": sess.status}
                self.device_repo.update_heartbeat(
                    db, device_id, status="Error", recording_status="Error", metrics={}, last_error=err
                )
            if rec_broadcast:
                await self.ws_manager.broadcast("recording_updated", rec_broadcast)
            if sess_broadcast:
                await self.ws_manager.broadcast("session_updated", sess_broadcast)
            await self.ws_manager.emit_activity(
                "device_error",
                f"Error on '{device_id}': {err}",
                device_id=device_id,
                details={"recording_id": recording_id, "session_id": session_id},
            )
