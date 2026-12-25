"""Repository for reusable Room Profiles persistence."""

from __future__ import annotations

from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models_orm import RoomProfileORM


class RoomProfileRepository:
    def list_all(self, db: Session) -> List[RoomProfileORM]:
        stmt = select(RoomProfileORM).order_by(RoomProfileORM.updated_at.desc(), RoomProfileORM.name.asc())
        return list(db.scalars(stmt).all())

    def get(self, db: Session, profile_id: str) -> Optional[RoomProfileORM]:
        return db.get(RoomProfileORM, profile_id)

    def get_by_name(self, db: Session, name: str) -> Optional[RoomProfileORM]:
        stmt = select(RoomProfileORM).where(RoomProfileORM.name == name)
        return db.scalar(stmt)

    def create(self, db: Session, obj: RoomProfileORM) -> RoomProfileORM:
        db.add(obj)
        db.flush()
        return obj

    def delete(self, db: Session, obj: RoomProfileORM) -> None:
        db.delete(obj)
        db.flush()
