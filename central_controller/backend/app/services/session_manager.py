"""Recording session lifecycle, pre-start validation, schema distribution, and remote control."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional

from app.database.connection import DatabaseManager
from app.database.models_orm import RecordingORM, RecordingSessionORM, ensure_utc
from app.database.repositories.device_repo import DeviceRepository
from app.database.repositories.network_repo import NetworkRepository
from app.database.repositories.schema_repo import SchemaRepository
from app.database.repositories.session_repo import (
    ACTIVE_RECORDING_STATUSES,
    SessionRepository,
    TERMINAL_RECORDING_STATUSES,
)
from app.models.recording import RecordingResponse
from app.models.session import (
    SessionCreate,
    SessionResponse,
    SessionStartRequest,
    SessionStopRequest,
    SessionUpdate,
    SessionValidationResult,
    StorageConfig,
    ValidationIssue,
)
from app.services.communication_manager import CommunicationManager
from app.services.schema_manager import SchemaManager
from app.services.storage_manager import StorageManager
from app.services.websocket_manager import WebSocketManager


class SessionManager:
    def __init__(
        self,
        db_manager: DatabaseManager,
        schema_manager: SchemaManager,
        storage_manager: StorageManager,
        comm_manager: CommunicationManager,
        ws_manager: WebSocketManager,
    ):
        self.db_manager = db_manager
        self.schema_manager = schema_manager
        self.storage_manager = storage_manager
        self.comm_manager = comm_manager
        self.ws_manager = ws_manager
        self._state_lock = comm_manager._state_lock
        self.repo = SessionRepository()
        self.device_repo = DeviceRepository()
        self.network_repo = NetworkRepository()
        self.schema_repo = SchemaRepository()

    def _expire_stale_active_recordings_for_device(self, db, device_id: str) -> None:
        now = datetime.now(timezone.utc)
        for rec in self.repo.list_active_recordings_for_device(db, device_id):
            if rec.status not in ("Configuring", "Scheduled", "Stopping"):
                continue
            cmd = self.comm_manager.cmd_repo.get(db, rec.command_id) if rec.command_id else None
            is_dead = False
            if cmd is None:
                is_dead = rec.status == "Configuring"
            elif cmd.status in ("failed", "timed_out"):
                is_dead = True
            elif (
                cmd.status in ("pending", "delivered", "acknowledged")
                and cmd.timeout_at is not None
                and cmd.timeout_at < now
            ):
                self.comm_manager.cmd_repo.update_status(
                    db,
                    cmd.command_id,
                    "timed_out",
                    error_message="Command acknowledgment timed out (execution status unknown)",
                )
                is_dead = True

            if is_dead:
                target_status = "Stopped" if rec.status == "Stopping" else "Error"
                msg = (
                    "Stop command timed out; device confirmation pending"
                    if target_status == "Stopped"
                    else "Start command failed or timed out"
                )
                self.repo.transition_recording_status(
                    db,
                    rec.recording_id,
                    target_status,
                    error_message=rec.error_message or msg,
                    stopped_at=now,
                )
                self.repo.reconcile_session_status(db, rec.session_id)

    @staticmethod
    def _to_response(orm: RecordingSessionORM) -> SessionResponse:
        return SessionResponse(
            session_id=orm.session_id,
            name=orm.name,
            description=orm.description,
            status=orm.status,
            schema_id=orm.schema_id,
            schema_version=orm.schema_version,
            output_formats=json.loads(orm.output_formats_json),
            selected_receivers=json.loads(orm.selected_receivers_json),
            network_selections=json.loads(orm.network_selections_json),
            recording_config=json.loads(orm.recording_config_json),
            storage_config=json.loads(orm.storage_config_json),
            scheduled_start_at=orm.scheduled_start_at,
            created_at=orm.created_at,
            started_at=orm.started_at,
            stopped_at=orm.stopped_at,
        )

    @staticmethod
    def _rec_to_response(rec: RecordingORM) -> RecordingResponse:
        return RecordingResponse(
            recording_id=rec.recording_id,
            session_id=rec.session_id,
            device_id=rec.device_id,
            status=rec.status,
            command_id=rec.command_id,
            schema_version=rec.schema_version,
            measurement_count=rec.measurement_count,
            last_rssi_dbm=rec.last_rssi_dbm,
            last_reading_at=rec.last_reading_at,
            error_message=rec.error_message,
            local_path=rec.local_path,
            started_at=rec.started_at,
            stopped_at=rec.stopped_at,
        )

    def list_sessions(self) -> List[SessionResponse]:
        with self.db_manager.session() as db:
            return [self._to_response(s) for s in self.repo.list_sessions(db)]

    def get_session(self, session_id: str) -> Optional[SessionResponse]:
        with self.db_manager.session() as db:
            s = self.repo.get_session(db, session_id)
            return self._to_response(s) if s else None

    def list_recordings(self, session_id: str) -> List[RecordingResponse]:
        with self.db_manager.session() as db:
            return [self._rec_to_response(r) for r in self.repo.list_recordings_for_session(db, session_id)]

    def create_session(self, payload: SessionCreate) -> SessionResponse:
        storage_errors = self.storage_manager.validate_storage_config(payload.storage_config)
        if storage_errors:
            raise ValueError("; ".join(storage_errors))

        with self.db_manager.session() as db:
            schema = self.schema_repo.get(db, payload.schema_id)
            if not schema:
                raise ValueError(f"Data schema '{payload.schema_id}' not found.")

            # Pull saved network selections from repository if caller omitted explicit per-device list
            net_sel: Dict[str, List[dict]] = {}
            for dev_id in payload.selected_receivers:
                if dev_id in payload.network_selections and payload.network_selections[dev_id]:
                    net_sel[dev_id] = [t.model_dump() for t in payload.network_selections[dev_id]]
                else:
                    mappings = [
                        m for m in self.network_repo.list_mappings_for_device(db, dev_id) if m.selected
                    ]
                    net_sel[dev_id] = [
                        {"bssid": m.bssid, "ssid": m.ssid, "transmitter_id": m.transmitter_id}
                        for m in mappings
                    ]

            session_id = f"sess-{uuid.uuid4().hex[:10]}"
            orm = RecordingSessionORM(
                session_id=session_id,
                name=payload.name,
                description=payload.description,
                status="Draft",
                schema_id=schema.schema_id,
                schema_version=schema.version,
                output_formats_json=json.dumps([f.value for f in payload.output_formats]),
                selected_receivers_json=json.dumps(payload.selected_receivers),
                network_selections_json=json.dumps(net_sel),
                recording_config_json=json.dumps(payload.recording_config.model_dump(mode="json")),
                storage_config_json=json.dumps(payload.storage_config.model_dump(mode="json")),
                scheduled_start_at=ensure_utc(payload.recording_config.scheduled_start_at),
            )
            self.repo.create_session(db, orm)
            return self._to_response(orm)

    def update_session(self, session_id: str, payload: SessionUpdate) -> SessionResponse:
        with self._state_lock, self.db_manager.session() as db:
            sess = self.repo.get_session(db, session_id)
            if not sess:
                raise KeyError(f"Session '{session_id}' not found")
            recs = self.repo.list_recordings_for_session(db, session_id)
            if sess.status in ACTIVE_RECORDING_STATUSES or any(
                r.status in ACTIVE_RECORDING_STATUSES for r in recs
            ):
                raise ValueError("Cannot edit a session while any recording is active. Stop recording first.")

            if payload.name is not None:
                sess.name = payload.name
            if payload.description is not None:
                sess.description = payload.description
            if payload.selected_receivers is not None:
                sess.selected_receivers_json = json.dumps(payload.selected_receivers)
            if payload.network_selections is not None:
                sess.network_selections_json = json.dumps(
                    {k: [i.model_dump() for i in v] for k, v in payload.network_selections.items()}
                )
            if payload.schema_id is not None:
                schema = self.schema_repo.get(db, payload.schema_id)
                if not schema:
                    raise ValueError(f"Schema '{payload.schema_id}' not found")
                sess.schema_id = schema.schema_id
                sess.schema_version = schema.version
            if payload.output_formats is not None:
                sess.output_formats_json = json.dumps([f.value for f in payload.output_formats])
            if payload.recording_config is not None:
                sess.recording_config_json = json.dumps(payload.recording_config.model_dump(mode="json"))
                sess.scheduled_start_at = ensure_utc(payload.recording_config.scheduled_start_at)
            if payload.storage_config is not None:
                errs = self.storage_manager.validate_storage_config(payload.storage_config)
                if errs:
                    raise ValueError("; ".join(errs))
                sess.storage_config_json = json.dumps(payload.storage_config.model_dump(mode="json"))
            db.flush()
            return self._to_response(sess)

    def validate_session(
        self, session_id: str, target_devices: Optional[List[str]] = None
    ) -> SessionValidationResult:
        issues: List[ValidationIssue] = []
        offline_devices: List[str] = []

        with self._state_lock, self.db_manager.session() as db:
            sess = self.repo.get_session(db, session_id)
            if not sess:
                return SessionValidationResult(
                    valid=False,
                    issues=[ValidationIssue(severity="error", code="session_not_found", message="Session not found")],
                )
            selected_receivers = target_devices or json.loads(sess.selected_receivers_json)
            if not selected_receivers:
                issues.append(ValidationIssue(severity="error", code="no_receivers", message="No receivers selected"))

            net_sel = json.loads(sess.network_selections_json)
            storage_cfg = StorageConfig(**json.loads(sess.storage_config_json))
            for err in self.storage_manager.validate_storage_config(storage_cfg):
                issues.append(ValidationIssue(severity="error", code="invalid_storage", message=err))

            schema_snap = self.schema_repo.get_version(db, sess.schema_id, sess.schema_version)
            if not schema_snap:
                issues.append(
                    ValidationIssue(
                        severity="error",
                        code="invalid_schema",
                        message=f"Schema '{sess.schema_id}' v{sess.schema_version} not found",
                    )
                )

            for dev_id in selected_receivers:
                dev = self.device_repo.get(db, dev_id)
                if not dev:
                    issues.append(
                        ValidationIssue(
                            device_id=dev_id,
                            severity="error",
                            code="device_missing",
                            message=f"Receiver '{dev_id}' is not registered.",
                        )
                    )
                    continue
                if not dev.enabled:
                    issues.append(
                        ValidationIssue(
                            device_id=dev_id,
                            severity="error",
                            code="device_disabled",
                            message=f"Receiver '{dev_id}' is administratively disabled.",
                        )
                    )
                if not dev.online:
                    offline_devices.append(dev_id)
                    issues.append(
                        ValidationIssue(
                            device_id=dev_id,
                            severity="warning",
                            code="device_offline",
                            message=f"Receiver '{dev_id}' is currently offline.",
                        )
                    )
                elif not dev.adapter_info:
                    issues.append(
                        ValidationIssue(
                            device_id=dev_id,
                            severity="error",
                            code="no_adapter",
                            message=f"Receiver '{dev_id}' has no valid Wi-Fi adapter reported.",
                        )
                    )
                targets = net_sel.get(dev_id, [])
                if not targets:
                    issues.append(
                        ValidationIssue(
                            device_id=dev_id,
                            severity="error",
                            code="no_networks",
                            message=f"Receiver '{dev_id}' has no selected Wi-Fi networks.",
                        )
                    )
                self._expire_stale_active_recordings_for_device(db, dev_id)
                other_active = self.repo.get_any_active_recording_for_device(
                    db, dev_id, exclude_session_id=session_id
                )
                if other_active:
                    issues.append(
                        ValidationIssue(
                            device_id=dev_id,
                            severity="error",
                            code="device_busy",
                            message=f"Receiver '{dev_id}' is already active in session '{other_active.session_id}'.",
                        )
                    )

        has_errors = any(i.severity == "error" for i in issues)
        return SessionValidationResult(
            valid=not has_errors and len(offline_devices) == 0,
            issues=issues,
            offline_devices=offline_devices,
        )

    async def start_session(self, session_id: str, req: SessionStartRequest) -> Dict[str, object]:
        validation = self.validate_session(session_id, target_devices=req.device_ids)
        hard_errors = [i for i in validation.issues if i.severity == "error"]
        if hard_errors:
            raise ValueError("; ".join(i.message for i in hard_errors))
        if validation.offline_devices and not req.exclude_offline:
            raise ValueError(
                f"Offline receivers selected: {', '.join(validation.offline_devices)}. "
                "Wait for reconnection or pass exclude_offline=true."
            )

        with self._state_lock, self.db_manager.session() as db:
            sess = self.repo.get_session(db, session_id)
            if not sess:
                raise KeyError("Session not found")

            schema_snap = self.schema_repo.get_version(db, sess.schema_id, sess.schema_version)
            if not schema_snap:
                raise ValueError("Schema version snapshot missing")

            schema_payload = {
                "schema_id": schema_snap.schema_id,
                "version": schema_snap.version,
                "name": schema_snap.name,
                "fields": json.loads(schema_snap.fields_json),
                "output_formats": json.loads(sess.output_formats_json),
            }
            rec_cfg = json.loads(sess.recording_config_json)
            if req.scheduled_start_at:
                sched_utc = ensure_utc(req.scheduled_start_at)
                rec_cfg["scheduled_start_at"] = sched_utc.isoformat()
                sess.scheduled_start_at = sched_utc

            selected = req.device_ids or json.loads(sess.selected_receivers_json)
            net_sel = json.loads(sess.network_selections_json)

            started_rec_ids: List[str] = []
            skipped_offline: List[str] = []
            failed_devices: Dict[str, str] = {}
            pending_dispatches: List[tuple[str, str, Dict[str, object]]] = []

            controller_now = datetime.now().astimezone()
            controller_offset = controller_now.utcoffset()
            controller_utc_offset_seconds = (
                int(round(controller_offset.total_seconds())) if controller_offset is not None else 0
            )

            for dev_id in selected:
                dev = self.device_repo.get(db, dev_id)
                if not dev or not dev.online:
                    skipped_offline.append(dev_id)
                    continue

                self._expire_stale_active_recordings_for_device(db, dev_id)
                other_active = self.repo.get_any_active_recording_for_device(
                    db, dev_id, exclude_session_id=session_id
                )
                if other_active:
                    raise ValueError(
                        f"Receiver '{dev_id}' is already active in session '{other_active.session_id}'."
                    )

                # Idempotent START: reuse only genuinely active non-expired recording in this session
                existing_active = self.repo.get_active_recording_for_device(db, session_id, dev_id)
                if existing_active:
                    started_rec_ids.append(existing_active.recording_id)
                    continue

                recording_id = f"rec-{uuid.uuid4().hex[:12]}"
                rec = RecordingORM(
                    recording_id=recording_id,
                    session_id=session_id,
                    device_id=dev_id,
                    status="Configuring",
                    schema_version=sess.schema_version,
                )
                self.repo.create_recording(db, rec)
                db.flush()

                try:
                    cmd_payload = {
                        "session_id": session_id,
                        "recording_id": recording_id,
                        "schema": schema_payload,
                        "output_formats": json.loads(sess.output_formats_json),
                        "networks": net_sel.get(dev_id, []),
                        "recording_config": rec_cfg,
                        "controller_utc_offset_seconds": controller_utc_offset_seconds,
                    }
                    cmd_resp = self.comm_manager.send_command(
                        device_id=dev_id,
                        action="start_recording",
                        payload=cmd_payload,
                        session_id=session_id,
                        db=db,
                        publish=False,
                    )
                    rec.command_id = cmd_resp.command_id
                    db.flush()
                    started_rec_ids.append(recording_id)
                    pending_dispatches.append((cmd_resp.command_id, dev_id, cmd_payload))
                except Exception as exc:
                    self.repo.transition_recording_status(
                        db,
                        recording_id,
                        "Error",
                        error_message=str(exc),
                        stopped_at=datetime.now(timezone.utc),
                    )
                    started_rec_ids.append(recording_id)
                    failed_devices[dev_id] = str(exc)

            if started_rec_ids:
                if rec_cfg.get("scheduled_start_at") and not failed_devices:
                    sess.status = "Scheduled"
                else:
                    self.repo.reconcile_session_status(db, session_id)
                    if sess.status == "Draft":
                        sess.status = "Scheduled" if rec_cfg.get("scheduled_start_at") else "Configuring"
                db.flush()

        for cmd_id, dev_id, cmd_payload in pending_dispatches:
            published = self.comm_manager.publish_prepared_command(
                command_id=cmd_id,
                device_id=dev_id,
                action="start_recording",
                payload=cmd_payload,
                session_id=session_id,
            )
            if not published:
                failed_devices[dev_id] = "MQTT broker unavailable; command not published"

        with self._state_lock, self.db_manager.session() as db:
            sess = self.repo.get_session(db, session_id)
            if started_rec_ids and not (rec_cfg.get("scheduled_start_at") and not failed_devices):
                self.repo.reconcile_session_status(db, session_id)
            sess_resp = self._to_response(sess)
            started_recordings = [
                self._rec_to_response(r)
                for rid in started_rec_ids
                if (r := self.repo.get_recording(db, rid)) is not None
            ]

        await self.ws_manager.broadcast("session_updated", sess_resp.model_dump(mode="json"))
        for rec_r in started_recordings:
            if rec_r.status == "Error":
                await self.ws_manager.broadcast(
                    "recording_updated",
                    {
                        "recording_id": rec_r.recording_id,
                        "session_id": rec_r.session_id,
                        "device_id": rec_r.device_id,
                        "status": rec_r.status,
                    },
                )
        return {
            "session": sess_resp.model_dump(mode="json"),
            "recordings": [r.model_dump(mode="json") for r in started_recordings],
            "skipped_offline": skipped_offline,
            "failed_devices": failed_devices,
        }

    async def stop_session(self, session_id: str, req: SessionStopRequest) -> Dict[str, object]:
        pending_stops: List[tuple[str, str, Dict[str, str]]] = []
        now = datetime.now(timezone.utc)
        with self._state_lock, self.db_manager.session() as db:
            sess = self.repo.get_session(db, session_id)
            if not sess:
                raise KeyError("Session not found")

            target_ids = set(req.device_ids) if req.device_ids else None
            recs = self.repo.list_recordings_for_session(db, session_id)
            stopped_cmd_ids: List[str] = []
            for rec in recs:
                if target_ids is not None and rec.device_id not in target_ids:
                    continue
                # Idempotent STOP: skip terminal recordings
                if rec.status in TERMINAL_RECORDING_STATUSES:
                    continue
                # Idempotent STOP: skip if a non-expired stop_recording command is already active
                if rec.status == "Stopping" and rec.command_id:
                    existing_cmd = self.comm_manager.cmd_repo.get(db, rec.command_id)
                    if (
                        existing_cmd
                        and existing_cmd.action == "stop_recording"
                        and existing_cmd.status in ("pending", "delivered", "acknowledged")
                        and (existing_cmd.timeout_at is None or existing_cmd.timeout_at >= now)
                    ):
                        continue

                dev = self.device_repo.get(db, rec.device_id)
                if not dev or not dev.online:
                    self.repo.transition_recording_status(
                        db,
                        rec.recording_id,
                        "Stopped",
                        error_message=rec.error_message or "Device offline when stop requested",
                        stopped_at=now,
                    )
                    self.repo.upsert_stop_intent(
                        db,
                        rec.recording_id,
                        rec.session_id,
                        rec.device_id,
                        reason="offline_stop",
                    )
                    continue

                if rec.status != "Stopping":
                    self.repo.transition_recording_status(db, rec.recording_id, "Stopping")
                stop_payload = {"session_id": session_id, "recording_id": rec.recording_id}
                cmd = self.comm_manager.send_command(
                    device_id=rec.device_id,
                    action="stop_recording",
                    payload=stop_payload,
                    session_id=session_id,
                    db=db,
                    publish=False,
                )
                rec.command_id = cmd.command_id
                self.repo.upsert_stop_intent(
                    db,
                    rec.recording_id,
                    rec.session_id,
                    rec.device_id,
                    reason="stop_requested",
                    dispatched_at=now,
                )
                db.flush()
                stopped_cmd_ids.append(cmd.command_id)
                pending_stops.append((cmd.command_id, rec.device_id, stop_payload))

            self.repo.reconcile_session_status(db, session_id)

        for cmd_id, dev_id, stop_payload in pending_stops:
            self.comm_manager.publish_prepared_command(
                command_id=cmd_id,
                device_id=dev_id,
                action="stop_recording",
                payload=stop_payload,
                session_id=session_id,
            )

        with self._state_lock, self.db_manager.session() as db:
            sess = self.repo.get_session(db, session_id)
            sess_resp = self._to_response(sess)
            stopped_cmds = [
                self.comm_manager._cmd_to_response(c).model_dump(mode="json")
                for cid in stopped_cmd_ids
                if (c := self.comm_manager.cmd_repo.get(db, cid)) is not None
            ]

        await self.ws_manager.broadcast("session_updated", sess_resp.model_dump(mode="json"))
        return {"session": sess_resp.model_dump(mode="json"), "commands": stopped_cmds}
