"""Dynamic RSSI Data Schema Designer API endpoints."""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from app.api.deps import get_container, get_current_admin
from app.models.data_schema import (
    DataSchemaCreate,
    DataSchemaResponse,
    DataSchemaUpdate,
    SchemaPreviewResponse,
)

router = APIRouter(prefix="/api/schemas", tags=["schemas"])


class DuplicateRequest(BaseModel):
    name: Optional[str] = None


@router.get("", response_model=List[DataSchemaResponse])
def list_schemas(request: Request, _admin: str = Depends(get_current_admin)):
    return get_container(request).schema_manager.list_schemas()


@router.post("/preview", response_model=SchemaPreviewResponse)
def preview_schema(
    payload: DataSchemaCreate,
    request: Request,
    _admin: str = Depends(get_current_admin),
):
    return get_container(request).schema_manager.preview_schema(payload)


@router.post("", response_model=DataSchemaResponse, status_code=status.HTTP_201_CREATED)
def create_schema(
    payload: DataSchemaCreate,
    request: Request,
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    try:
        res = container.schema_manager.create_schema(payload)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    container.audit_service.log(
        actor=admin,
        action="schema_created",
        target_type="schema",
        target_id=res.schema_id,
        details={"name": res.name, "version": res.version},
    )
    return res


@router.get("/{schema_id}", response_model=DataSchemaResponse)
def get_schema(schema_id: str, request: Request, _admin: str = Depends(get_current_admin)):
    schema = get_container(request).schema_manager.get_schema(schema_id)
    if not schema:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schema not found")
    return schema


@router.get("/{schema_id}/versions")
def list_schema_versions(schema_id: str, request: Request, _admin: str = Depends(get_current_admin)):
    return get_container(request).schema_manager.list_schema_versions(schema_id)


@router.put("/{schema_id}", response_model=DataSchemaResponse)
def update_schema(
    schema_id: str,
    payload: DataSchemaUpdate,
    request: Request,
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    try:
        res = container.schema_manager.update_schema(schema_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    container.audit_service.log(
        actor=admin,
        action="schema_updated",
        target_type="schema",
        target_id=schema_id,
        details={"version": res.version},
    )
    return res


@router.post("/{schema_id}/duplicate", response_model=DataSchemaResponse, status_code=status.HTTP_201_CREATED)
def duplicate_schema(
    schema_id: str,
    request: Request,
    payload: DuplicateRequest = DuplicateRequest(),
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    try:
        res = container.schema_manager.duplicate_schema(schema_id, new_name=payload.name)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    container.audit_service.log(
        actor=admin,
        action="schema_duplicated",
        target_type="schema",
        target_id=res.schema_id,
        details={"source_schema_id": schema_id},
    )
    return res


@router.delete("/{schema_id}")
def delete_schema(
    schema_id: str,
    request: Request,
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    try:
        container.schema_manager.delete_schema(schema_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    container.audit_service.log(
        actor=admin,
        action="schema_deleted",
        target_type="schema",
        target_id=schema_id,
    )
    return {"deleted": True, "schema_id": schema_id}
