"""Dashboard summary, real-time activity feed, and security audit log endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import and_, func, or_, select

from app.api.deps import get_container, get_current_admin
from app.database.models_orm import CommandORM, DeviceORM, RecordingSessionORM, UploadORM

router = APIRouter(prefix="/api", tags=["dashboard"])


@router.get("/dashboard/summary")
def dashboard_summary(request: Request, _admin: str = Depends(get_current_admin)):
    c = get_container(request)
    with c.db_manager.session() as db:
        total_devices = int(db.scalar(select(func.count(DeviceORM.device_id))) or 0)
        online_devices = int(
            db.scalar(select(func.count(DeviceORM.device_id)).where(DeviceORM.online.is_(True))) or 0
        )
        recording_devices = int(
            db.scalar(
                select(func.count(DeviceORM.device_id)).where(
                    and_(
                        DeviceORM.online.is_(True),
                        or_(DeviceORM.recording_status == "Recording", DeviceORM.status == "Recording"),
                    )
                )
            )
            or 0
        )
        error_devices = int(
            db.scalar(select(func.count(DeviceORM.device_id)).where(DeviceORM.status == "Error")) or 0
        )

        active_sessions = int(
            db.scalar(
                select(func.count(RecordingSessionORM.session_id)).where(
                    RecordingSessionORM.status.in_(("Recording", "Configuring", "Scheduled"))
                )
            )
            or 0
        )
        pending_uploads = int(
            db.scalar(
                select(func.count(UploadORM.upload_id)).where(UploadORM.status.in_(("Pending", "Uploading")))
            )
            or 0
        )
        completed_uploads = int(
            db.scalar(select(func.count(UploadORM.upload_id)).where(UploadORM.status == "Completed")) or 0
        )
        failed_uploads = int(
            db.scalar(select(func.count(UploadORM.upload_id)).where(UploadORM.status == "Failed")) or 0
        )
        failed_commands = int(
            db.scalar(
                select(func.count(CommandORM.command_id)).where(CommandORM.status.in_(("failed", "timed_out")))
            )
            or 0
        )

    offline_devices = total_devices - online_devices
    total_networks = c.network_manager.count_discovered_networks()
    failed_operations = failed_uploads + failed_commands + error_devices

    return {
        "total_devices": total_devices,
        "online_devices": online_devices,
        "offline_devices": offline_devices,
        "recording_devices": recording_devices,
        "total_discovered_networks": total_networks,
        "active_sessions": active_sessions,
        "pending_uploads": pending_uploads,
        "completed_uploads": completed_uploads,
        "failed_operations": failed_operations,
        "mqtt_connected": c.mqtt_client.is_connected,
        "activity_log": c.ws_manager.get_recent_activity(limit=50),
    }


@router.get("/activity")
def get_activity_log(
    request: Request,
    limit: int = Query(default=100, ge=1, le=200),
    _admin: str = Depends(get_current_admin),
):
    return get_container(request).ws_manager.get_recent_activity(limit=limit)


@router.get("/audit")
def get_audit_logs(
    request: Request,
    limit: int = Query(default=100, ge=1, le=500),
    _admin: str = Depends(get_current_admin),
):
    return get_container(request).audit_service.list_recent(limit=limit)
