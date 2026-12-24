"""Device domain models."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class DeviceStatus(str, Enum):
    DISCONNECTED = "Disconnected"
    CONNECTED = "Connected"
    IDLE = "Idle"
    SCANNING = "Scanning"
    CONFIGURING = "Configuring"
    RECORDING = "Recording"
    STOPPING = "Stopping"
    UPLOADING = "Uploading"
    UPLOAD_COMPLETE = "Upload Complete"
    ERROR = "Error"


class DeviceProvisionRequest(BaseModel):
    device_id: str = Field(..., min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9._-]+$")
    description: Optional[str] = Field(default=None, max_length=256)


class DeviceProvisionResponse(BaseModel):
    device_id: str
    mqtt_username: str
    device_token: str
    mqtt_password: str
    mqtt_host: str
    mqtt_port: int
    controller_url: str
    warnings: List[str] = Field(default_factory=list)


class DeviceEnableUpdate(BaseModel):
    enabled: bool


class DeviceResponse(BaseModel):
    device_id: str
    hostname: Optional[str] = None
    ip_address: Optional[str] = None
    os_info: Optional[str] = None
    adapter_info: Optional[str] = None
    mac_address: Optional[str] = None
    agent_version: Optional[str] = None
    enabled: bool = True
    online: bool = False
    status: str = DeviceStatus.DISCONNECTED.value
    recording_status: str = "Idle"
    last_heartbeat: Optional[datetime] = None
    last_scan_at: Optional[datetime] = None
    last_error: Optional[str] = None
    metrics: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
