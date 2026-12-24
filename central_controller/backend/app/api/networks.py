"""Per-receiver Wi-Fi network discovery and transmitter mapping endpoints."""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.api.deps import get_container, get_current_admin
from app.models.network import (
    DiscoveredNetworkResponse,
    NetworkSelectionUpdate,
    TransmitterMappingResponse,
    TransmitterMappingUpdate,
)

router = APIRouter(prefix="/api/devices/{device_id}/networks", tags=["networks"])


@router.get("", response_model=List[DiscoveredNetworkResponse])
def get_device_networks(device_id: str, request: Request, _admin: str = Depends(get_current_admin)):
    container = get_container(request)
    if not container.device_manager.get_device(device_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
    return container.network_manager.get_networks_for_device(device_id)


@router.get("/mappings", response_model=List[TransmitterMappingResponse])
def get_device_mappings(device_id: str, request: Request, _admin: str = Depends(get_current_admin)):
    container = get_container(request)
    if not container.device_manager.get_device(device_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
    return container.network_manager.get_mappings_for_device(device_id)


@router.put("/selections", response_model=List[TransmitterMappingResponse])
def update_device_selections(
    device_id: str,
    payload: NetworkSelectionUpdate,
    request: Request,
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    try:
        res = container.network_manager.update_network_selections(device_id, payload.selections)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    container.audit_service.log(
        actor=admin,
        action="networks_selected",
        target_type="device",
        target_id=device_id,
        details={"count": len(payload.selections)},
    )
    return res


@router.put("/mapping", response_model=TransmitterMappingResponse)
def update_transmitter_mapping(
    device_id: str,
    payload: TransmitterMappingUpdate,
    request: Request,
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    try:
        res = container.network_manager.upsert_transmitter_mapping(device_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    container.audit_service.log(
        actor=admin,
        action="transmitter_mapped",
        target_type="device",
        target_id=device_id,
        details={"bssid": payload.bssid, "transmitter_id": payload.transmitter_id},
    )
    return res
