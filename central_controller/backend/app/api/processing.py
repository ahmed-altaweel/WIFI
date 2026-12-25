"""Scientific processing pipelines, experiment grouping, parameter configs, execution, and result endpoints."""

from __future__ import annotations

import asyncio
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from app.api.deps import get_container, get_current_admin
from app.services.signal_preview import get_experiment_signal_preview

router = APIRouter(prefix="/api/processing", tags=["processing"])


class ConfigCreateRequest(BaseModel):
    name: str
    pipeline_id: str
    experiment_id: Optional[str] = None
    description: str = ""
    config: Dict[str, Any] = Field(default_factory=dict)


class ConfigUpdateRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    config: Optional[Dict[str, Any]] = None


class ValidateConfigRequest(BaseModel):
    pipeline_id: str
    experiment_id: Optional[str] = None
    config: Dict[str, Any] = Field(default_factory=dict)


class StartRunRequest(BaseModel):
    experiment_id: str
    pipeline_id: str
    config: Dict[str, Any] = Field(default_factory=dict)
    config_id: Optional[str] = None
    selected_files: Optional[List[str]] = None
    ground_truth_path: Optional[str] = None


@router.get("/experiments")
def list_experiments(
    request: Request,
    tz: str = Query(default="Etc/GMT-3"),
    _admin: str = Depends(get_current_admin),
):
    return get_container(request).processing_manager.list_experiments(tz=tz)


@router.get("/experiments/{experiment_id}/preview")
def preview_experiment(
    experiment_id: str,
    request: Request,
    tz: str = Query(default="Etc/GMT-3"),
    limit: int = Query(default=40, ge=1, le=200),
    _admin: str = Depends(get_current_admin),
):
    try:
        return get_container(request).processing_manager.get_experiment_preview(experiment_id, tz=tz, limit=limit)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/experiments/{experiment_id}/signal-preview")
