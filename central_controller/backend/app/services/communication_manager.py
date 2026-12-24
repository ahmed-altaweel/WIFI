"""MQTT command dispatch, acknowledgment tracking, timeout sweeping, and telemetry routing."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.core.config import Settings
from app.database.connection import DatabaseManager
from app.database.repositories.command_repo import CommandRepository
from app.database.repositories.device_repo import DeviceRepository
from app.database.repositories.session_repo import SessionRepository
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
    ):
        self.db_manager = db_manager
        self.settings = settings
        self.mqtt_client = mqtt_client
        self.device_manager = device_manager
        self.network_manager = network_manager
        self.ws_manager = ws_manager
        self.cmd_repo = CommandRepository()
        self.device_repo = DeviceRepository()
        self.session_repo = SessionRepository()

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

        message = {
            "command_id": cmd_id,
            "action": action,
            "session_id": session_id,
            "issued_at": now.isoformat(),
            "payload": payload,
        }
        status = "pending"
        if publish:
            published = self.mqtt_client.publish_command(device_id, message)
            status = "delivered" if published else "pending"

        def _persist(session_db):
            cmd = self.cmd_repo.create(
                session_db,
                command_id=cmd_id,
                device_id=device_id,
                action=action,
                payload=payload,
                timeout_at=timeout_at,
                session_id=session_id,
                status=status,
            )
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

        if db is not None:
            return _persist(db)
        with self.db_manager.session() as own_db:
            return _persist(own_db)

    def publish_prepared_command(
        self,
        command_id: str,
        device_id: str,
        action: str,
        payload: Dict[str, Any],
        session_id: Optional[str] = None,
    ) -> bool:
        message = {
            "command_id": command_id,
            "action": action,
            "session_id": session_id,
            "issued_at": datetime.now(timezone.utc).isoformat(),
            "payload": payload,
        }
        published = self.mqtt_client.publish_command(device_id, message)
        if published:
            with self.db_manager.session() as db:
                cmd = self.cmd_repo.get(db, command_id)
                if cmd and cmd.status == "pending":
                    cmd.status = "delivered"
        return published

    def list_commands(self, limit: int = 100) -> List[CommandStatusResponse]:
        with self.db_manager.session() as db:
            return [
                CommandStatusResponse(
                    command_id=c.command_id,
                    device_id=c.device_id,
                    session_id=c.session_id,
                    action=c.action,
                    status=c.status,
                    error_message=c.error_message,
                    sent_at=c.sent_at,
                    acked_at=c.acked_at,
                    timeout_at=c.timeout_at,
                )
                for c in self.cmd_repo.list_recent(db, limit=limit)
            ]

    async def sweep_command_timeouts(self) -> List[str]:
        now = datetime.now(timezone.utc)
        timed_out_ids: List[str] = []
        updates: List[CommandStatusResponse] = []
        with self.db_manager.session() as db:
            expired = self.cmd_repo.list_pending_expired(db, now)
            for cmd in expired:
                cmd.status = "timed_out"
                cmd.error_message = "Command acknowledgment timed out (execution status unknown)"
                db.flush()
                timed_out_ids.append(cmd.command_id)
                updates.append(
                    CommandStatusResponse(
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
                )
        for u in updates:
            await self.ws_manager.broadcast("command_updated", u.model_dump(mode="json"))
            await self.ws_manager.emit_activity(
                "device_error",
                f"Command '{u.action}' ({u.command_id}) to '{u.device_id}' timed out.",
                device_id=u.device_id,
            )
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

        cmd_resp: Optional[CommandStatusResponse] = None
        with self.db_manager.session() as db:
            cmd = self.cmd_repo.update_status(db, command_id, ack_status, error_message=error_message)
            if cmd:
                cmd_resp = CommandStatusResponse(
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
                if ack_status == "failed" and cmd.action == "start_recording":
                    rec_id = payload.get("recording_id")
                    if rec_id:
                        self.session_repo.update_recording_progress(
                            db, rec_id, status="Error", error_message=error_message or "Start failed"
                        )
        if cmd_resp:
            await self.ws_manager.broadcast("command_updated", cmd_resp.model_dump(mode="json"))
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
            session_changed = False
            with self.db_manager.session() as db:
                rec = self.session_repo.update_recording_progress(
                    db,
                    recording_id,
                    status="Recording",
                    local_path=payload.get("local_path"),
                    started_at=now,
                    error_message=None,
                )
                if rec:
                    sess = self.session_repo.get_session(db, rec.session_id)
                    if sess and sess.status in ("Draft", "Scheduled", "Ready", "Completed", "Configuring"):
                        sess.status = "Recording"
                        if not sess.started_at:
                            sess.started_at = now
                        session_changed = True
                self.device_repo.update_heartbeat(
                    db, device_id, status="Recording", recording_status="Recording", metrics=payload.get("metrics", {})
                )
            await self.ws_manager.broadcast("recording_updated", {"recording_id": recording_id, "session_id": session_id, "device_id": device_id, "status": "Recording"})
            if session_changed and session_id:
                await self.ws_manager.broadcast("session_updated", {"session_id": session_id, "status": "Recording"})
            await self.ws_manager.emit_activity(
                "recording_started",
                f"Recording started on '{device_id}' (session {session_id}).",
                device_id=device_id,
                details={"recording_id": recording_id, "session_id": session_id},
            )

        elif event_type == "recording_progress" and recording_id:
            with self.db_manager.session() as db:
                self.session_repo.update_recording_progress(
                    db,
                    recording_id,
                    measurement_count=payload.get("measurement_count"),
                    last_rssi_dbm=payload.get("last_rssi_dbm"),
                    last_reading_at=now,
                )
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
            session_completed = False
            with self.db_manager.session() as db:
                self.session_repo.update_recording_progress(
                    db,
                    recording_id,
                    status=rec_status,
                    measurement_count=payload.get("measurement_count"),
                    error_message=payload.get("error") if rec_status == "Error" else None,
                    stopped_at=now,
                )
                if session_id:
                    sess = self.session_repo.touch_session_stopped_if_idle(db, session_id)
                    if sess and sess.status == "Completed":
                        session_completed = True
                self.device_repo.update_heartbeat(
                    db,
                    device_id,
                    status=dev_status,
                    recording_status=dev_status,
                    metrics=payload.get("metrics", {}),
                    last_error=payload.get("error") if rec_status == "Error" else None,
                )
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
            if session_completed and session_id:
                await self.ws_manager.broadcast("session_updated", {"session_id": session_id, "status": "Completed"})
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
            with self.db_manager.session() as db:
                if recording_id:
                    self.session_repo.update_recording_progress(
                        db, recording_id, status="Error", error_message=err
                    )
                self.device_repo.update_heartbeat(
                    db, device_id, status="Error", recording_status="Error", metrics={}, last_error=err
                )
            await self.ws_manager.emit_activity(
                "device_error",
                f"Error on '{device_id}': {err}",
                device_id=device_id,
                details={"recording_id": recording_id, "session_id": session_id},
            )
