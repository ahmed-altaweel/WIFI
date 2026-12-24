"""Resilient chunked HTTP file uploader with exponential backoff retry and manifest persistence."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional

import httpx

from agent.config import AgentConfig
from agent.local_storage import LocalStorageManager, compute_sha256

logger = logging.getLogger("vtw.agent.uploader")


class _UploadAborted(Exception):
    """Internal sentinel raised when agent shutdown interrupts an in-flight upload."""


class _PermanentUploadError(Exception):
    """Non-retryable authorization/validation error requiring user intervention or manual retry."""


class _ConflictReinitError(Exception):
    """Recoverable offset or checksum conflict resolved by re-initializing with the controller."""


def _extract_error_detail(resp: httpx.Response) -> str:
    try:
        data = resp.json()
        if isinstance(data, dict) and data.get("detail"):
            return str(data["detail"])
    except Exception:
        pass
    text = (resp.text or "").strip()
    return text[:200] if text else f"HTTP {resp.status_code}"


class FileUploader:
    """Uploads finalized recording files to the Central Controller with retry & resumability."""

    def __init__(
        self,
        config: AgentConfig,
        storage: LocalStorageManager,
        on_status_change: Optional[Callable[[str, Dict[str, Any]], None]] = None,
    ):
        self.config = config
        self.storage = storage
        self.on_status_change = on_status_change
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._active_uploads = 0
        self._current_file: Optional[str] = None
        self._last_error: Optional[str] = None

    @property
    def is_uploading(self) -> bool:
        with self._lock:
            return self._active_uploads > 0

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._worker_loop, name="vtw-uploader", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        if self._thread:
            self._thread.join(timeout=5.0)

    def notify_new_files(self) -> None:
        self._wake_event.set()

    def retry_now(self) -> int:
        """Reset backoff for waiting/failed items and wake uploader immediately."""
        count = self.storage.retry_waiting_uploads()
        self._wake_event.set()
        return count

    def get_status_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            active = self._active_uploads > 0
            current_file = self._current_file
            last_error = self._last_error
        summary = self.storage.get_upload_summary(cached=True)
        return {
            "active": active,
            "current_file": current_file,
            "last_error": last_error,
            **summary,
        }

    def _headers(self) -> Dict[str, str]:
        return {
            "X-Device-ID": self.config.device_id,
            "X-Device-Token": self.config.device_token,
        }

    def _delete_local_after_confirmed_completion(self, file_path: Path) -> None:
        if not self.config.delete_local_after_upload:
            return
        try:
            file_path.unlink(missing_ok=True)
        except Exception as exc:
            logger.warning("Could not delete local file %s: %s", file_path, exc)

    def _raise_for_auth_or_permanent_init(self, resp: httpx.Response) -> None:
        detail = _extract_error_detail(resp)
        if resp.status_code == 401:
            raise _PermanentUploadError(
                f"Authentication failed (HTTP 401): check device_id/device_token in config, then retry manually ({detail})."
            )
        if resp.status_code == 403:
            raise _PermanentUploadError(
                f"Upload forbidden (HTTP 403): verify device permissions/recording ownership, then retry manually ({detail})."
            )
        if resp.status_code in (400, 422):
            raise _PermanentUploadError(
                f"Upload rejected by controller (HTTP {resp.status_code}): {detail}."
            )
        resp.raise_for_status()

    def upload_single_item(self, item: Dict[str, Any]) -> bool:
        file_path = Path(item["path"])
        if not file_path.exists():
            raise FileNotFoundError(f"Local file missing for upload: {file_path}")

        expected_checksum = compute_sha256(file_path)
        total_bytes = file_path.stat().st_size

        with httpx.Client(
            base_url=self.config.controller_url,
            headers=self._headers(),
            timeout=30.0,
            trust_env=False,
        ) as client:
            for round_idx in range(3):
                try:
                    init_resp = client.post(
                        "/api/uploads/init",
                        json={
                            "recording_id": item["recording_id"],
                            "session_id": item["session_id"],
                            "filename": item["filename"],
                            "format": item["format"],
                            "expected_checksum": expected_checksum,
                            "total_bytes": total_bytes,
                            "chunk_size": self.config.upload_chunk_size,
                        },
                    )
                    if init_resp.status_code >= 400:
                        self._raise_for_auth_or_permanent_init(init_resp)
                    init_data = init_resp.json()

                    if init_data.get("already_completed"):
                        logger.info("Upload already completed on controller for %s", item["filename"])
                        self._delete_local_after_confirmed_completion(file_path)
                        return True

                    upload_id = init_data["upload_id"]
                    offset = int(init_data.get("uploaded_bytes", 0))

                    with open(file_path, "rb") as fh:
                        fh.seek(offset)
                        while offset < total_bytes:
                            if self._stop_event.is_set():
                                raise _UploadAborted("Upload interrupted by agent stop")
                            chunk = fh.read(self.config.upload_chunk_size)
                            if not chunk:
                                break
                            put_resp = client.put(
                                f"/api/uploads/{upload_id}/chunk",
                                params={"offset": offset},
                                content=chunk,
                                headers={**self._headers(), "Content-Type": "application/octet-stream"},
                            )
                            if put_resp.status_code == 401:
                                raise _PermanentUploadError(
                                    f"Authentication failed (HTTP 401): check device_id/device_token, then retry manually ({_extract_error_detail(put_resp)})."
                                )
                            if put_resp.status_code == 403:
                                raise _PermanentUploadError(
                                    f"Upload forbidden (HTTP 403): verify device permissions, then retry manually ({_extract_error_detail(put_resp)})."
                                )
                            if put_resp.status_code in (400, 404, 409):
                                raise _ConflictReinitError(
                                    f"Chunk upload conflict (HTTP {put_resp.status_code}): {_extract_error_detail(put_resp)}"
                                )
                            put_resp.raise_for_status()
                            offset += len(chunk)

                    if self._stop_event.is_set():
                        raise _UploadAborted("Upload interrupted by agent stop")

                    comp_resp = client.post(f"/api/uploads/{upload_id}/complete")
                    if comp_resp.status_code == 401:
                        raise _PermanentUploadError(
                            f"Authentication failed (HTTP 401): check device_id/device_token, then retry manually ({_extract_error_detail(comp_resp)})."
                        )
                    if comp_resp.status_code == 403:
                        raise _PermanentUploadError(
                            f"Upload forbidden (HTTP 403): verify device permissions, then retry manually ({_extract_error_detail(comp_resp)})."
                        )
                    if comp_resp.status_code in (404, 409, 422):
                        raise _ConflictReinitError(
                            f"Upload completion conflict (HTTP {comp_resp.status_code}): {_extract_error_detail(comp_resp)}"
                        )
                    comp_resp.raise_for_status()
                    comp_data = comp_resp.json()
                    if comp_data.get("status") != "Completed":
                        raise RuntimeError(f"Unexpected upload completion state: {comp_data}")

                    logger.info("Uploaded %s (%d bytes) successfully", item["filename"], total_bytes)
                    self._delete_local_after_confirmed_completion(file_path)
                    return True
                except _ConflictReinitError as exc:
                    if round_idx < 2:
                        logger.warning(
                            "Recoverable upload conflict for %s (%s); re-initializing upload.",
                            item["filename"],
                            exc,
                        )
                        continue
                    raise RuntimeError(str(exc)) from exc
        return False

    def _worker_loop(self) -> None:
        try:
            self.storage.archive_completed_uploads()
        except Exception as exc:
            logger.debug("Initial completed-upload archive pass skipped: %s", exc)

        while not self._stop_event.is_set():
            did_work = False
            queue = self.storage.load_upload_queue()

            now = time.time()
            for item in queue:
                if self._stop_event.is_set():
                    break
                if item.get("status") in ("completed", "failed"):
                    continue
                next_try = float(item.get("next_attempt_ts", 0.0))
                if next_try > now:
                    continue

                did_work = True
                session_id = str(item.get("session_id") or "")
                recording_id = str(item.get("recording_id") or "")
                filename = str(item.get("filename") or "")

                with self._lock:
                    self._active_uploads += 1
                    self._current_file = filename
                if self.on_status_change:
                    self.on_status_change("Uploading", {"filename": filename, "recording_id": recording_id})
                try:
                    ok = self.upload_single_item(item)
                    if ok:
                        with self._lock:
                            self._last_error = None
                        self.storage.update_upload_item(
                            session_id,
                            recording_id,
                            filename,
                            {"status": "completed", "last_error": None},
                        )
                        if self.on_status_change:
                            self.on_status_change("Upload Complete", {"filename": filename, "recording_id": recording_id})
                except _UploadAborted:
                    logger.info("Upload paused for %s during agent shutdown (will resume on restart)", filename)
                    break
                except (FileNotFoundError, _PermanentUploadError) as exc:
                    err_msg = str(exc)
                    attempts = int(item.get("attempts", 0)) + 1
                    logger.error("Permanent upload error for %s (paused until manual retry): %s", filename, err_msg)
                    with self._lock:
                        self._last_error = err_msg
                    self.storage.update_upload_item(
                        session_id,
                        recording_id,
                        filename,
                        {"attempts": attempts, "status": "failed", "last_error": err_msg},
                    )
                    if self.on_status_change:
                        self.on_status_change(
                            "Error",
                            {"error": err_msg, "recording_id": recording_id, "filename": filename, "permanent": True},
                        )
                except Exception as exc:
                    attempts = int(item.get("attempts", 0)) + 1
                    delay = min(
                        self.config.upload_retry_max_seconds,
                        self.config.upload_retry_base_seconds * (2 ** min(attempts - 1, 6)),
                    )
                    err_msg = str(exc)
                    with self._lock:
                        self._last_error = err_msg
                    self.storage.update_upload_item(
                        session_id,
                        recording_id,
                        filename,
                        {
                            "attempts": attempts,
                            "status": "retry_wait",
                            "next_attempt_ts": time.time() + delay,
                            "last_error": err_msg,
                        },
                    )
                    logger.warning(
                        "Upload attempt #%d failed for %s (retry in %.1fs): %s",
                        attempts,
                        filename,
                        delay,
                        exc,
                    )
                    if self.on_status_change:
                        self.on_status_change("Error", {"error": f"Upload failed ({filename}): {exc}", "recording_id": recording_id})
                finally:
                    with self._lock:
                        self._active_uploads = max(0, self._active_uploads - 1)
                        if self._active_uploads == 0:
                            self._current_file = None

            if not did_work:
                self._wake_event.wait(timeout=2.0)
                self._wake_event.clear()
