"""Device repository."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models_orm import DeviceORM


class DeviceRepository:
    def list_all(self, db: Session) -> List[DeviceORM]:
        return list(db.scalars(select(DeviceORM).order_by(DeviceORM.device_id)).all())

    def get(self, db: Session, device_id: str) -> Optional[DeviceORM]:
        return db.get(DeviceORM, device_id)

    def create(
        self,
        db: Session,
        device_id: str,
        token_hash: str,
        mqtt_username: str,
    ) -> DeviceORM:
        dev = DeviceORM(
            device_id=device_id,
            token_hash=token_hash,
            mqtt_username=mqtt_username,
            enabled=True,
            online=False,
            status="Disconnected",
            recording_status="Idle",
        )
        db.add(dev)
        db.flush()
        return dev

    def upsert_registration(
        self,
        db: Session,
        device_id: str,
        hostname: Optional[str],
        ip_address: Optional[str],
        os_info: Optional[str],
        adapter_info: Optional[str],
        mac_address: Optional[str],
        agent_version: Optional[str],
    ) -> Optional[DeviceORM]:
        dev = db.get(DeviceORM, device_id)
        if not dev:
            return None
        now = datetime.now(timezone.utc)
        dev.hostname = hostname
        dev.ip_address = ip_address
        dev.os_info = os_info
        dev.adapter_info = adapter_info
        dev.mac_address = mac_address
        dev.agent_version = agent_version
        dev.online = True
        if dev.status in ("Disconnected", "Error"):
            dev.status = "Connected"
        if dev.recording_status not in ("Configuring", "Scheduled", "Recording", "Stopping"):
            dev.recording_status = "Idle"
        dev.last_error = None
        dev.last_heartbeat = now
        dev.updated_at = now
        db.flush()
        return dev

    def update_heartbeat(
        self,
        db: Session,
        device_id: str,
        status: str,
        recording_status: str,
        metrics: Dict[str, Any],
        last_error: Optional[str] = None,
    ) -> Optional[DeviceORM]:
        dev = db.get(DeviceORM, device_id)
        if not dev:
            return None
        now = datetime.now(timezone.utc)
        was_disconnected = not dev.online or dev.status == "Disconnected"
        dev.online = True
        dev.status = status
        dev.recording_status = recording_status
        dev.metrics_json = json.dumps(metrics)
        if last_error is not None:
            dev.last_error = last_error
        elif was_disconnected and status != "Error":
            dev.last_error = None
        dev.last_heartbeat = now
        dev.updated_at = now
        db.flush()
        return dev

    def mark_offline(self, db: Session, device_id: str, reason: Optional[str] = None) -> Optional[DeviceORM]:
        dev = db.get(DeviceORM, device_id)
        if not dev:
            return None
        dev.online = False
        dev.status = "Disconnected"
        if dev.recording_status in ("Configuring", "Scheduled", "Recording", "Stopping"):
            dev.recording_status = "Idle"
        if reason:
            dev.last_error = reason
        dev.updated_at = datetime.now(timezone.utc)
        db.flush()
        return dev

    def set_enabled(self, db: Session, device_id: str, enabled: bool) -> Optional[DeviceORM]:
        dev = db.get(DeviceORM, device_id)
        if not dev:
            return None
        dev.enabled = enabled
        dev.updated_at = datetime.now(timezone.utc)
        db.flush()
        return dev

    def update_last_scan(self, db: Session, device_id: str, scan_time: datetime) -> None:
        dev = db.get(DeviceORM, device_id)
        if dev:
            dev.last_scan_at = scan_time
            dev.updated_at = datetime.now(timezone.utc)
            db.flush()

    def delete(self, db: Session, device_id: str) -> bool:
        dev = db.get(DeviceORM, device_id)
        if not dev:
            return False
        db.delete(dev)
        db.flush()
        return True
