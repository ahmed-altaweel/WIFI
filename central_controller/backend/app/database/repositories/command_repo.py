"""Command tracking, audit log, and user repositories."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.models_orm import AppSettingORM, AuditLogORM, CommandORM, UserORM

TERMINAL_COMMAND_STATUSES = ("executed", "failed", "timed_out")
ALLOWED_COMMAND_TRANSITIONS = {
    "pending": {"delivered", "acknowledged", "executed", "failed", "timed_out"},
    "delivered": {"acknowledged", "executed", "failed", "timed_out"},
    "acknowledged": {"executed", "failed", "timed_out"},
    "executed": set(),
    "failed": set(),
    "timed_out": set(),
}


class CommandRepository:
    def create(
        self,
        db: Session,
        command_id: str,
        device_id: str,
        action: str,
        payload: Dict[str, Any],
        timeout_at: Optional[datetime],
        session_id: Optional[str] = None,
        status: str = "pending",
    ) -> CommandORM:
        cmd = CommandORM(
            command_id=command_id,
            device_id=device_id,
            session_id=session_id,
            action=action,
            payload_json=json.dumps(payload),
            status=status,
            timeout_at=timeout_at,
        )
        db.add(cmd)
        db.flush()
        return cmd

    def get(self, db: Session, command_id: str) -> Optional[CommandORM]:
        return db.get(CommandORM, command_id)

    def update_status(
        self,
        db: Session,
        command_id: str,
        status: str,
        error_message: Optional[str] = None,
    ) -> Optional[CommandORM]:
        cmd = db.get(CommandORM, command_id)
        if not cmd:
            return None
        if status not in ALLOWED_COMMAND_TRANSITIONS.get(cmd.status, set()):
            return None
        cmd.status = status
        if error_message is not None:
            cmd.error_message = error_message
        if status in ("acknowledged", "executed", "failed"):
            cmd.acked_at = datetime.now(timezone.utc)
        db.flush()
        return cmd

    def list_pending_expired(self, db: Session, now: datetime) -> List[CommandORM]:
        stmt = select(CommandORM).where(
            CommandORM.status.in_(["pending", "delivered", "acknowledged"]),
            CommandORM.timeout_at.is_not(None),
            CommandORM.timeout_at < now,
        )
        return list(db.scalars(stmt).all())

    def list_recent(self, db: Session, limit: int = 100) -> List[CommandORM]:
        stmt = select(CommandORM).order_by(CommandORM.sent_at.desc()).limit(limit)
        return list(db.scalars(stmt).all())

    def has_active_stop_command(self, db: Session, device_id: str, recording_id: str, now: datetime) -> bool:
        stmt = (
            select(CommandORM)
            .where(
                CommandORM.device_id == device_id,
                CommandORM.action == "stop_recording",
                CommandORM.status.in_(["pending", "delivered", "acknowledged"]),
            )
            .order_by(CommandORM.sent_at.desc())
            .limit(20)
        )
        for cmd in db.scalars(stmt).all():
            if cmd.timeout_at is not None:
                t_at = cmd.timeout_at if cmd.timeout_at.tzinfo else cmd.timeout_at.replace(tzinfo=timezone.utc)
                if t_at < now:
                    continue
            try:
                p = json.loads(cmd.payload_json or "{}")
            except Exception:
                p = {}
            if p.get("recording_id") == recording_id:
                return True
        return False


class AuditRepository:
    def add(
        self,
        db: Session,
        actor: str,
        action: str,
        target_type: str,
        target_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
        ip_address: Optional[str] = None,
    ) -> AuditLogORM:
        entry = AuditLogORM(
            actor=actor,
            action=action,
            target_type=target_type,
            target_id=target_id,
            details_json=json.dumps(details or {}),
            ip_address=ip_address,
        )
        db.add(entry)
        db.flush()
        return entry

    def list_recent(self, db: Session, limit: int = 100) -> List[AuditLogORM]:
        stmt = select(AuditLogORM).order_by(AuditLogORM.created_at.desc()).limit(limit)
        return list(db.scalars(stmt).all())


class UserRepository:
    def count(self, db: Session) -> int:
        return int(db.scalar(select(func.count()).select_from(UserORM)) or 0)

    def get_by_username(self, db: Session, username: str) -> Optional[UserORM]:
        return db.scalar(select(UserORM).where(UserORM.username == username))

    def create(self, db: Session, username: str, password_hash: str, role: str = "admin") -> UserORM:
        user = UserORM(username=username, password_hash=password_hash, role=role, is_active=True)
        db.add(user)
        db.flush()
        return user


class SettingsRepository:
    def get(self, db: Session, key: str, default: Optional[str] = None) -> Optional[str]:
        row = db.get(AppSettingORM, key)
        return row.value if row else default

    def set(self, db: Session, key: str, value: str) -> None:
        row = db.get(AppSettingORM, key)
        if row:
            row.value = value
        else:
            db.add(AppSettingORM(key=key, value=value))
        db.flush()
