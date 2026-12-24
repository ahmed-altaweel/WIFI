"""Recording instance and command tracking models."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel


class RecordingResponse(BaseModel):
    recording_id: str
    session_id: str
    device_id: str
    status: str
    command_id: Optional[str] = None
    schema_version: int
    measurement_count: int = 0
    last_rssi_dbm: Optional[float] = None
    last_reading_at: Optional[datetime] = None
    error_message: Optional[str] = None
    local_path: Optional[str] = None
    started_at: Optional[datetime] = None
    stopped_at: Optional[datetime] = None


class CommandStatusResponse(BaseModel):
    command_id: str
    device_id: str
    session_id: Optional[str] = None
    action: str
    status: str
    error_message: Optional[str] = None
    sent_at: datetime
    acked_at: Optional[datetime] = None
    timeout_at: Optional[datetime] = None
