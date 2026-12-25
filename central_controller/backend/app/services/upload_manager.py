"""Resumable/chunked and verified HTTP file upload management service."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from app.core.config import Settings
from app.database.connection import DatabaseManager
from app.database.models_orm import UploadORM
from app.database.repositories.session_repo import SessionRepository
from app.database.repositories.upload_repo import UploadRepository
from app.models.upload import UploadInitRequest, UploadInitResponse, UploadResponse
from app.services.storage_manager import StorageManager
from app.services.websocket_manager import WebSocketManager


class UploadManager:
    def __init__(
        self,
        db_manager: DatabaseManager,
        settings: Settings,
        storage_manager: StorageManager,
        ws_manager: WebSocketManager,
        progress_broadcast_interval_seconds: float = 0.75,
    ):
        self.db_manager = db_manager
        self.settings = settings
        self.storage_manager = storage_manager
        self.ws_manager = ws_manager
        self.repo = UploadRepository()
        self.session_repo = SessionRepository()
        self._dest_lock = threading.Lock()
        self._progress_lock = threading.Lock()
        self._progress_broadcast_interval = float(progress_broadcast_interval_seconds)
        self._last_progress_broadcast: dict[str, float] = {}

    @staticmethod
    def _to_response(row: UploadORM) -> UploadResponse:
        return UploadResponse(
            upload_id=row.upload_id,
            recording_id=row.recording_id,
            session_id=row.session_id,
            device_id=row.device_id,
            filename=row.filename,
            format=row.format,
            expected_checksum=row.expected_checksum,
            actual_checksum=row.actual_checksum,
            total_bytes=row.total_bytes,
            uploaded_bytes=row.uploaded_bytes,
            status=row.status,
            destination_path=row.destination_path,
            error_message=row.error_message,
            attempts=row.attempts,
            created_at=row.created_at,
            completed_at=row.completed_at,
        )

    def _staging_file(self, upload_id: str) -> Path:
        safe_id = Path(upload_id).name
        return (self.settings.upload_staging_dir / f"{safe_id}.part").resolve()

    def list_uploads(self, session_id: Optional[str] = None) -> List[UploadResponse]:
        with self.db_manager.session() as db:
            return [self._to_response(r) for r in self.repo.list_all(db, session_id=session_id)]

    def get_upload(self, upload_id: str) -> Optional[UploadResponse]:
        with self.db_manager.session() as db:
            row = self.repo.get(db, upload_id)
            return self._to_response(row) if row else None

    async def init_upload(self, device_id: str, req: UploadInitRequest) -> UploadInitResponse:
        if req.total_bytes > self.settings.max_upload_bytes:
            raise ValueError(
                f"Upload size {req.total_bytes} exceeds maximum limit of {self.settings.max_upload_bytes} bytes."
            )

        safe_filename = Path(req.filename).name
        if not safe_filename or safe_filename != req.filename or ".." in safe_filename:
            raise ValueError("Invalid filename")

        with self.db_manager.session() as db:
            rec = self.session_repo.get_recording(db, req.recording_id)
            if not rec or rec.device_id != device_id or rec.session_id != req.session_id:
                raise PermissionError("Recording does not exist or does not belong to this device/session.")

            completed = self.repo.find_completed(
                db, req.recording_id, safe_filename, req.expected_checksum.lower()
            )
            if completed:
                return UploadInitResponse(
                    upload_id=completed.upload_id,
                    already_completed=True,
                    uploaded_bytes=completed.total_bytes,
                    destination_path=completed.destination_path,
                )

            existing = self.repo.find_by_key(db, req.recording_id, safe_filename)
            if (
                existing
                and existing.status in ("Pending", "Uploading", "Failed")
                and existing.expected_checksum == req.expected_checksum.lower()
            ):
                part = self._staging_file(existing.upload_id)
                if existing.status == "Failed":
                    part.unlink(missing_ok=True)
                    current_size = 0
                else:
                    current_size = part.stat().st_size if part.exists() else 0
                    if current_size > req.total_bytes:
                        part.unlink(missing_ok=True)
                        current_size = 0
                existing.status = "Uploading"
                existing.attempts += 1
                existing.uploaded_bytes = current_size
                existing.error_message = None
                db.flush()
                return UploadInitResponse(
                    upload_id=existing.upload_id,
                    already_completed=False,
                    uploaded_bytes=current_size,
                )

            upload_id = f"upl-{uuid.uuid4().hex[:14]}"
            row = UploadORM(
                upload_id=upload_id,
                recording_id=req.recording_id,
                session_id=req.session_id,
                device_id=device_id,
                filename=safe_filename,
                format=req.format.upper(),
                expected_checksum=req.expected_checksum.lower(),
                total_bytes=req.total_bytes,
                uploaded_bytes=0,
                status="Uploading",
                attempts=1,
            )
            self.repo.create(db, row)
            resp = self._to_response(row)

        with self._progress_lock:
            self._last_progress_broadcast[upload_id] = time.monotonic()
        await self.ws_manager.broadcast("upload_updated", resp.model_dump(mode="json"))
        return UploadInitResponse(upload_id=upload_id, already_completed=False, uploaded_bytes=0)

    async def write_chunk(self, device_id: str, upload_id: str, offset: int, data: bytes) -> UploadResponse:
        if offset < 0:
            raise ValueError("Offset must be non-negative")
        with self.db_manager.session() as db:
            row = self.repo.get(db, upload_id)
            if not row or row.device_id != device_id:
                raise PermissionError("Upload not found or unauthorized")
            if row.status == "Completed":
                return self._to_response(row)
            if offset + len(data) > self.settings.max_upload_bytes or offset + len(data) > row.total_bytes:
                raise ValueError("Chunk exceeds declared total upload size or system limit")

            part = self._staging_file(upload_id)
            part.parent.mkdir(parents=True, exist_ok=True)
            mode = "r+b" if part.exists() else "w+b"
            with open(part, mode) as fh:
                fh.seek(offset)
                fh.write(data)
                fh.flush()
            row.uploaded_bytes = part.stat().st_size
            row.status = "Uploading"
            db.flush()
            resp = self._to_response(row)

        now = time.monotonic()
        should_broadcast = resp.status != "Uploading" or resp.uploaded_bytes >= resp.total_bytes
        with self._progress_lock:
            last_ts = self._last_progress_broadcast.get(upload_id, 0.0)
            if should_broadcast or (now - last_ts) >= self._progress_broadcast_interval:
                self._last_progress_broadcast[upload_id] = now
                should_broadcast = True
        if should_broadcast:
            await self.ws_manager.broadcast("upload_updated", resp.model_dump(mode="json"))
        return resp

    async def complete_upload(self, device_id: str, upload_id: str) -> UploadResponse:
        failure_resp: Optional[UploadResponse] = None
        failure_activity_msg: Optional[str] = None
        failure_error: Optional[str] = None
        remove_part_path: Optional[Path] = None

        with self.db_manager.session() as db:
            row = self.repo.get(db, upload_id)
            if not row or row.device_id != device_id:
                raise PermissionError("Upload not found or unauthorized")
            if row.status == "Completed":
                return self._to_response(row)

            part = self._staging_file(upload_id)
            if not part.exists():
                row.status = "Failed"
                row.error_message = "Staging file missing"
                db.flush()
                failure_resp = self._to_response(row)
                failure_activity_msg = (
                    f"Upload failed for '{row.filename}' from '{device_id}': staging file missing."
                )
                failure_error = "Uploaded file data not found on server"
            else:
                sha = hashlib.sha256()
                with open(part, "rb") as fh:
                    while chunk := fh.read(65536):
                        sha.update(chunk)
                actual_checksum = sha.hexdigest().lower()

                if actual_checksum != row.expected_checksum.lower():
                    row.actual_checksum = actual_checksum
                    row.status = "Failed"
                    row.error_message = (
                        f"Checksum mismatch (expected {row.expected_checksum}, got {actual_checksum})"
                    )
                    db.flush()
                    failure_resp = self._to_response(row)
                    failure_activity_msg = (
                        f"Upload checksum failed for '{row.filename}' from '{device_id}'."
                    )
                    failure_error = row.error_message
                    remove_part_path = part
                else:
                    sess = self.session_repo.get_session(db, row.session_id)
                    storage_cfg = json.loads(sess.storage_config_json) if sess else {}
                    with self._dest_lock:
                        dest_path = self.storage_manager.resolve_destination_path(
                            storage_config=storage_cfg,
                            session_id=row.session_id,
                            device_id=row.device_id,
                            recording_id=row.recording_id,
                            filename=row.filename,
                            file_format=row.format,
                            expected_checksum=actual_checksum,
                        )
                        tmp_dest = dest_path.with_name(f"{dest_path.name}.{upload_id}.tmp")
                        shutil.move(str(part), str(tmp_dest))
                        os.replace(str(tmp_dest), str(dest_path))

                    row.actual_checksum = actual_checksum
                    row.uploaded_bytes = dest_path.stat().st_size
                    row.status = "Completed"
                    row.destination_path = str(dest_path)
                    row.error_message = None
                    row.completed_at = datetime.now(timezone.utc)
                    db.flush()
                    resp = self._to_response(row)

        if failure_error is not None:
            with self._progress_lock:
                self._last_progress_broadcast.pop(upload_id, None)
            if remove_part_path is not None:
                remove_part_path.unlink(missing_ok=True)
            if failure_resp is not None:
                await self.ws_manager.broadcast("upload_updated", failure_resp.model_dump(mode="json"))
            if failure_activity_msg is not None:
                await self.ws_manager.emit_activity(
                    "upload_failed",
                    failure_activity_msg,
                    device_id=device_id,
                )
            raise ValueError(failure_error)

        with self._progress_lock:
            self._last_progress_broadcast.pop(upload_id, None)
        await self.ws_manager.broadcast("upload_updated", resp.model_dump(mode="json"))
        await self.ws_manager.emit_activity(
            "file_uploaded",
            f"Uploaded '{resp.filename}' from '{device_id}' ({resp.uploaded_bytes} bytes, SHA-256 verified).",
            device_id=device_id,
            details={"upload_id": resp.upload_id, "session_id": resp.session_id},
        )
        return resp
