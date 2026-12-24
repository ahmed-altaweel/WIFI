"""Upload metadata and storage browsing models."""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class UploadInitRequest(BaseModel):
    recording_id: str
    session_id: str
    filename: str
    format: str = "CSV"
    expected_checksum: str = Field(..., min_length=64, max_length=64)
    total_bytes: int = Field(..., ge=0)
    chunk_size: int = Field(default=1024 * 1024, ge=1024)


class UploadInitResponse(BaseModel):
    upload_id: str
    already_completed: bool = False
    uploaded_bytes: int = 0
    destination_path: Optional[str] = None


class UploadResponse(BaseModel):
    upload_id: str
    recording_id: str
    session_id: str
    device_id: str
    filename: str
    format: str
    expected_checksum: str
    actual_checksum: Optional[str] = None
    total_bytes: int
    uploaded_bytes: int
    status: str
    destination_path: Optional[str] = None
    error_message: Optional[str] = None
    attempts: int
    created_at: datetime
    completed_at: Optional[datetime] = None


class StorageDirectoryConfig(BaseModel):
    default_root: str
    allowed_roots: List[str]
    available_templates: List[dict]
