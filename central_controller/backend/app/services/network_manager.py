"""Wi-Fi network discovery and per-receiver transmitter mapping service."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from app.database.connection import DatabaseManager
from app.database.repositories.device_repo import DeviceRepository
from app.database.repositories.network_repo import NetworkRepository
from app.models.network import (
    DiscoveredNetworkResponse,
    NetworkSelectionItem,
    TransmitterMappingResponse,
    TransmitterMappingUpdate,
)
from app.services.websocket_manager import WebSocketManager


class NetworkManager:
    def __init__(self, db_manager: DatabaseManager, ws_manager: WebSocketManager):
        self.db_manager = db_manager
        self.ws_manager = ws_manager
        self.repo = NetworkRepository()
        self.device_repo = DeviceRepository()

    def count_discovered_networks(self) -> int:
        with self.db_manager.session() as db:
            return self.repo.count_all_discovered(db)

    def get_networks_for_device(self, device_id: str) -> List[DiscoveredNetworkResponse]:
        with self.db_manager.session() as db:
            discovered = self.repo.list_discovered_for_device(db, device_id)
            mappings = {m.bssid: m for m in self.repo.list_mappings_for_device(db, device_id)}
            out: List[DiscoveredNetworkResponse] = []
            for row in discovered:
                m = mappings.get(row.bssid)
                out.append(
                    DiscoveredNetworkResponse(
                        id=row.id,
                        device_id=row.device_id,
                        bssid=row.bssid,
                        ssid=row.ssid,
                        rssi_dbm=row.rssi_dbm,
                        frequency_mhz=row.frequency_mhz,
                        channel=row.channel,
                        band=row.band,
                        security=row.security,
                        last_seen_at=row.last_seen_at,
                        selected=bool(m.selected) if m else False,
                        transmitter_id=m.transmitter_id if m else None,
                    )
                )
            return out

    def get_mappings_for_device(self, device_id: str) -> List[TransmitterMappingResponse]:
        with self.db_manager.session() as db:
            return [
                TransmitterMappingResponse(
                    id=m.id,
                    device_id=m.device_id,
                    bssid=m.bssid,
                    ssid=m.ssid,
                    transmitter_id=m.transmitter_id,
                    selected=m.selected,
                    notes=m.notes,
                    updated_at=m.updated_at,
                )
                for m in self.repo.list_mappings_for_device(db, device_id)
            ]

    def update_network_selections(
        self, device_id: str, selections: List[NetworkSelectionItem], allow_reassign: bool = False
    ) -> List[TransmitterMappingResponse]:
        with self.db_manager.session() as db:
            if not self.device_repo.get(db, device_id):
                raise KeyError(f"Device '{device_id}' not found")
            for item in selections:
                self.repo.upsert_mapping(
                    db,
                    device_id=device_id,
                    bssid=item.bssid,
                    ssid=item.ssid or "",
                    transmitter_id=item.transmitter_id,
                    selected=item.selected,
                    allow_reassign=allow_reassign,
                    notes=item.notes,
                )
            rows = self.repo.list_mappings_for_device(db, device_id)
            return [
                TransmitterMappingResponse(
                    id=m.id,
                    device_id=m.device_id,
                    bssid=m.bssid,
                    ssid=m.ssid,
                    transmitter_id=m.transmitter_id,
                    selected=m.selected,
                    notes=m.notes,
                    updated_at=m.updated_at,
                )
                for m in rows
            ]

    def upsert_transmitter_mapping(
        self, device_id: str, payload: TransmitterMappingUpdate
    ) -> TransmitterMappingResponse:
        with self.db_manager.session() as db:
            if not self.device_repo.get(db, device_id):
                raise KeyError(f"Device '{device_id}' not found")
            m = self.repo.upsert_mapping(
                db,
                device_id=device_id,
                bssid=payload.bssid,
                ssid=payload.ssid or "",
                transmitter_id=payload.transmitter_id,
                selected=payload.selected,
                allow_reassign=payload.allow_reassign,
                notes=payload.notes,
            )
            return TransmitterMappingResponse(
                id=m.id,
                device_id=m.device_id,
                bssid=m.bssid,
                ssid=m.ssid,
                transmitter_id=m.transmitter_id,
                selected=m.selected,
                notes=m.notes,
                updated_at=m.updated_at,
            )

    async def handle_scan_results(self, device_id: str, payload: Dict[str, Any]) -> None:
        networks = payload.get("networks", [])
        scan_ts = datetime.now(timezone.utc)
        with self.db_manager.session() as db:
            if not self.device_repo.get(db, device_id):
                return
            self.repo.replace_discovered_for_device(db, device_id, networks, scan_time=scan_ts)
            self.device_repo.update_last_scan(db, device_id, scan_ts)

        items = [n.model_dump(mode="json") for n in self.get_networks_for_device(device_id)]
        await self.ws_manager.broadcast(
            "scan_results",
            {"device_id": device_id, "scan_timestamp": scan_ts.isoformat(), "networks": items},
        )
        await self.ws_manager.emit_activity(
            "scan_completed",
            f"Wi-Fi scan completed on '{device_id}': {len(items)} networks discovered.",
            device_id=device_id,
            details={"count": len(items)},
        )
