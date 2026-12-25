"""Recording session management and remote recording control API endpoints."""

from __future__ import annotations

import asyncio
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from app.api.deps import get_container, get_current_admin
from app.models.recording import RecordingResponse
from app.models.session import (
    SessionCreate,
    SessionResponse,
    SessionStartRequest,
    SessionStopRequest,
    SessionUpdate,
    SessionValidationResult,
)
from app.services.ground_truth_service import build_ground_truth_csv

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


class GroundTruthMarkerInput(BaseModel):
    timestamp_utc: str
    person: str
    x: float
    y: float


class SessionGroundTruthExportRequest(BaseModel):
    markers: List[GroundTruthMarkerInput]
    room_length: float
    room_width: float
    format: Literal["both", "pipeline_a", "pipeline_b"] = "both"
    align_step_seconds: Optional[int] = Field(default=None, ge=1, le=60)
    align_offset_seconds: Optional[int] = Field(default=None, ge=0, le=59)
    align_reference_utc: Optional[str] = None
    filename: Optional[str] = None
    save_to_server: bool = True


@router.get("", response_model=List[SessionResponse])
def list_sessions(request: Request, _admin: str = Depends(get_current_admin)):
    return get_container(request).session_manager.list_sessions()


@router.post("", response_model=SessionResponse, status_code=status.HTTP_201_CREATED)
def create_session(
    payload: SessionCreate,
    request: Request,
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    try:
        res = container.session_manager.create_session(payload)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    container.audit_service.log(
        actor=admin,
        action="session_created",
        target_type="session",
        target_id=res.session_id,
        details={"name": res.name, "receivers": res.selected_receivers},
    )
    return res


@router.get("/{session_id}", response_model=SessionResponse)
def get_session(session_id: str, request: Request, _admin: str = Depends(get_current_admin)):
    sess = get_container(request).session_manager.get_session(session_id)
    if not sess:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    return sess


@router.put("/{session_id}", response_model=SessionResponse)
def update_session(
    session_id: str,
    payload: SessionUpdate,
    request: Request,
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    try:
        res = container.session_manager.update_session(session_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    container.audit_service.log(actor=admin, action="session_updated", target_type="session", target_id=session_id)
    return res


@router.get("/{session_id}/recordings", response_model=List[RecordingResponse])
def list_session_recordings(session_id: str, request: Request, _admin: str = Depends(get_current_admin)):
    return get_container(request).session_manager.list_recordings(session_id)


@router.post("/{session_id}/validate", response_model=SessionValidationResult)
def validate_session(session_id: str, request: Request, _admin: str = Depends(get_current_admin)):
    return get_container(request).session_manager.validate_session(session_id)


@router.post("/{session_id}/start")
async def start_session(
    session_id: str,
    payload: SessionStartRequest,
    request: Request,
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    try:
        res = await container.session_manager.start_session(session_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    container.audit_service.log(
        actor=admin,
        action="session_started",
        target_type="session",
        target_id=session_id,
        details={"device_ids": payload.device_ids, "exclude_offline": payload.exclude_offline},
    )
    return res


@router.post("/{session_id}/stop")
async def stop_session(
    session_id: str,
    payload: SessionStopRequest,
    request: Request,
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    try:
        res = await container.session_manager.stop_session(session_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    container.audit_service.log(
        actor=admin,
        action="session_stopped",
        target_type="session",
        target_id=session_id,
        details={"device_ids": payload.device_ids},
    )
    return res


@router.get("/{session_id}/quality-check")
async def check_session_quality(
    session_id: str,
    request: Request,
    target_pipeline: Optional[str] = Query(default=None),
    tz: str = Query(default="Etc/GMT-3"),
    _admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    try:
        return await asyncio.to_thread(
            container.quality_checker.check_session_quality,
            session_id,
            target_pipeline=target_pipeline,
            tz=tz,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/{session_id}/ground-truth")
def export_session_ground_truth(
    session_id: str,
    payload: SessionGroundTruthExportRequest,
    request: Request,
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    sess = container.session_manager.get_session(session_id)
    if not sess:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    try:
        csv_bytes, meta = build_ground_truth_csv(
            [m.model_dump() for m in payload.markers],
            room_length=payload.room_length,
            room_width=payload.room_width,
            export_format=payload.format,
            align_step_seconds=payload.align_step_seconds,
            align_offset_seconds=payload.align_offset_seconds,
            align_reference_utc=payload.align_reference_utc,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    fname = (payload.filename or f"gt_{session_id}.csv").strip()
    if not fname.lower().endswith(".csv"):
        fname = f"{fname}.csv"

    result = {
        "filename": fname,
        "rows": meta["rows"],
        "columns": meta["columns"],
        "compatible_pipelines": meta["compatible_pipelines"],
        "csv_content": meta["csv_content"],
        "ground_truth_path": None,
    }
    if payload.save_to_server:
        try:
            saved = container.processing_manager.save_ground_truth(session_id, fname, csv_bytes)
        except PermissionError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        result.update(saved)
        container.audit_service.log(
            actor=admin,
            action="ground_truth_saved",
            target_type="session",
            target_id=session_id,
            details={"filename": saved["filename"], "rows": saved["rows"], "format": payload.format},
        )
    return result
