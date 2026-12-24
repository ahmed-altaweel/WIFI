"""Wi-Fi network discovery and transmitter mapping domain models."""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class DiscoveredNetworkResponse(BaseModel):
    id: int
    device_id: str
    bssid: str
    ssid: str = ""
    rssi_dbm: Optional[float] = None
    frequency_mhz: Optional[int] = None
    channel: Optional[int] = None
    band: Optional[str] = None
    security: Optional[str] = None
    last_seen_at: datetime
    selected: bool = False
    transmitter_id: Optional[str] = None


class NetworkSelectionItem(BaseModel):
    bssid: str = Field(..., min_length=1, max_length=64)
    ssid: Optional[str] = ""
    transmitter_id: Optional[str] = Field(default=None, max_length=64)
    selected: bool = True
    notes: Optional[str] = Field(default=None, max_length=256)


class NetworkSelectionUpdate(BaseModel):
    selections: List[NetworkSelectionItem]


class TransmitterMappingResponse(BaseModel):
    id: int
    device_id: str
    bssid: str
    ssid: str
    transmitter_id: Optional[str] = None
    selected: bool
    notes: Optional[str] = None
    updated_at: datetime


class TransmitterMappingUpdate(BaseModel):
    bssid: str = Field(..., min_length=1, max_length=64)
    ssid: Optional[str] = ""
    transmitter_id: Optional[str] = Field(default=None, max_length=64)
    selected: bool = True
    allow_reassign: bool = False
    notes: Optional[str] = Field(default=None, max_length=256)
