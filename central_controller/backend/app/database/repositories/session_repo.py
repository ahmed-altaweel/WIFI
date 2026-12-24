"""Recording sessions and per-receiver recording instances repository."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.models_orm import RecordingORM, RecordingSessionORM, RecordingStopIntentORM

ACTIVE_RECORDING_STATUSES = ("Configuring", "Scheduled", "Recording", "Stopping")
TERMINAL_RECORDING_STATUSES = ("Stopped", "Error")
ALLOWED_RECORDING_TRANSITIONS = {
    "Configuring": {"Scheduled", "Recording", "Stopping", "Stopped", "Error"},
    "Scheduled": {"Recording", "Stopping", "Stopped", "Error"},
    "Recording": {"Stopping", "Stopped", "Error"},
    "Stopping": {"Stopped", "Error"},
    "Stopped": set(),
    "Error": set(),
}


class SessionRepository:
    def list_sessions(self, db: Session) -> List[RecordingSessionORM]:
        stmt = select(RecordingSessionORM).order_by(RecordingSessionORM.created_at.desc())
        return list(db.scalars(stmt).all())

    def get_session(self, db: Session, session_id: str) -> Optional[RecordingSessionORM]:
        return db.get(RecordingSessionORM, session_id)

    def create_session(self, db: Session, obj: RecordingSessionORM) -> RecordingSessionORM:
        db.add(obj)
        db.flush()
        return obj

    def list_recordings_for_session(self, db: Session, session_id: str) -> List[RecordingORM]:
        stmt = (
            select(RecordingORM)
            .where(RecordingORM.session_id == session_id)
            .order_by(RecordingORM.started_at.desc().nulls_last(), RecordingORM.device_id)
        )
        return list(db.scalars(stmt).all())

    def get_recording(self, db: Session, recording_id: str) -> Optional[RecordingORM]:
        return db.get(RecordingORM, recording_id)

    def get_active_recording_for_device(self, db: Session, session_id: str, device_id: str) -> Optional[RecordingORM]:
        stmt = select(RecordingORM).where(
            RecordingORM.session_id == session_id,
            RecordingORM.device_id == device_id,
            RecordingORM.status.in_(ACTIVE_RECORDING_STATUSES),
        )
        return db.scalar(stmt)

    def get_any_active_recording_for_device(
        self,
        db: Session,
        device_id: str,
        exclude_session_id: Optional[str] = None,
    ) -> Optional[RecordingORM]:
        stmt = select(RecordingORM).where(
            RecordingORM.device_id == device_id,
            RecordingORM.status.in_(ACTIVE_RECORDING_STATUSES),
        )
        if exclude_session_id is not None:
            stmt = stmt.where(RecordingORM.session_id != exclude_session_id)
        return db.scalar(stmt)

    def list_active_recordings_for_device(self, db: Session, device_id: str) -> List[RecordingORM]:
        stmt = select(RecordingORM).where(
            RecordingORM.device_id == device_id,
            RecordingORM.status.in_(ACTIVE_RECORDING_STATUSES),
        )
        return list(db.scalars(stmt).all())

    def create_recording(self, db: Session, rec: RecordingORM) -> RecordingORM:
        db.add(rec)
        db.flush()
        return rec

    def count_sessions_using_schema(self, db: Session, schema_id: str) -> int:
        stmt = select(func.count()).select_from(RecordingSessionORM).where(RecordingSessionORM.schema_id == schema_id)
        return int(db.scalar(stmt) or 0)

    def list_recordings_by_device(self, db: Session, device_id: str) -> List[RecordingORM]:
        stmt = select(RecordingORM).where(RecordingORM.device_id == device_id).order_by(RecordingORM.started_at.desc().nulls_last())
        return list(db.scalars(stmt).all())

    def transition_recording_status(
        self,
        db: Session,
        recording_id: str,
        new_status: str,
        *,
        error_message: Optional[str] = None,
        clear_error: bool = False,
        local_path: Optional[str] = None,
        started_at: Optional[datetime] = None,
        stopped_at: Optional[datetime] = None,
        measurement_count: Optional[int] = None,
    ) -> Optional[RecordingORM]:
        rec = db.get(RecordingORM, recording_id)
        if not rec:
            return None
        if new_status not in ALLOWED_RECORDING_TRANSITIONS.get(rec.status, set()):
            return None
        rec.status = new_status
        if clear_error:
            rec.error_message = None
        elif error_message is not None:
            rec.error_message = error_message
        if local_path is not None:
            rec.local_path = local_path
        if started_at is not None:
            rec.started_at = started_at
        if stopped_at is not None:
            rec.stopped_at = stopped_at
        if measurement_count is not None:
            rec.measurement_count = measurement_count
        db.flush()
        return rec

    def update_recording_progress(
        self,
        db: Session,
        recording_id: str,
        status: Optional[str] = None,
        measurement_count: Optional[int] = None,
        last_rssi_dbm: Optional[float] = None,
        last_reading_at: Optional[datetime] = None,
        error_message: Optional[str] = None,
        local_path: Optional[str] = None,
        started_at: Optional[datetime] = None,
        stopped_at: Optional[datetime] = None,
    ) -> Optional[RecordingORM]:
        rec = db.get(RecordingORM, recording_id)
        if not rec:
            return None
        if rec.status in TERMINAL_RECORDING_STATUSES:
            return None
        if status is not None and status != rec.status:
            if status not in ALLOWED_RECORDING_TRANSITIONS.get(rec.status, set()):
                return None
            rec.status = status
        if measurement_count is not None:
            rec.measurement_count = measurement_count
        if last_rssi_dbm is not None:
            rec.last_rssi_dbm = last_rssi_dbm
        if last_reading_at is not None:
            rec.last_reading_at = last_reading_at
        if error_message is not None:
            rec.error_message = error_message
        if local_path is not None:
            rec.local_path = local_path
        if started_at is not None:
            rec.started_at = started_at
        if stopped_at is not None:
            rec.stopped_at = stopped_at
        db.flush()
        return rec

    def reconcile_session_status(self, db: Session, session_id: str) -> Optional[RecordingSessionORM]:
        sess = db.get(RecordingSessionORM, session_id)
        if not sess:
            return None
        recs = self.list_recordings_for_session(db, session_id)
        if not recs:
            # Never mark an empty session (zero recordings) as Error.
            return sess

        statuses = [r.status for r in recs]
        active = [r for r in recs if r.status in ACTIVE_RECORDING_STATUSES]
        if active:
            if any(r.status == "Recording" for r in active):
                sess.status = "Recording"
                if not sess.started_at:
                    sess.started_at = datetime.now(timezone.utc)
            elif all(r.status == "Stopping" for r in active):
                sess.status = "Stopping"
            elif any(r.status == "Scheduled" for r in active) and not any(
                r.status == "Configuring" for r in active
            ):
                sess.status = "Scheduled"
            else:
                sess.status = "Configuring"
            sess.stopped_at = None
        else:
            if sess.status in ("Configuring", "Scheduled", "Recording", "Stopping", "Error", "Completed"):
                sess.status = "Completed" if any(s == "Stopped" for s in statuses) else "Error"
                if not sess.stopped_at:
                    sess.stopped_at = datetime.now(timezone.utc)
        db.flush()
        return sess

    def touch_session_stopped_if_idle(self, db: Session, session_id: str) -> Optional[RecordingSessionORM]:
        return self.reconcile_session_status(db, session_id)

    def get_stop_intent(self, db: Session, recording_id: str) -> Optional[RecordingStopIntentORM]:
        return db.get(RecordingStopIntentORM, recording_id)

    def list_stop_intents_for_device(self, db: Session, device_id: str) -> List[RecordingStopIntentORM]:
        stmt = select(RecordingStopIntentORM).where(RecordingStopIntentORM.device_id == device_id)
        return list(db.scalars(stmt).all())

    def upsert_stop_intent(
        self,
        db: Session,
        recording_id: str,
        session_id: str,
        device_id: str,
        *,
        reason: Optional[str] = None,
        dispatched_at: Optional[datetime] = None,
    ) -> RecordingStopIntentORM:
        intent = db.get(RecordingStopIntentORM, recording_id)
        if intent is None:
            intent = RecordingStopIntentORM(
                recording_id=recording_id,
                session_id=session_id,
                device_id=device_id,
                reason=reason,
                last_dispatched_at=dispatched_at,
            )
            db.add(intent)
        else:
            if reason is not None:
                intent.reason = reason
            if dispatched_at is not None:
                intent.last_dispatched_at = dispatched_at
        db.flush()
        return intent

    def clear_stop_intent(self, db: Session, recording_id: str) -> bool:
        intent = db.get(RecordingStopIntentORM, recording_id)
        if not intent:
            return False
        db.delete(intent)
        db.flush()
        return True