async def preview_experiment_signal(
    experiment_id: str,
    request: Request,
    tz: str = Query(default="Etc/GMT-3"),
    max_points: int = Query(default=240, ge=20, le=600),
    file_path: Optional[List[str]] = Query(default=None),
    _admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    try:
        return await asyncio.to_thread(
            get_experiment_signal_preview,
            container.db_manager,
            container.settings,
            container.storage_manager,
            experiment_id,
            tz=tz,
            max_points=max_points,
            file_paths=file_path,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/experiments/{experiment_id}/quality-check")
async def check_experiment_quality(
    experiment_id: str,
    request: Request,
    target_pipeline: Optional[str] = Query(default=None),
    tz: str = Query(default="Etc/GMT-3"),
    file_path: Optional[List[str]] = Query(default=None),
    _admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    try:
        return await asyncio.to_thread(
            container.quality_checker.check_experiment_quality,
            experiment_id,
            target_pipeline=target_pipeline,
            tz=tz,
            file_paths=file_path,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/pipelines")
def get_pipelines(request: Request, _admin: str = Depends(get_current_admin)):
    return get_container(request).processing_manager.get_pipelines_catalog()


@router.get("/configs")
def list_configs(
    request: Request,
    pipeline_id: Optional[str] = Query(default=None),
    experiment_id: Optional[str] = Query(default=None),
    _admin: str = Depends(get_current_admin),
):
    return get_container(request).processing_manager.list_configs(pipeline_id=pipeline_id, experiment_id=experiment_id)


@router.post("/configs", status_code=status.HTTP_201_CREATED)
def create_config(
    payload: ConfigCreateRequest,
    request: Request,
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    try:
        res = container.processing_manager.create_config(
            name=payload.name,
            pipeline_id=payload.pipeline_id,
            config=payload.config,
            experiment_id=payload.experiment_id,
            description=payload.description,
            created_by=admin,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    container.audit_service.log(actor=admin, action="processing_config_created", target_type="processing_config", target_id=res["config_id"])
    return res


@router.put("/configs/{config_id}")
def update_config(
    config_id: str,
    payload: ConfigUpdateRequest,
    request: Request,
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    try:
        res = container.processing_manager.update_config(
            config_id, name=payload.name, description=payload.description, config=payload.config
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    container.audit_service.log(actor=admin, action="processing_config_updated", target_type="processing_config", target_id=config_id)
    return res


@router.delete("/configs/{config_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_config(
    config_id: str,
    request: Request,
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    try:
        container.processing_manager.delete_config(config_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    container.audit_service.log(actor=admin, action="processing_config_deleted", target_type="processing_config", target_id=config_id)


@router.post("/configs/validate")
def validate_config(
    payload: ValidateConfigRequest,
    request: Request,
    _admin: str = Depends(get_current_admin),
):
    try:
        return get_container(request).processing_manager.validate_for_experiment(
            payload.pipeline_id, payload.config, experiment_id=payload.experiment_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


_UPLOAD_CHUNK_BYTES = 65536


async def _stream_upload_to_path(
    upload: UploadFile,
    dest_path: Path,
    *,
    max_file_bytes: int,
    cumulative_bytes: int = 0,
    max_total_bytes: Optional[int] = None,
) -> int:
    """Stream an UploadFile to disk in fixed-size chunks, failing immediately with 413 on overflow."""
    written = 0
    with open(dest_path, "wb") as out_fh:
        while True:
            chunk = await upload.read(_UPLOAD_CHUNK_BYTES)
            if not chunk:
                break
            written += len(chunk)
            if written > max_file_bytes:
                raise HTTPException(
                    status_code=413,
                    detail=f"حجم الملف '{upload.filename or dest_path.name}' يتجاوز الحد المسموح به.",
                )
            if max_total_bytes is not None and (cumulative_bytes + written) > max_total_bytes:
                raise HTTPException(
                    status_code=413,
                    detail="الحجم الإجمالي للملفات المرفوعة يتجاوز الحد المسموح به.",
                )
            out_fh.write(chunk)
    return written


@router.post("/truth-upload")
async def upload_ground_truth(
    request: Request,
    experiment_id: str = Query(...),
    file: UploadFile = File(...),
    _admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    staging_root = container.settings.upload_staging_dir
    staging_root.mkdir(parents=True, exist_ok=True)
    temp_dir = Path(tempfile.mkdtemp(prefix="vtw-gt-", dir=staging_root))
    try:
        temp_path = temp_dir / "ground_truth.csv"
        await _stream_upload_to_path(
            file,
            temp_path,
            max_file_bytes=container.settings.max_upload_bytes,
        )
        return container.processing_manager.save_ground_truth_file(
            experiment_id,
            file.filename or "truth.csv",
            temp_path,
        )
    except HTTPException:
        raise
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


@router.get("/truth-files")
def list_ground_truth_files(
    request: Request,
    experiment_id: str = Query(...),
    _admin: str = Depends(get_current_admin),
):
    try:
        return get_container(request).processing_manager.list_ground_truth_files(experiment_id)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/datasets-upload", status_code=status.HTTP_201_CREATED)
async def upload_dataset_files(
    request: Request,
    files: List[UploadFile] = File(...),
    name: Optional[str] = Form(default=None),
    tz: str = Query(default="Etc/GMT-3"),
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    max_files = max(1, int(getattr(container.settings, "max_dataset_files", 32)))
    if len(files) > max_files:
        raise HTTPException(
            status_code=413,
            detail=f"عدد الملفات المرفوعة ({len(files)}) يتجاوز الحد المسموح به ({max_files}).",
        )

    staging_root = container.settings.upload_staging_dir
    staging_root.mkdir(parents=True, exist_ok=True)
    temp_dir = Path(tempfile.mkdtemp(prefix="vtw-ds-", dir=staging_root))
    try:
        staged_files: List[tuple[str, Path]] = []
        cumulative_bytes = 0
        max_bytes = container.settings.max_upload_bytes
        for idx, f in enumerate(files):
            temp_path = temp_dir / f"part_{idx}.csv"
            written = await _stream_upload_to_path(
                f,
                temp_path,
                max_file_bytes=max_bytes,
                cumulative_bytes=cumulative_bytes,
                max_total_bytes=max_bytes,
            )
            cumulative_bytes += written
            staged_files.append((f.filename or "dataset.csv", temp_path))

        exp = container.processing_manager.save_uploaded_dataset_from_paths(staged_files, name=name, tz=tz)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
    container.audit_service.log(
        actor=admin,
        action="dataset_uploaded",
        target_type="dataset",
        target_id=exp["experiment_id"],
        details={"name": exp["name"], "file_count": exp["file_count"], "total_rows": exp["total_rows"]},
    )
    return exp


@router.delete("/datasets/{experiment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_uploaded_dataset(
    experiment_id: str,
    request: Request,
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    try:
        container.processing_manager.delete_uploaded_dataset(experiment_id)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    container.audit_service.log(
        actor=admin,
        action="dataset_deleted",
        target_type="dataset",
        target_id=experiment_id,
    )


@router.get("/runs")
def list_runs(
    request: Request,
    experiment_id: Optional[str] = Query(default=None),
    pipeline_id: Optional[str] = Query(default=None),
    _admin: str = Depends(get_current_admin),
):
    return get_container(request).processing_manager.list_runs(experiment_id=experiment_id, pipeline_id=pipeline_id)


@router.post("/runs", status_code=status.HTTP_201_CREATED)
def start_run(
    payload: StartRunRequest,
    request: Request,
    admin: str = Depends(get_current_admin),
):
    container = get_container(request)
    try:
        res = container.processing_manager.start_run(
            experiment_id=payload.experiment_id,
            pipeline_id=payload.pipeline_id,
            config=payload.config,
            config_id=payload.config_id,
            selected_files=payload.selected_files,
            ground_truth_path=payload.ground_truth_path,
            started_by=admin,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    container.audit_service.log(
        actor=admin,
        action="processing_run_started",
        target_type="processing_run",
        target_id=res["run_id"],
        details={"experiment_id": payload.experiment_id, "pipeline_id": payload.pipeline_id},
    )
    return res


@router.get("/runs/{run_id}")
def get_run(run_id: str, request: Request, _admin: str = Depends(get_current_admin)):
    try:
        return get_container(request).processing_manager.get_run(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: str, request: Request, admin: str = Depends(get_current_admin)):
    container = get_container(request)
    try:
        res = container.processing_manager.cancel_run(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    container.audit_service.log(actor=admin, action="processing_run_cancelled", target_type="processing_run", target_id=run_id)
    return res


@router.post("/runs/{run_id}/retry")
def retry_run(run_id: str, request: Request, admin: str = Depends(get_current_admin)):
    container = get_container(request)
    try:
        res = container.processing_manager.retry_run(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    container.audit_service.log(actor=admin, action="processing_run_retried", target_type="processing_run", target_id=run_id)
    return res


@router.get("/runs/{run_id}/stages/{stage_id}")
def get_stage_result(run_id: str, stage_id: str, request: Request, _admin: str = Depends(get_current_admin)):
    try:
        return get_container(request).processing_manager.get_stage_result(run_id, stage_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/runs/{run_id}/heatmap")
def get_heatmap_frame(
    run_id: str,
    request: Request,
    method: str = Query(default="Original"),
    frame_index: int = Query(default=0, ge=0),
    _admin: str = Depends(get_current_admin),
):
    try:
        return get_container(request).processing_manager.get_heatmap_frame(run_id, method=method, frame_index=frame_index)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (FileNotFoundError, IndexError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/runs/{run_id}/media/{rel_path:path}")
def get_run_media(
    run_id: str,
    rel_path: str,
    request: Request,
    _admin: str = Depends(get_current_admin),
):
    try:
        path = get_container(request).processing_manager.resolve_media_path(run_id, rel_path)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except (FileNotFoundError, KeyError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return FileResponse(path=str(path), filename=path.name)


@router.get("/runs/{run_id}/export/{fmt}")
def export_run(
    run_id: str,
    fmt: str,
    request: Request,
    _admin: str = Depends(get_current_admin),
):
    try:
        content, filename, media_type = get_container(request).processing_manager.build_export_bundle(run_id, fmt=fmt)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
