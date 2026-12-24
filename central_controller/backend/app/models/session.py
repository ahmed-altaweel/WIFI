"""Recording session, storage configuration, and recording status models."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.models.data_schema import OutputFormat


class DirectoryTemplate(str, Enum):
    TEMPLATE_A = "template_a"  # Session_ID/RX1/
    TEMPLATE_B = "template_b"  # Session_ID/Receiver_ID/Recording_ID/RSSI.csv
    TEMPLATE_C = "template_c"  # Session_ID/Receiver_ID/Date/RSSI.csv


class StorageConfig(BaseModel):
    destination_root: Optional[str] = None
    directory_template: DirectoryTemplate = DirectoryTemplate.TEMPLATE_B
    session_folder_name: Optional[str] = Field(default=None, max_length=120)
    filename_pattern: str = Field(default="RSSI_{receiver_id}_{recording_id}", max_length=120)


class RecordingConfig(BaseModel):
    scan_interval_seconds: float = Field(default=0.5, ge=0.1, le=300.0)
    scan_wait_seconds: float = Field(default=0.5, ge=0.1, le=30.0)
    duration_seconds: Optional[int] = Field(default=None, ge=1, le=86400 * 7)
    auto_stop: bool = True
    record_missing_networks: bool = True
    scheduled_start_at: Optional[datetime] = None


class ReceiverNetworkTarget(BaseModel):
    bssid: str
    ssid: str = ""
    transmitter_id: Optional[str] = None


class SessionCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    description: str = ""
    selected_receivers: List[str] = Field(..., min_length=1)
    network_selections: Dict[str, List[ReceiverNetworkTarget]] = Field(default_factory=dict)
    schema_id: str
    output_formats: List[OutputFormat] = Field(default_factory=lambda: [OutputFormat.CSV])
    recording_config: RecordingConfig = Field(default_factory=RecordingConfig)
    storage_config: StorageConfig = Field(default_factory=StorageConfig)


class SessionUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    description: Optional[str] = None
    selected_receivers: Optional[List[str]] = None
    network_selections: Optional[Dict[str, List[ReceiverNetworkTarget]]] = None
    schema_id: Optional[str] = None
    output_formats: Optional[List[OutputFormat]] = None
    recording_config: Optional[RecordingConfig] = None
    storage_config: Optional[StorageConfig] = None


class SessionStartRequest(BaseModel):
    device_ids: Optional[List[str]] = None
    exclude_offline: bool = False
    scheduled_start_at: Optional[datetime] = None


class SessionStopRequest(BaseModel):
    device_ids: Optional[List[str]] = None


class ValidationIssue(BaseModel):
    device_id: Optional[str] = None
    severity: str = "error"  # error | warning
    code: str
    message: str


class SessionValidationResult(BaseModel):
    valid: bool
    issues: List[ValidationIssue] = Field(default_factory=list)
    offline_devices: List[str] = Field(default_factory=list)


class SessionResponse(BaseModel):
    session_id: str
    name: str
    description: str
    status: str
    schema_id: str
    schema_version: int
    output_formats: List[str]
    selected_receivers: List[str]
    network_selections: Dict[str, List[Dict[str, Any]]]
    recording_config: Dict[str, Any]
    storage_config: Dict[str, Any]
    scheduled_start_at: Optional[datetime] = None
    created_at: datetime
    started_at: Optional[datetime] = None
    stopped_at: Optional[datetime] = None
