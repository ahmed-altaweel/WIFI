"""File upload tracking repository."""

from __future__ import annotations

from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models_orm import UploadORM


class UploadRepository:
    def list_all(self, db: Session, session_id: Optional[str] = None) -> List[UploadORM]:
        stmt = select(UploadORM).order_by(UploadORM.created_at.desc())
        if session_id:
            stmt = stmt.where(UploadORM.session_id == session_id)
        return list(db.scalars(stmt).all())

    def get(self, db: Session, upload_id: str) -> Optional[UploadORM]:
        return db.get(UploadORM, upload_id)

    def find_completed(
        self, db: Session, recording_id: str, filename: str, expected_checksum: str
    ) -> Optional[UploadORM]:
        stmt = select(UploadORM).where(
            UploadORM.recording_id == recording_id,
            UploadORM.filename == filename,
            UploadORM.expected_checksum == expected_checksum,
            UploadORM.status == "Completed",
        )
        return db.scalar(stmt)

    def find_by_key(self, db: Session, recording_id: str, filename: str) -> Optional[UploadORM]:
        stmt = select(UploadORM).where(
            UploadORM.recording_id == recording_id,
            UploadORM.filename == filename,
        ).order_by(UploadORM.created_at.desc())
        return db.scalar(stmt)

    def create(self, db: Session, obj: UploadORM) -> UploadORM:
        db.add(obj)
        db.flush()
        return obj
