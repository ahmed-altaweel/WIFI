"""REST endpoints for reusable Room Profiles (dimensions, TX/RX coordinates, and optional presets)."""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response, status

from app.api.deps import get_container, get_current_admin
from app.models.room_profile import (
    RoomProfileCreate,
    RoomProfileDuplicateRequest,
    RoomProfileResponse,
    RoomProfileUpdate,
)
from app.services.room_profile_manager import RoomProfileConflictError

router = APIRouter(prefix="/api/room-profiles", tags=["room_profiles"])


@router.get("", response_model=List[RoomProfileResponse])
def list_room_profiles(request: Request, _admin: str = Depends(get_current_admin)):
    return get_container(request).room_profile_manager.list_profiles()


@router.get("/{profile_id}", response_model=RoomProfileResponse)
def get_room_profile(profile_id: str, request: Request, _admin: str = Depends(get_current_admin)):
    try:
        return get_container(request).room_profile_manager.get_profile(profile_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("", response_model=RoomProfileResponse, status_code=status.HTTP_201_CREATED)
def create_room_profile(
    payload: RoomProfileCreate,
    request: Request,
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    try:
        res = container.room_profile_manager.create_profile(payload, created_by=admin)
    except RoomProfileConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    container.audit_service.log(
        actor=admin,
        action="room_profile_created",
        target_type="room_profile",
        target_id=res["profile_id"],
        details={"name": res["name"], "room_length": res["room_length"], "room_width": res["room_width"]},
    )
    return res


@router.put("/{profile_id}", response_model=RoomProfileResponse)
def update_room_profile(
    profile_id: str,
    payload: RoomProfileUpdate,
    request: Request,
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    try:
        res = container.room_profile_manager.update_profile(profile_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except RoomProfileConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    container.audit_service.log(
        actor=admin,
        action="room_profile_updated",
        target_type="room_profile",
        target_id=profile_id,
        details={"name": res["name"]},
    )
    return res


@router.post("/{profile_id}/duplicate", response_model=RoomProfileResponse, status_code=status.HTTP_201_CREATED)
def duplicate_room_profile(
    profile_id: str,
    request: Request,
    payload: RoomProfileDuplicateRequest = Body(default_factory=RoomProfileDuplicateRequest),
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    try:
        res = container.room_profile_manager.duplicate_profile(
            profile_id,
            new_name=payload.name,
            created_by=admin,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except RoomProfileConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    container.audit_service.log(
        actor=admin,
        action="room_profile_duplicated",
        target_type="room_profile",
        target_id=res["profile_id"],
        details={"source_profile_id": profile_id, "name": res["name"]},
    )
    return res


@router.delete("/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_room_profile(
    profile_id: str,
    request: Request,
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    try:
        container.room_profile_manager.delete_profile(profile_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    container.audit_service.log(
        actor=admin,
        action="room_profile_deleted",
        target_type="room_profile",
        target_id=profile_id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
