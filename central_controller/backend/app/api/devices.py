"""Device management, provisioning, and remote control endpoints."""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.api.deps import get_container, get_current_admin
from app.models.device import (
    DeviceEnableUpdate,
    DeviceProvisionRequest,
    DeviceProvisionResponse,
    DeviceResponse,
)
from app.models.recording import CommandStatusResponse

router = APIRouter(prefix="/api/devices", tags=["devices"])


@router.get("", response_model=List[DeviceResponse])
def list_devices(request: Request, _admin: str = Depends(get_current_admin)):
    return get_container(request).device_manager.list_devices()


@router.post("/provision", response_model=DeviceProvisionResponse)
def provision_device(
    payload: DeviceProvisionRequest,
    request: Request,
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    fwd_host = (request.headers.get("x-forwarded-host") or "").split(",")[0].strip()
    fwd_proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip()
    if fwd_host:
        scheme = fwd_proto if fwd_proto in ("http", "https") else request.url.scheme
        base_url = f"{scheme}://{fwd_host}".rstrip("/")
    else:
        base_url = str(request.base_url).rstrip("/")
    res = container.device_manager.provision_device(payload.device_id, controller_url=base_url)
    container.audit_service.log(
        actor=admin,
        action="device_provisioned",
        target_type="device",
        target_id=payload.device_id,
        ip_address=request.client.host if request.client else None,
    )
    return res


@router.get("/commands/recent", response_model=List[CommandStatusResponse])
def list_recent_commands(request: Request, _admin: str = Depends(get_current_admin)):
    return get_container(request).comm_manager.list_commands(limit=100)


@router.get("/{device_id}", response_model=DeviceResponse)
def get_device(device_id: str, request: Request, _admin: str = Depends(get_current_admin)):
    dev = get_container(request).device_manager.get_device(device_id)
    if not dev:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
    return dev


@router.patch("/{device_id}/enable", response_model=DeviceResponse)
async def toggle_device_enabled(
    device_id: str,
    payload: DeviceEnableUpdate,
    request: Request,
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    dev = await container.device_manager.set_enabled(device_id, payload.enabled)
    if not dev:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
    container.audit_service.log(
        actor=admin,
        action="device_enabled_changed",
        target_type="device",
        target_id=device_id,
        details={"enabled": payload.enabled},
        ip_address=request.client.host if request.client else None,
    )
    return dev


@router.post("/{device_id}/refresh", response_model=CommandStatusResponse)
def refresh_device_info(
    device_id: str,
    request: Request,
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    dev = container.device_manager.get_device(device_id)
    if not dev:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
    cmd = container.comm_manager.send_command(device_id, "refresh_info", {})
    container.audit_service.log(actor=admin, action="device_refresh", target_type="device", target_id=device_id)
    return cmd


@router.post("/{device_id}/scan", response_model=CommandStatusResponse)
def request_network_scan(
    device_id: str,
    request: Request,
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    dev = container.device_manager.get_device(device_id)
    if not dev:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
    if not dev.online:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Device is offline")
    cmd = container.comm_manager.send_command(device_id, "scan_networks", {})
    container.audit_service.log(actor=admin, action="network_scan_requested", target_type="device", target_id=device_id)
    return cmd


@router.delete("/{device_id}")
async def unregister_device(
    device_id: str,
    request: Request,
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    dev = container.device_manager.get_device(device_id)
    if not dev:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
    if dev.online:
        container.comm_manager.send_command(device_id, "disconnect", {"reason": "Unregistered by admin"})
    removed = await container.device_manager.unregister_device(device_id)
    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
    container.audit_service.log(
        actor=admin,
        action="device_unregistered",
        target_type="device",
        target_id=device_id,
        ip_address=request.client.host if request.client else None,
    )
    return {"deleted": True, "device_id": device_id}
