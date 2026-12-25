"""Central storage configuration, directory browsing, and dataset download endpoints."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.api.deps import get_container, get_current_admin
from app.models.upload import StorageDirectoryConfig

router = APIRouter(prefix="/api/storage", tags=["storage"])


class UpdateStorageRootRequest(BaseModel):
    destination_root: str


@router.get("/config", response_model=StorageDirectoryConfig)
def get_storage_config(request: Request, _admin: str = Depends(get_current_admin)):
    sm = get_container(request).storage_manager
    return StorageDirectoryConfig(
        default_root=str(sm.get_default_root()),
        allowed_roots=[str(r) for r in sm.settings.allowed_storage_roots],
        available_templates=sm.list_templates(),
    )


@router.put("/config", response_model=StorageDirectoryConfig)
def update_storage_config(
    payload: UpdateStorageRootRequest,
    request: Request,
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    try:
        new_root = container.storage_manager.set_default_root(payload.destination_root)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    container.audit_service.log(
        actor=admin,
        action="storage_root_updated",
        target_type="storage",
        target_id=str(new_root),
    )
    return StorageDirectoryConfig(
        default_root=str(new_root),
        allowed_roots=[str(r) for r in container.storage_manager.settings.allowed_storage_roots],
        available_templates=container.storage_manager.list_templates(),
    )


@router.get("/browse")
def browse_storage(
    request: Request,
    subdir: Optional[str] = Query(default=None),
    _admin: str = Depends(get_current_admin),
):
    sm = get_container(request).storage_manager
    try:
        return {"root": str(sm.get_default_root()), "subdir": subdir or "", "entries": sm.browse_files(subdir)}
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@router.get("/download/{upload_id}")
def download_uploaded_file(
    upload_id: str,
    request: Request,
    _admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    upload = container.upload_manager.get_upload(upload_id)
    if not upload or not upload.destination_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Uploaded file record not found")
    try:
        file_path = container.storage_manager.resolve_download_path(upload.destination_path)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return FileResponse(path=str(file_path), filename=file_path.name, media_type="application/octet-stream")


@router.get("/download-path")
def download_by_relative_path(
    request: Request,
    path: str = Query(...),
    _admin: str = Depends(get_current_admin),
):
    sm = get_container(request).storage_manager
    root = sm.get_default_root().resolve()
    raw_rel = (path or "").strip()
    if not raw_rel or "\x00" in raw_rel or Path(raw_rel).is_absolute():
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid relative storage path")
    resolved_target = (root / raw_rel).resolve()
    if resolved_target == root or not resolved_target.is_relative_to(root):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Requested path escapes storage root")
    try:
        candidate = sm.resolve_download_path(str(resolved_target))
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return FileResponse(path=str(candidate), filename=candidate.name, media_type="application/octet-stream")
