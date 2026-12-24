"""Discovered Wi-Fi networks and per-receiver transmitter mapping repository."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.database.models_orm import DiscoveredNetworkORM, TransmitterMappingORM


class NetworkRepository:
    def list_discovered_for_device(self, db: Session, device_id: str) -> List[DiscoveredNetworkORM]:
        stmt = (
            select(DiscoveredNetworkORM)
            .where(DiscoveredNetworkORM.device_id == device_id)
            .order_by(DiscoveredNetworkORM.rssi_dbm.desc().nulls_last(), DiscoveredNetworkORM.ssid)
        )
        return list(db.scalars(stmt).all())

    def count_all_discovered(self, db: Session) -> int:
        return int(db.scalar(select(func.count()).select_from(DiscoveredNetworkORM)) or 0)

    def replace_discovered_for_device(
        self, db: Session, device_id: str, networks: List[Dict[str, Any]], scan_time: Optional[datetime] = None
    ) -> List[DiscoveredNetworkORM]:
        now = scan_time or datetime.now(timezone.utc)
        db.execute(delete(DiscoveredNetworkORM).where(DiscoveredNetworkORM.device_id == device_id))
        created: List[DiscoveredNetworkORM] = []
        seen_bssids = set()
        for item in networks:
            bssid = (item.get("bssid") or "").strip().lower()
            if not bssid or bssid in seen_bssids:
                continue
            seen_bssids.add(bssid)
            row = DiscoveredNetworkORM(
                device_id=device_id,
                bssid=bssid,
                ssid=item.get("ssid") or "",
                rssi_dbm=item.get("rssi_dbm"),
                frequency_mhz=item.get("frequency_mhz"),
                channel=item.get("channel"),
                band=item.get("band"),
                security=item.get("security"),
                last_seen_at=now,
            )
            db.add(row)
            created.append(row)
        db.flush()
        return created

    def list_mappings_for_device(self, db: Session, device_id: str) -> List[TransmitterMappingORM]:
        stmt = select(TransmitterMappingORM).where(TransmitterMappingORM.device_id == device_id)
        return list(db.scalars(stmt).all())

    def get_mapping(self, db: Session, device_id: str, bssid: str) -> Optional[TransmitterMappingORM]:
        stmt = select(TransmitterMappingORM).where(
            TransmitterMappingORM.device_id == device_id,
            TransmitterMappingORM.bssid == bssid.strip().lower(),
        )
        return db.scalar(stmt)

    def get_mapping_by_tx(
        self, db: Session, device_id: str, transmitter_id: str
    ) -> Optional[TransmitterMappingORM]:
        stmt = select(TransmitterMappingORM).where(
            TransmitterMappingORM.device_id == device_id,
            TransmitterMappingORM.transmitter_id == transmitter_id,
        )
        return db.scalar(stmt)

    def upsert_mapping(
        self,
        db: Session,
        device_id: str,
        bssid: str,
        ssid: str,
        transmitter_id: Optional[str],
        selected: bool,
        allow_reassign: bool = False,
        notes: Optional[str] = None,
    ) -> TransmitterMappingORM:
        norm_bssid = bssid.strip().lower()
        clean_tx = transmitter_id.strip() if transmitter_id else None

        # Never silently assign a new BSSID to an existing transmitter_id on the same receiver
        if clean_tx:
            existing_tx = self.get_mapping_by_tx(db, device_id, clean_tx)
            if existing_tx and existing_tx.bssid != norm_bssid:
                if not allow_reassign:
                    raise ValueError(
                        f"Transmitter ID '{clean_tx}' on receiver '{device_id}' is already mapped to BSSID '{existing_tx.bssid}'. "
                        f"Refusing to silently reassign to '{norm_bssid}'."
                    )
                existing_tx.transmitter_id = None
                db.flush()

        mapping = self.get_mapping(db, device_id, norm_bssid)
        now = datetime.now(timezone.utc)
        if mapping is None:
            mapping = TransmitterMappingORM(
                device_id=device_id,
                bssid=norm_bssid,
                ssid=ssid or "",
                transmitter_id=clean_tx,
                selected=selected,
                notes=notes,
                updated_at=now,
            )
            db.add(mapping)
        else:
            if ssid:
                mapping.ssid = ssid
            mapping.transmitter_id = clean_tx
            mapping.selected = selected
            if notes is not None:
                mapping.notes = notes
            mapping.updated_at = now
        db.flush()
        return mapping
