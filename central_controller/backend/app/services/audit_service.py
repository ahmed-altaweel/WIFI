"""Audit logging service for security-sensitive administrative actions."""

from __future__ import annotations

from typing import Any, Dict, Optional

from app.database.connection import DatabaseManager
from app.database.repositories.command_repo import AuditRepository


class AuditService:
    def __init__(self, db_manager: DatabaseManager):
        self.db_manager = db_manager
        self.repo = AuditRepository()

    def log(
        self,
        actor: str,
        action: str,
        target_type: str,
        target_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
        ip_address: Optional[str] = None,
    ) -> None:
        with self.db_manager.session() as db:
            self.repo.add(
                db,
                actor=actor,
                action=action,
                target_type=target_type,
                target_id=target_id,
                details=details,
                ip_address=ip_address,
            )

    def list_recent(self, limit: int = 100):
        with self.db_manager.session() as db:
            rows = self.repo.list_recent(db, limit=limit)
            return [
                {
                    "id": r.id,
                    "actor": r.actor,
                    "action": r.action,
                    "target_type": r.target_type,
                    "target_id": r.target_id,
                    "details_json": r.details_json,
                    "ip_address": r.ip_address,
                    "created_at": r.created_at.isoformat(),
                }
                for r in rows
            ]
