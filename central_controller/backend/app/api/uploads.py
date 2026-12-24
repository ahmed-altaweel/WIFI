"""Authenticated file upload endpoints (device-authenticated) and upload status listing (admin)."""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, status

from app.api.deps import get_authenticated_device, get_container, get_current_admin
from app.models.upload import UploadInitRequest, UploadInitResponse, UploadResponse

router = APIRouter(prefix="/api/uploads", tags=["uploads"])


@router.get("", response_model=List[UploadResponse])
def list_uploads(
    request: Request,
    session_id: Optional[str] = Query(default=None),
    _admin: str = Depends(get_current_admin),
):
    return get_container(request).upload_manager.list_uploads(session_id=session_id)


@router.post("/init", response_model=UploadInitResponse)
async def init_upload(
    payload: UploadInitRequest,
    request: Request,
    device_id: str = Depends(get_authenticated_device),
):
    container = get_container(request)
    try:
        return await container.upload_manager.init_upload(device_id, payload)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.put("/{upload_id}/chunk", response_model=UploadResponse)
async def upload_chunk(
    upload_id: str,
    request: Request,
    offset: int = Query(..., ge=0),
    device_id: str = Depends(get_authenticated_device),
):
    container = get_container(request)
    data = await request.body()
    try:
        return await container.upload_manager.write_chunk(device_id, upload_id, offset, data)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/{upload_id}/complete", response_model=UploadResponse)
async def complete_upload(
    upload_id: str,
    request: Request,
    device_id: str = Depends(get_authenticated_device),
):
    container = get_container(request)
    try:
        return await container.upload_manager.complete_upload(device_id, upload_id)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
