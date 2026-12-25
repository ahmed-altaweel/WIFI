"""Central storage directory validation, template resolution, and safe dataset browsing."""

from __future__ import annotations

import hashlib
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from string import Formatter
from typing import Any, Dict, List, Optional

from app.core.config import Settings
from app.database.connection import DatabaseManager
from app.database.repositories.command_repo import SettingsRepository
from app.models.session import DirectoryTemplate, StorageConfig

SAFE_SEGMENT_RE = re.compile(r"^[a-zA-Z0-9._-]+$")
DEFAULT_ROOT_SETTING_KEY = "default_storage_root"
SUPPORTED_PATTERN_PLACEHOLDERS = ("session_id", "receiver_id", "recording_id", "date", "format")


def _file_sha256(path: Path) -> str:
    sha = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(65536):
            sha.update(chunk)
    return sha.hexdigest().lower()


def sanitize_segment(value: str, fallback: str = "unnamed") -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "_", (value or "").strip()).strip("._")
    if not cleaned or cleaned in (".", ".."):
        return fallback
    return cleaned[:100]


class StorageManager:
    def __init__(self, db_manager: DatabaseManager, settings: Settings):
        self.db_manager = db_manager
        self.settings = settings
        self.settings_repo = SettingsRepository()

    def get_default_root(self) -> Path:
        with self.db_manager.session() as db:
            configured = self.settings_repo.get(db, DEFAULT_ROOT_SETTING_KEY)
        if configured:
            p = Path(configured).resolve()
            if self.is_allowed_root(p):
                p.mkdir(parents=True, exist_ok=True)
                return p
        self.settings.storage_root.mkdir(parents=True, exist_ok=True)
        return self.settings.storage_root

    def set_default_root(self, new_root: str) -> Path:
        candidate = Path(new_root).resolve()
        if not self.is_allowed_root(candidate):
            raise ValueError(
                f"Directory '{candidate}' is outside configured allowed storage roots: "
                f"{[str(r) for r in self.settings.allowed_storage_roots]}"
            )
        candidate.mkdir(parents=True, exist_ok=True)
        with self.db_manager.session() as db:
            self.settings_repo.set(db, DEFAULT_ROOT_SETTING_KEY, str(candidate))
        return candidate

    def is_allowed_root(self, candidate: Path) -> bool:
        resolved = candidate.resolve()
        for root in self.settings.allowed_storage_roots:
            root_resolved = root.resolve()
            if resolved == root_resolved or resolved.is_relative_to(root_resolved):
                return True
        return False

    def validate_storage_config(self, config: StorageConfig) -> List[str]:
        errors: List[str] = []
        if config.destination_root:
            candidate = Path(config.destination_root).resolve()
            if not self.is_allowed_root(candidate):
                errors.append(
                    f"Destination root '{config.destination_root}' is not inside allowed storage directories."
                )
        if config.session_folder_name:
            if ".." in config.session_folder_name or "/" in config.session_folder_name or "\\" in config.session_folder_name:
                errors.append("Session folder name cannot contain path separators or '..'.")
        if config.filename_pattern:
            if ".." in config.filename_pattern or "/" in config.filename_pattern or "\\" in config.filename_pattern:
                errors.append("Filename pattern cannot contain path separators or '..'.")
            try:
                parsed = list(Formatter().parse(config.filename_pattern))
            except ValueError as exc:
                errors.append(f"Invalid filename pattern syntax: {exc}")
            else:
                unsupported = [
                    field_name
                    for _, field_name, _, _ in parsed
                    if field_name is not None and field_name not in SUPPORTED_PATTERN_PLACEHOLDERS
                ]
                if unsupported:
                    errors.append(
                        f"Unsupported filename pattern placeholder(s): {', '.join(repr(u) for u in unsupported)}. "
                        f"Supported placeholders: {', '.join(SUPPORTED_PATTERN_PLACEHOLDERS)}."
                    )
        return errors

    @staticmethod
    def _path_conflicts(candidate: Path, expected_checksum: Optional[str]) -> bool:
        if not candidate.exists():
            return False
        if expected_checksum:
            return _file_sha256(candidate) != expected_checksum.lower()
        return True

    def resolve_destination_path(
        self,
        storage_config: Dict[str, Any],
        session_id: str,
        device_id: str,
        recording_id: str,
        filename: str,
        file_format: str,
        expected_checksum: Optional[str] = None,
    ) -> Path:
        dest_root_str = storage_config.get("destination_root")
        root = Path(dest_root_str).resolve() if dest_root_str else self.get_default_root()
        if not self.is_allowed_root(root):
            raise ValueError("Configured storage destination root is not permitted.")

        template = storage_config.get("directory_template", DirectoryTemplate.TEMPLATE_B.value)
        session_folder = sanitize_segment(
            storage_config.get("session_folder_name") or session_id, fallback=session_id
        )
        safe_dev = sanitize_segment(device_id, fallback="unknown_device")
        safe_rec = sanitize_segment(recording_id, fallback="rec")
        date_str = datetime.now().astimezone().strftime("%Y-%m-%d")

        if template == DirectoryTemplate.TEMPLATE_A.value:
            rel_dir = Path(session_folder) / safe_dev
        elif template == DirectoryTemplate.TEMPLATE_C.value:
            rel_dir = Path(session_folder) / safe_dev / date_str
        else:  # TEMPLATE_B default
            rel_dir = Path(session_folder) / safe_dev / safe_rec

        pattern = storage_config.get("filename_pattern") or "RSSI_{receiver_id}_{recording_id}"
        ext = Path(filename).suffix or f".{file_format.lower()}"
        if ext not in (".csv", ".json", ".jsonl"):
            ext = f".{file_format.lower()}"

        try:
            rendered_stem = pattern.format(
                session_id=session_folder,
                receiver_id=safe_dev,
                recording_id=safe_rec,
                date=date_str,
                format=file_format.lower(),
            )
        except (KeyError, ValueError, IndexError) as exc:
            raise ValueError(f"Invalid filename pattern '{pattern}': {exc}") from exc

        safe_stem = sanitize_segment(rendered_stem, fallback=f"RSSI_{safe_rec}")
        # If template A puts multiple recordings in same RX dir, avoid collision by ensuring recording_id suffix if absent
        if template == DirectoryTemplate.TEMPLATE_A.value and safe_rec not in safe_stem:
            safe_stem = f"{safe_stem}_{safe_rec}"

        final_path = (root / rel_dir / f"{safe_stem}{ext}").resolve()
        if self._path_conflicts(final_path, expected_checksum):
            base_stem = f"{safe_stem}_{safe_rec}" if safe_rec not in safe_stem else safe_stem
            candidate = (root / rel_dir / f"{base_stem}{ext}").resolve()
            counter = 2
            while self._path_conflicts(candidate, expected_checksum):
                candidate = (root / rel_dir / f"{base_stem}_{counter}{ext}").resolve()
                counter += 1
            final_path = candidate

        if not final_path.is_relative_to(root):
            raise ValueError("Path traversal detected in destination path resolution.")
        final_path.parent.mkdir(parents=True, exist_ok=True)
        return final_path

    def resolve_download_path(self, stored_path: str) -> Path:
        candidate = Path(stored_path).resolve()
        if not self.is_allowed_root(candidate):
            raise PermissionError("Requested file is outside allowed storage directories.")
        if not candidate.exists() or not candidate.is_file():
            raise FileNotFoundError("Dataset file not found on disk.")
        return candidate

    def browse_files(self, subdir: Optional[str] = None) -> List[Dict[str, Any]]:
        root = self.get_default_root().resolve()
        if subdir:
            if "\x00" in subdir or Path(subdir).is_absolute():
                raise PermissionError("Access outside storage root denied.")
            target = (root / subdir).resolve()
        else:
            target = root
        if not target.is_relative_to(root):
            raise PermissionError("Access outside storage root denied.")
        if not target.exists():
            return []
        entries: List[Dict[str, Any]] = []
        for entry in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            stat = entry.stat()
            entries.append(
                {
                    "name": entry.name,
                    "relative_path": entry.relative_to(root).as_posix(),
                    "is_dir": entry.is_dir(),
                    "size_bytes": 0 if entry.is_dir() else stat.st_size,
                    "modified_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                }
            )
        return entries

    @staticmethod
    def list_templates() -> List[Dict[str, str]]:
        return [
            {
                "id": DirectoryTemplate.TEMPLATE_A.value,
                "label": "Template A: Session_ID / RX_ID / file",
                "example": "Session_ID/rx-01/RSSI_rx-01_rec-001.csv",
            },
            {
                "id": DirectoryTemplate.TEMPLATE_B.value,
                "label": "Template B: Session_ID / Receiver_ID / Recording_ID / file",
                "example": "Session_ID/rx-01/rec-001/RSSI_rx-01_rec-001.csv",
            },
            {
                "id": DirectoryTemplate.TEMPLATE_C.value,
                "label": "Template C: Session_ID / Receiver_ID / Date / file",
                "example": "Session_ID/rx-01/2026-12-23/RSSI_rx-01_rec-001.csv",
            },
        ]
