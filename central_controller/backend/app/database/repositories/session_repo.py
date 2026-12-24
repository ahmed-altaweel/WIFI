"""Recording sessions and per-receiver recording instances repository."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.models_orm import RecordingORM, RecordingSessionORM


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
            RecordingORM.status.in_(["Configuring", "Scheduled", "Recording", "Stopping"]),
        )
        return db.scalar(stmt)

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
        if status is not None:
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

    def touch_session_stopped_if_idle(self, db: Session, session_id: str) -> Optional[RecordingSessionORM]:
        sess = db.get(RecordingSessionORM, session_id)
        if not sess:
            return None
        recs = self.list_recordings_for_session(db, session_id)
        active = [r for r in recs if r.status in ("Configuring", "Scheduled", "Recording", "Stopping")]
        if not active and sess.status in ("Recording", "Stopping", "Configuring", "Scheduled"):
            sess.status = "Completed"
            sess.stopped_at = datetime.now(timezone.utc)
            db.flush()
        return sess
