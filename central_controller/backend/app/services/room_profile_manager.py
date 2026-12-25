"""Service layer for managing reusable Room Profiles (geometry, device coordinates, and presets)."""

from __future__ import annotations

import json
import uuid
from typing import Any, Dict, List

from app.database.connection import DatabaseManager
from app.database.models_orm import RoomProfileORM
from app.database.repositories.room_profile_repo import RoomProfileRepository
from app.models.room_profile import (
    RoomProfileCreate,
    RoomProfileUpdate,
    validate_finite_float,
    validate_room_devices,
    validate_room_presets,
)


class RoomProfileConflictError(ValueError):
    """Raised when a Room Profile name conflicts with an existing profile."""


class RoomProfileManager:
    def __init__(self, db_manager: DatabaseManager):
        self.db_manager = db_manager
        self.repo = RoomProfileRepository()

    @staticmethod
    def _to_dict(row: RoomProfileORM) -> Dict[str, Any]:
        return {
            "profile_id": row.profile_id,
            "name": row.name,
            "description": row.description,
            "room_length": float(row.room_length),
            "room_width": float(row.room_width),
            "cell_size": float(row.cell_size),
            "devices": json.loads(row.devices_json or "{}"),
            "presets": json.loads(row.presets_json or "{}"),
            "created_by": row.created_by,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }

    def list_profiles(self) -> List[Dict[str, Any]]:
        with self.db_manager.session() as db:
            return [self._to_dict(r) for r in self.repo.list_all(db)]

    def get_profile(self, profile_id: str) -> Dict[str, Any]:
        with self.db_manager.session() as db:
            row = self.repo.get(db, profile_id)
            if not row:
                raise KeyError(f"Room profile '{profile_id}' not found")
            return self._to_dict(row)

    def create_profile(self, payload: RoomProfileCreate, *, created_by: str = "admin") -> Dict[str, Any]:
        room_length = validate_finite_float(payload.room_length, "room_length", min_val=0.0, max_val=200.0, exclusive_min=True)
        room_width = validate_finite_float(payload.room_width, "room_width", min_val=0.0, max_val=200.0, exclusive_min=True)
        cell_size = validate_finite_float(payload.cell_size, "cell_size", min_val=0.0, max_val=50.0, exclusive_min=True)
        devices = validate_room_devices(payload.devices, room_length, room_width)
        presets = validate_room_presets(payload.presets, room_length, room_width)
        clean_name = payload.name.strip()

        with self.db_manager.session() as db:
            if self.repo.get_by_name(db, clean_name):
                raise RoomProfileConflictError(f"يوجد ملف غرفة بنفس الاسم '{clean_name}' مسبقاً.")
            pid = f"room-{uuid.uuid4().hex[:12]}"
            row = self.repo.create(
                db,
                RoomProfileORM(
                    profile_id=pid,
                    name=clean_name,
                    description=(payload.description or "").strip(),
                    room_length=room_length,
                    room_width=room_width,
                    cell_size=cell_size,
                    devices_json=json.dumps(devices, ensure_ascii=False),
                    presets_json=json.dumps(presets, ensure_ascii=False),
                    created_by=created_by,
                ),
            )
            return self._to_dict(row)

    def update_profile(self, profile_id: str, payload: RoomProfileUpdate) -> Dict[str, Any]:
        with self.db_manager.session() as db:
            row = self.repo.get(db, profile_id)
            if not row:
                raise KeyError(f"Room profile '{profile_id}' not found")

            next_name = payload.name.strip() if payload.name is not None else row.name
            if next_name != row.name:
                existing = self.repo.get_by_name(db, next_name)
                if existing and existing.profile_id != profile_id:
                    raise RoomProfileConflictError(f"يوجد ملف غرفة بنفس الاسم '{next_name}' مسبقاً.")

            next_length = (
                validate_finite_float(payload.room_length, "room_length", min_val=0.0, max_val=200.0, exclusive_min=True)
                if payload.room_length is not None
                else float(row.room_length)
            )
            next_width = (
                validate_finite_float(payload.room_width, "room_width", min_val=0.0, max_val=200.0, exclusive_min=True)
                if payload.room_width is not None
                else float(row.room_width)
            )
            next_cell = (
                validate_finite_float(payload.cell_size, "cell_size", min_val=0.0, max_val=50.0, exclusive_min=True)
                if payload.cell_size is not None
                else float(row.cell_size)
            )

            raw_devices = payload.devices if payload.devices is not None else json.loads(row.devices_json or "{}")
            raw_presets = payload.presets if payload.presets is not None else json.loads(row.presets_json or "{}")
            next_devices = validate_room_devices(raw_devices, next_length, next_width)
            next_presets = validate_room_presets(raw_presets, next_length, next_width)

            row.name = next_name
            if payload.description is not None:
                row.description = payload.description.strip()
            row.room_length = next_length
            row.room_width = next_width
            row.cell_size = next_cell
            row.devices_json = json.dumps(next_devices, ensure_ascii=False)
            row.presets_json = json.dumps(next_presets, ensure_ascii=False)
            db.flush()
            return self._to_dict(row)

    def duplicate_profile(
        self,
        profile_id: str,
        *,
        new_name: str | None = None,
        created_by: str = "admin",
    ) -> Dict[str, Any]:
        with self.db_manager.session() as db:
            src = self.repo.get(db, profile_id)
            if not src:
                raise KeyError(f"Room profile '{profile_id}' not found")

            if new_name is not None and new_name.strip():
                candidate = new_name.strip()
                if self.repo.get_by_name(db, candidate):
                    raise RoomProfileConflictError(f"يوجد ملف غرفة بنفس الاسم '{candidate}' مسبقاً.")
            else:
                base = f"{src.name} (نسخة)"
                candidate = base
                idx = 2
                while self.repo.get_by_name(db, candidate):
                    candidate = f"{src.name} (نسخة {idx})"
                    idx += 1

            pid = f"room-{uuid.uuid4().hex[:12]}"
            dup = self.repo.create(
                db,
                RoomProfileORM(
                    profile_id=pid,
                    name=candidate[:120],
                    description=src.description,
                    room_length=float(src.room_length),
                    room_width=float(src.room_width),
                    cell_size=float(src.cell_size),
                    devices_json=src.devices_json,
                    presets_json=src.presets_json,
                    created_by=created_by,
                ),
            )
            return self._to_dict(dup)

    def delete_profile(self, profile_id: str) -> None:
        with self.db_manager.session() as db:
            row = self.repo.get(db, profile_id)
            if not row:
                raise KeyError(f"Room profile '{profile_id}' not found")
            self.repo.delete(db, row)
