"""Dashboard summary, real-time activity feed, and security audit log endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from app.api.deps import get_container, get_current_admin

router = APIRouter(prefix="/api", tags=["dashboard"])


@router.get("/dashboard/summary")
def dashboard_summary(request: Request, _admin: str = Depends(get_current_admin)):
    c = get_container(request)
    devices = c.device_manager.list_devices()
    sessions = c.session_manager.list_sessions()
    uploads = c.upload_manager.list_uploads()
    commands = c.comm_manager.list_commands(limit=200)

    total_devices = len(devices)
    online_devices = sum(1 for d in devices if d.online)
    offline_devices = total_devices - online_devices
    recording_devices = sum(
        1 for d in devices if d.online and (d.recording_status == "Recording" or d.status == "Recording")
    )
    total_networks = c.network_manager.count_discovered_networks()
    active_sessions = sum(1 for s in sessions if s.status in ("Recording", "Configuring", "Scheduled"))
    pending_uploads = sum(1 for u in uploads if u.status in ("Pending", "Uploading"))
    completed_uploads = sum(1 for u in uploads if u.status == "Completed")
    failed_operations = (
        sum(1 for u in uploads if u.status == "Failed")
        + sum(1 for cmd in commands if cmd.status in ("failed", "timed_out"))
        + sum(1 for d in devices if d.status == "Error")
    )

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
