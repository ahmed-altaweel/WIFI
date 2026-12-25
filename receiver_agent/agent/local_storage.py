"""Local recording storage, atomic writing, SHA-256 checksums, and upload manifest tracking."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, OrderedDict

from agent.data_schema import DataSchema

logger = logging.getLogger("vtw.agent.storage")


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
        raise


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(65536):
            h.update(chunk)
    return h.hexdigest().lower()


def _stream_ndjson_to_json_array(journal_path: Path, final_json: Path) -> int:
    """Stream an NDJSON journal file into a pretty-printed JSON array file without buffering records in RAM."""
    final_json.parent.mkdir(parents=True, exist_ok=True)
    tmp = final_json.with_name(f".{final_json.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    count = 0
    try:
        with open(tmp, "w", encoding="utf-8", newline="") as out_fh:
            if journal_path.exists():
                with open(journal_path, "r", encoding="utf-8") as in_fh:
                    for raw_line in in_fh:
                        stripped = raw_line.strip()
                        if not stripped:
                            continue
                        obj = json.loads(stripped)
                        elem = json.dumps(obj, indent=2, ensure_ascii=False)
                        indented = "\n".join(f"  {ln}" for ln in elem.splitlines())
                        if count == 0:
                            out_fh.write("[\n")
                        else:
                            out_fh.write(",\n")
                        out_fh.write(indented)
                        count += 1
            if count == 0:
                out_fh.write("[]")
            else:
                out_fh.write("\n]")
            out_fh.flush()
            os.fsync(out_fh.fileno())
        os.replace(tmp, final_json)
        return count
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
        raise


class RecordingWriterSession:
    """Handles live writing of CSV, JSON, and JSONL files for a single recording instance."""

    def __init__(self, recording_dir: Path, schema: DataSchema, formats: List[str]):
        self.recording_dir = recording_dir
        self.schema = schema
        self.formats = [f.upper() for f in formats]
        self.field_names = [f.name for f in schema.fields]
        self._csv_file = None
        self._csv_writer = None
        self._jsonl_file = None
        self._json_journal_file = None
        self._finalized = False
        self.finalize_errors: Dict[str, str] = {}

        self.recording_dir.mkdir(parents=True, exist_ok=True)

        if "CSV" in self.formats:
            csv_tmp = self.recording_dir / "RSSI.csv.tmp"
            self._csv_file = open(csv_tmp, "w", encoding="utf-8", newline="")
            self._csv_writer = csv.writer(self._csv_file)
            self._csv_writer.writerow(self.field_names)
            self._csv_file.flush()

        if "JSONL" in self.formats:
            jsonl_tmp = self.recording_dir / "RSSI.jsonl.tmp"
            self._jsonl_file = open(jsonl_tmp, "w", encoding="utf-8")

        if "JSON" in self.formats:
            json_journal_tmp = self.recording_dir / "RSSI.json.journal.tmp"
            self._json_journal_file = open(json_journal_tmp, "w", encoding="utf-8")

    def write_record(self, record: OrderedDict[str, Any]) -> None:
        if self._finalized:
            raise RuntimeError("Cannot write to finalized recording writer")

        if self._csv_writer is not None and self._csv_file is not None:
            row = [
                "" if record.get(col) is None else (
                    json.dumps(record[col], ensure_ascii=False)
                    if isinstance(record[col], (dict, list))
                    else record[col]
                )
                for col in self.field_names
            ]
            self._csv_writer.writerow(row)
            self._csv_file.flush()

        if self._jsonl_file is not None:
            self._jsonl_file.write(json.dumps(record, ensure_ascii=False) + "\n")
            self._jsonl_file.flush()

        if "JSON" in self.formats and self._json_journal_file is not None:
            self._json_journal_file.write(json.dumps(dict(record), ensure_ascii=False) + "\n")
            self._json_journal_file.flush()

    def finalize(self) -> List[Dict[str, Any]]:
        if self._finalized:
            return []
        self._finalized = True
        self.finalize_errors = {}
        outputs: List[Dict[str, Any]] = []

        if self._csv_file is not None:
            try:
                self._csv_file.flush()
                os.fsync(self._csv_file.fileno())
                self._csv_file.close()
                self._csv_file = None
                tmp = self.recording_dir / "RSSI.csv.tmp"
                final_csv = self.recording_dir / "RSSI.csv"
                os.replace(tmp, final_csv)
                outputs.append(
                    {
                        "filename": final_csv.name,
                        "format": "CSV",
                        "path": final_csv,
                        "checksum": compute_sha256(final_csv),
                        "size_bytes": final_csv.stat().st_size,
                    }
                )
            except Exception as exc:
                self.finalize_errors["CSV"] = str(exc)
                logger.exception("Failed finalizing CSV output in %s: %s", self.recording_dir, exc)
            finally:
                if self._csv_file is not None:
                    try:
                        self._csv_file.close()
                    except Exception:
                        pass
                    self._csv_file = None

        if self._jsonl_file is not None:
            try:
                self._jsonl_file.flush()
                os.fsync(self._jsonl_file.fileno())
                self._jsonl_file.close()
                self._jsonl_file = None
                tmp = self.recording_dir / "RSSI.jsonl.tmp"
                final_jsonl = self.recording_dir / "RSSI.jsonl"
                os.replace(tmp, final_jsonl)
                outputs.append(
                    {
                        "filename": final_jsonl.name,
                        "format": "JSONL",
                        "path": final_jsonl,
                        "checksum": compute_sha256(final_jsonl),
                        "size_bytes": final_jsonl.stat().st_size,
                    }
                )
            except Exception as exc:
                self.finalize_errors["JSONL"] = str(exc)
                logger.exception("Failed finalizing JSONL output in %s: %s", self.recording_dir, exc)
            finally:
                if self._jsonl_file is not None:
                    try:
                        self._jsonl_file.close()
                    except Exception:
                        pass
                    self._jsonl_file = None

        if "JSON" in self.formats:
            try:
                if self._json_journal_file is not None:
                    self._json_journal_file.flush()
                    os.fsync(self._json_journal_file.fileno())
                    self._json_journal_file.close()
                    self._json_journal_file = None
                final_json = self.recording_dir / "RSSI.json"
                _stream_ndjson_to_json_array(self.recording_dir / "RSSI.json.journal.tmp", final_json)
                outputs.append(
                    {
                        "filename": final_json.name,
                        "format": "JSON",
                        "path": final_json,
                        "checksum": compute_sha256(final_json),
                        "size_bytes": final_json.stat().st_size,
                    }
                )
                (self.recording_dir / "RSSI.json.journal.tmp").unlink(missing_ok=True)
            except Exception as exc:
                self.finalize_errors["JSON"] = str(exc)
                logger.exception("Failed finalizing JSON output in %s: %s", self.recording_dir, exc)
            finally:
                if self._json_journal_file is not None:
                    try:
                        self._json_journal_file.close()
                    except Exception:
                        pass
                    self._json_journal_file = None

        return outputs


class LocalStorageManager:
    """Manages local ReceiverData/<Session_ID>/<Recording_ID>/ folders and upload manifest."""

    def __init__(self, base_dir: Path):
        self.base_dir = Path(base_dir).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.base_dir / "pending_uploads.json"
        self.archive_path = self.base_dir / "completed_uploads.json"
        self._queue_lock = threading.RLock()
        self._upload_summary_cache: Optional[Dict[str, int]] = None
        self._archived_count_cache: Optional[int] = None
        self._last_recovery_summary: Dict[str, Any] = {
            "recovered_recordings": 0,
            "recovered_files": 0,
            "manifest_rebuilt": False,
            "last_recovery_at": None,
            "recovery_errors": [],
        }

    def get_recovery_summary(self) -> Dict[str, Any]:
        with self._queue_lock:
            return {
                **self._last_recovery_summary,
                "recovery_errors": list(self._last_recovery_summary.get("recovery_errors", [])),
            }

    def get_recording_dir(self, session_id: str, recording_id: str) -> Path:
        safe_sess = Path(session_id).name
        safe_rec = Path(recording_id).name
        rec_dir = (self.base_dir / safe_sess / safe_rec).resolve()
        if not rec_dir.is_relative_to(self.base_dir):
            raise ValueError("Invalid session_id or recording_id path")
        rec_dir.mkdir(parents=True, exist_ok=True)
        return rec_dir

    def create_recording_session_files(
        self,
        session_id: str,
        recording_id: str,
        schema: DataSchema,
        formats: List[str],
        metadata: Dict[str, Any],
    ) -> RecordingWriterSession:
        rec_dir = self.get_recording_dir(session_id, recording_id)
        atomic_write_text(rec_dir / "Schema.json", json.dumps(schema.to_dict(), indent=2, ensure_ascii=False))
        atomic_write_text(
            rec_dir / "Recording_Metadata.json",
            json.dumps(metadata, indent=2, ensure_ascii=False),
        )
        return RecordingWriterSession(rec_dir, schema, formats)

    def update_metadata(self, session_id: str, recording_id: str, metadata: Dict[str, Any]) -> None:
        rec_dir = self.get_recording_dir(session_id, recording_id)
        atomic_write_text(
            rec_dir / "Recording_Metadata.json",
            json.dumps(metadata, indent=2, ensure_ascii=False),
        )

    def has_existing_recording_output(self, session_id: str, recording_id: str) -> bool:
        """Return True if this recording_id already has finalized output or metadata on disk."""
        safe_sess = Path(session_id).name
        safe_rec = Path(recording_id).name
        rec_dir = (self.base_dir / safe_sess / safe_rec).resolve()
        if not rec_dir.is_relative_to(self.base_dir):
            raise ValueError("Invalid session_id or recording_id path")
        if not rec_dir.exists():
            return False
        for fname in ("RSSI.csv", "RSSI.json", "RSSI.jsonl"):
            if (rec_dir / fname).exists():
                return True
        meta_path = rec_dir / "Recording_Metadata.json"
        if meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                if isinstance(meta, dict) and (meta.get("outputs") or meta.get("stopped_at")):
                    return True
            except Exception:
                return True
        return False

    def _load_completed_keys(self) -> set[tuple[str, str, str]]:
        if not self.archive_path.exists():
            return set()
        try:
            archived = json.loads(self.archive_path.read_text(encoding="utf-8"))
            if not isinstance(archived, list):
                return set()
            return {
                (
                    str(item.get("session_id") or ""),
                    str(item.get("recording_id") or ""),
                    str(item.get("filename") or ""),
                )
                for item in archived
                if isinstance(item, dict)
            }
        except Exception:
            return set()

    def _backup_corrupt_manifest(self) -> Optional[Path]:
        if not self.manifest_path.exists():
            return None
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup = self.manifest_path.with_name(
            f"{self.manifest_path.name}.corrupt.{stamp}.{os.getpid()}"
        )
        idx = 1
        while backup.exists():
            backup = self.manifest_path.with_name(
                f"{self.manifest_path.name}.corrupt.{stamp}.{os.getpid()}.{idx}"
            )
            idx += 1
        os.replace(self.manifest_path, backup)
        return backup

    def _rebuild_upload_queue_from_metadata(self) -> List[Dict[str, Any]]:
        rebuilt: List[Dict[str, Any]] = []
        seen: set[tuple[str, str, str]] = set()
        completed_keys = self._load_completed_keys()

        if self.base_dir.exists():
            for session_dir in sorted(self.base_dir.iterdir()):
                if not session_dir.is_dir() or session_dir.name.startswith("."):
                    continue
                for rec_dir in sorted(session_dir.iterdir()):
                    if not rec_dir.is_dir() or rec_dir.name.startswith("."):
                        continue
                    meta_path = rec_dir / "Recording_Metadata.json"
                    if not meta_path.exists():
                        continue
                    try:
                        meta = json.loads(meta_path.read_text(encoding="utf-8"))
                    except Exception:
                        continue
                    if not isinstance(meta, dict):
                        continue
                    session_id = str(meta.get("session_id") or session_dir.name)
                    recording_id = str(meta.get("recording_id") or rec_dir.name)
                    created_at = str(
                        meta.get("stopped_at")
                        or meta.get("created_at")
                        or datetime.now(timezone.utc).isoformat()
                    )
                    outputs = meta.get("outputs") or []
                    if not isinstance(outputs, list):
                        continue
                    for out in outputs:
                        if not isinstance(out, dict):
                            continue
                        fname = str(out.get("filename") or "")
                        if not fname:
                            continue
                        key = (session_id, recording_id, fname)
                        if key in seen or key in completed_keys:
                            continue
                        file_path = rec_dir / fname
                        if not file_path.exists():
                            continue
                        seen.add(key)
                        rebuilt.append(
                            {
                                "session_id": session_id,
                                "recording_id": recording_id,
                                "filename": fname,
                                "format": str(out.get("format") or Path(fname).suffix.lstrip(".").upper()),
                                "path": str(file_path),
                                "checksum": str(out.get("checksum") or compute_sha256(file_path)),
                                "size_bytes": int(out.get("size_bytes") or file_path.stat().st_size),
                                "status": "pending",
                                "attempts": 0,
                                "created_at": created_at,
                            }
                        )
        self.save_upload_queue(rebuilt)
        self._last_recovery_summary["manifest_rebuilt"] = True
        self._last_recovery_summary["last_recovery_at"] = datetime.now(timezone.utc).isoformat()
        return rebuilt

    def load_upload_queue(self) -> List[Dict[str, Any]]:
        with self._queue_lock:
            if not self.manifest_path.exists():
                return []
            try:
                data = json.loads(self.manifest_path.read_text(encoding="utf-8"))
                if not isinstance(data, list) or any(not isinstance(item, dict) for item in data):
                    raise ValueError("Upload manifest must be a JSON list of objects")
                return data
            except Exception as exc:
                backup = self._backup_corrupt_manifest()
                logger.error(
                    "Corrupt upload manifest detected (%s); backed up to %s and rebuilding from metadata.",
                    exc,
                    backup,
                )
                return self._rebuild_upload_queue_from_metadata()

    def _update_summary_cache_locked(self, queue: List[Dict[str, Any]], archived_count: Optional[int] = None) -> Dict[str, int]:
        if archived_count is None:
            if self._archived_count_cache is not None:
                archived_count = self._archived_count_cache
            else:
                archived_count = len(self.load_completed_archive())
        summary = {
            "total": len(queue) + archived_count,
            "pending": 0,
            "retry_wait": 0,
            "completed": archived_count,
            "failed": 0,
        }
        for item in queue:
            st = str(item.get("status") or "pending")
            if st in summary:
                summary[st] += 1
            else:
                summary["pending"] += 1
        self._upload_summary_cache = summary
        return dict(summary)

    def save_upload_queue(self, items: List[Dict[str, Any]]) -> None:
        with self._queue_lock:
            atomic_write_text(self.manifest_path, json.dumps(items, indent=2, ensure_ascii=False))
            self._update_summary_cache_locked(items)

    def enqueue_upload(
        self,
        session_id: str,
        recording_id: str,
        file_info: Dict[str, Any],
        created_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        with self._queue_lock:
            queue = self.load_upload_queue()
            filename = file_info["filename"]
            for existing in queue:
                if (
                    existing.get("session_id") == session_id
                    and existing.get("recording_id") == recording_id
                    and existing.get("filename") == filename
                ):
                    return existing
            if (session_id, recording_id, filename) in self._load_completed_keys():
                return {
                    "session_id": session_id,
                    "recording_id": recording_id,
                    "filename": filename,
                    "format": file_info["format"],
                    "path": str(file_info["path"]),
                    "checksum": file_info["checksum"],
                    "size_bytes": file_info["size_bytes"],
                    "status": "completed",
                }
            entry = {
                "session_id": session_id,
                "recording_id": recording_id,
                "filename": filename,
                "format": file_info["format"],
                "path": str(file_info["path"]),
                "checksum": file_info["checksum"],
                "size_bytes": file_info["size_bytes"],
                "status": "pending",
                "attempts": 0,
                "created_at": created_at or datetime.now().astimezone().isoformat(),
            }
            queue.append(entry)
            self.save_upload_queue(queue)
            return entry

    def load_completed_archive(self) -> List[Dict[str, Any]]:
        """Load archived completed upload records."""
        with self._queue_lock:
            if not self.archive_path.exists():
                self._archived_count_cache = 0
                return []
            try:
                data = json.loads(self.archive_path.read_text(encoding="utf-8"))
                items = [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []
                self._archived_count_cache = len(items)
                return items
            except Exception:
                self._archived_count_cache = 0
                return []

    def _save_completed_archive(self, items: List[Dict[str, Any]]) -> None:
        capped = items[-2000:] if len(items) > 2000 else items
        atomic_write_text(self.archive_path, json.dumps(capped, indent=2, ensure_ascii=False))
        self._archived_count_cache = len(capped)

    def _append_to_completed_archive(self, completed_items: List[Dict[str, Any]]) -> None:
        if not completed_items:
            return
        archived = self.load_completed_archive()
        by_key: Dict[tuple[str, str, str], int] = {
            (
                str(it.get("session_id") or ""),
                str(it.get("recording_id") or ""),
                str(it.get("filename") or ""),
            ): idx
            for idx, it in enumerate(archived)
        }
        now_iso = datetime.now(timezone.utc).isoformat()
        for entry in completed_items:
            archived_entry = dict(entry)
            archived_entry["status"] = "completed"
            archived_entry.setdefault("completed_at", now_iso)
            key = (
                str(archived_entry.get("session_id") or ""),
                str(archived_entry.get("recording_id") or ""),
                str(archived_entry.get("filename") or ""),
            )
            if key in by_key:
                archived[by_key[key]] = archived_entry
            else:
                by_key[key] = len(archived)
                archived.append(archived_entry)
        self._save_completed_archive(archived)

    def archive_completed_uploads(self) -> int:
        """Move completed entries from pending_uploads.json into completed_uploads.json."""
        with self._queue_lock:
            queue = self.load_upload_queue()
            remaining: List[Dict[str, Any]] = []
            completed: List[Dict[str, Any]] = []
            for item in queue:
                if item.get("status") == "completed":
                    completed.append(item)
                else:
                    remaining.append(item)
            if completed:
                self._append_to_completed_archive(completed)
                self.save_upload_queue(remaining)
            return len(completed)

    def update_upload_item(
        self,
        session_id: str,
        recording_id: str,
        filename: str,
        updates: Dict[str, Any],
    ) -> bool:
        """Atomically update a single queued item without overwriting concurrent enqueues."""
        with self._queue_lock:
            queue = self.load_upload_queue()
            updated = False
            archive_now = updates.get("status") == "completed"
            remaining: List[Dict[str, Any]] = []
            newly_completed: List[Dict[str, Any]] = []
            for item in queue:
                if (
                    item.get("session_id") == session_id
                    and item.get("recording_id") == recording_id
                    and item.get("filename") == filename
                ):
                    item.update(updates)
                    updated = True
                    if archive_now:
                        newly_completed.append(item)
                        continue
                remaining.append(item)
            if updated:
                if newly_completed:
                    self._append_to_completed_archive(newly_completed)
                self.save_upload_queue(remaining)
            return updated

    def retry_waiting_uploads(self) -> int:
        """Reset backoff timer on retry_wait/failed items so uploader retries immediately."""
        with self._queue_lock:
            queue = self.load_upload_queue()
            reset_count = 0
            for item in queue:
                if item.get("status") in ("retry_wait", "failed"):
                    item["status"] = "pending"
                    item["next_attempt_ts"] = 0.0
                    reset_count += 1
            if reset_count:
                self.save_upload_queue(queue)
            return reset_count

    def get_upload_summary(self, cached: bool = False) -> Dict[str, int]:
        """Return counts of upload manifest items by status (active queue + archived completed)."""
        with self._queue_lock:
            if cached and self._upload_summary_cache is not None:
                return dict(self._upload_summary_cache)
            queue = self.load_upload_queue()
            archived = self.load_completed_archive()
            return self._update_summary_cache_locked(queue, archived_count=len(archived))

    @staticmethod
    def _drop_incomplete_last_line_bytes(raw_bytes: bytes) -> bytes:
        if not raw_bytes:
            return b""
        if not raw_bytes.endswith(b"\n"):
            last_nl = raw_bytes.rfind(b"\n")
            return raw_bytes[: last_nl + 1] if last_nl != -1 else b""
        return raw_bytes

    @classmethod
    def _recover_csv_tmp(cls, rec_dir: Path) -> tuple[Optional[Dict[str, Any]], int]:
        csv_tmp = rec_dir / "RSSI.csv.tmp"
        final_csv = rec_dir / "RSSI.csv"
        if final_csv.exists():
            if csv_tmp.exists():
                csv_tmp.unlink(missing_ok=True)
            row_count = cls._count_csv_rows(final_csv)
            if row_count <= 0:
                return None, 0
            return (
                {
                    "filename": final_csv.name,
                    "format": "CSV",
                    "path": final_csv,
                    "checksum": compute_sha256(final_csv),
                    "size_bytes": final_csv.stat().st_size,
                },
                row_count,
            )
        if not csv_tmp.exists():
            return None, 0

        raw_bytes = csv_tmp.read_bytes()
        kept_bytes = cls._drop_incomplete_last_line_bytes(raw_bytes)
        if not kept_bytes:
            csv_tmp.unlink(missing_ok=True)
            return None, 0

        try:
            text = kept_bytes.decode("utf-8")
        except UnicodeDecodeError:
            prev_nl = kept_bytes.rstrip(b"\r\n").rfind(b"\n")
            kept_bytes = kept_bytes[: prev_nl + 1] if prev_nl != -1 else b""
            if not kept_bytes:
                csv_tmp.unlink(missing_ok=True)
                return None, 0
            try:
                text = kept_bytes.decode("utf-8")
            except UnicodeDecodeError:
                csv_tmp.unlink(missing_ok=True)
                return None, 0

        rows: List[List[str]] = []
        csv_error = False
        reader = csv.reader(io.StringIO(text, newline=""))
        while True:
            try:
                rows.append(next(reader))
            except StopIteration:
                break
            except csv.Error:
                csv_error = True
                break

        if not rows:
            csv_tmp.unlink(missing_ok=True)
            return None, 0

        header = rows[0]
        data_rows = rows[1:]
        needs_rewrite = csv_error
        if not csv_error and data_rows and len(data_rows[-1]) != len(header):
            data_rows = data_rows[:-1]
            needs_rewrite = True

        if not data_rows:
            csv_tmp.unlink(missing_ok=True)
            return None, 0

        if needs_rewrite:
            with open(csv_tmp, "w", encoding="utf-8", newline="") as fh:
                writer = csv.writer(fh, lineterminator="\r\n")
                writer.writerow(header)
                writer.writerows(data_rows)
                fh.flush()
                os.fsync(fh.fileno())
        elif kept_bytes != raw_bytes:
            with open(csv_tmp, "wb") as fh:
                fh.write(kept_bytes)
                fh.flush()
                os.fsync(fh.fileno())

        os.replace(csv_tmp, final_csv)
        return (
            {
                "filename": final_csv.name,
                "format": "CSV",
                "path": final_csv,
                "checksum": compute_sha256(final_csv),
                "size_bytes": final_csv.stat().st_size,
            },
            len(data_rows),
        )

    @staticmethod
    def _count_csv_rows(path: Path) -> int:
        try:
            with open(path, "r", encoding="utf-8", newline="") as fh:
                rows = list(csv.reader(fh))
            return max(0, len(rows) - 1)
        except Exception:
            return 0

    @classmethod
    def _parse_ndjson_lines(cls, raw_bytes: bytes) -> tuple[List[bytes], List[Dict[str, Any]]]:
        lines = raw_bytes.splitlines(keepends=True)
        if not lines:
            return [], []
        last = lines[-1]
        drop_last = False
        if not last.endswith(b"\n"):
            drop_last = True
        else:
            try:
                parsed = json.loads(last.decode("utf-8"))
                if not isinstance(parsed, dict):
                    drop_last = True
            except Exception:
                drop_last = True
        if drop_last:
            lines = lines[:-1]

        kept_lines: List[bytes] = []
        records: List[Dict[str, Any]] = []
        for raw_line in lines:
            if not raw_line.strip():
                continue
            obj = json.loads(raw_line.decode("utf-8"))
            if isinstance(obj, dict):
                kept_lines.append(raw_line)
                records.append(obj)
        return kept_lines, records

    @classmethod
    def _recover_jsonl_tmp(cls, rec_dir: Path) -> tuple[Optional[Dict[str, Any]], int]:
        jsonl_tmp = rec_dir / "RSSI.jsonl.tmp"
        final_jsonl = rec_dir / "RSSI.jsonl"
        if final_jsonl.exists():
            if jsonl_tmp.exists():
                jsonl_tmp.unlink(missing_ok=True)
            lines = [ln for ln in final_jsonl.read_text(encoding="utf-8").splitlines() if ln.strip()]
            if not lines:
                return None, 0
            return (
                {
                    "filename": final_jsonl.name,
                    "format": "JSONL",
                    "path": final_jsonl,
                    "checksum": compute_sha256(final_jsonl),
                    "size_bytes": final_jsonl.stat().st_size,
                },
                len(lines),
            )
        if not jsonl_tmp.exists():
            return None, 0

        raw_bytes = jsonl_tmp.read_bytes()
        kept_lines, records = cls._parse_ndjson_lines(raw_bytes)
        if not records:
            jsonl_tmp.unlink(missing_ok=True)
            return None, 0

        out_bytes = b"".join(kept_lines)
        if out_bytes != raw_bytes:
            with open(jsonl_tmp, "wb") as fh:
                fh.write(out_bytes)
                fh.flush()
                os.fsync(fh.fileno())
        os.replace(jsonl_tmp, final_jsonl)
        return (
            {
                "filename": final_jsonl.name,
                "format": "JSONL",
                "path": final_jsonl,
                "checksum": compute_sha256(final_jsonl),
                "size_bytes": final_jsonl.stat().st_size,
            },
            len(records),
        )

    @classmethod
    def _recover_json_journal_tmp(cls, rec_dir: Path) -> tuple[Optional[Dict[str, Any]], int]:
        journal_tmp = rec_dir / "RSSI.json.journal.tmp"
        final_json = rec_dir / "RSSI.json"
        if final_json.exists():
            try:
                existing_records = json.loads(final_json.read_text(encoding="utf-8"))
                if isinstance(existing_records, list) and len(existing_records) > 0:
                    journal_tmp.unlink(missing_ok=True)
                    return (
                        {
                            "filename": final_json.name,
                            "format": "JSON",
                            "path": final_json,
                            "checksum": compute_sha256(final_json),
                            "size_bytes": final_json.stat().st_size,
                        },
                        len(existing_records),
                    )
            except Exception:
                pass
            if not journal_tmp.exists():
                return None, 0
        if not journal_tmp.exists():
            return None, 0

        raw_bytes = journal_tmp.read_bytes()
        kept_lines, records = cls._parse_ndjson_lines(raw_bytes)
        if not records:
            journal_tmp.unlink(missing_ok=True)
            return None, 0

        out_bytes = b"".join(kept_lines)
        if out_bytes != raw_bytes:
            with open(journal_tmp, "wb") as fh:
                fh.write(out_bytes)
                fh.flush()
                os.fsync(fh.fileno())

        count = _stream_ndjson_to_json_array(journal_tmp, final_json)
        journal_tmp.unlink(missing_ok=True)
        return (
            {
                "filename": final_json.name,
                "format": "JSON",
                "path": final_json,
                "checksum": compute_sha256(final_json),
                "size_bytes": final_json.stat().st_size,
            },
            count,
        )

    def recover_orphaned_recordings(self) -> List[Dict[str, Any]]:
        """Finalize orphaned recording temp/journal files at startup, mark metadata recovered, and queue once."""
        recovered_recordings: List[Dict[str, Any]] = []
        recovered_file_count = 0
        errors: List[str] = []

        if not self.base_dir.exists():
            return []

        for session_dir in sorted(self.base_dir.iterdir()):
            if not session_dir.is_dir() or session_dir.name.startswith("."):
                continue
            for rec_dir in sorted(session_dir.iterdir()):
                if not rec_dir.is_dir() or rec_dir.name.startswith("."):
                    continue

                meta_path = rec_dir / "Recording_Metadata.json"
                metadata: Dict[str, Any] = {}
                if meta_path.exists():
                    try:
                        loaded = json.loads(meta_path.read_text(encoding="utf-8"))
                        if isinstance(loaded, dict):
                            metadata = loaded
                    except Exception as exc:
                        logger.warning("Unreadable metadata in %s: %s", rec_dir, exc)

                if metadata.get("recovered") is True:
                    continue

                has_tmp = any(
                    (rec_dir / name).exists()
                    for name in ("RSSI.csv.tmp", "RSSI.jsonl.tmp", "RSSI.json.journal.tmp")
                )
                if not has_tmp and (not metadata or metadata.get("stopped_at")):
                    continue

                session_id = str(metadata.get("session_id") or session_dir.name)
                recording_id = str(metadata.get("recording_id") or rec_dir.name)
                outputs: List[Dict[str, Any]] = []
                row_counts: List[int] = []

                for fn in (self._recover_csv_tmp, self._recover_jsonl_tmp, self._recover_json_journal_tmp):
                    try:
                        out_info, count = fn(rec_dir)
                        if out_info is not None:
                            outputs.append(out_info)
                            row_counts.append(count)
                    except Exception as exc:
                        msg = f"{session_id}/{recording_id}: {exc}"
                        errors.append(msg)
                        logger.exception("Error recovering orphaned recording %s: %s", rec_dir, exc)

                recovered_at = datetime.now(timezone.utc).isoformat()
                metadata["session_id"] = session_id
                metadata["recording_id"] = recording_id
                metadata["recovered"] = True
                metadata["recovered_at"] = recovered_at
                metadata.setdefault("stopped_at", recovered_at)
                if row_counts:
                    metadata["measurement_count"] = max(row_counts)
                else:
                    metadata.setdefault("measurement_count", 0)
                metadata["outputs"] = [
                    {
                        "filename": o["filename"],
                        "format": o["format"],
                        "checksum": o["checksum"],
                        "size_bytes": o["size_bytes"],
                    }
                    for o in outputs
                ]
                atomic_write_text(meta_path, json.dumps(metadata, indent=2, ensure_ascii=False))

                for out in outputs:
                    self.enqueue_upload(
                        session_id,
                        recording_id,
                        out,
                        created_at=recovered_at,
                    )
                    recovered_file_count += 1

                recovered_recordings.append(
                    {
                        "session_id": session_id,
                        "recording_id": recording_id,
                        "outputs": list(metadata["outputs"]),
                        "measurement_count": metadata["measurement_count"],
                    }
                )

        with self._queue_lock:
            self._last_recovery_summary = {
                "recovered_recordings": len(recovered_recordings),
                "recovered_files": recovered_file_count,
                "manifest_rebuilt": self._last_recovery_summary.get("manifest_rebuilt", False),
                "last_recovery_at": datetime.now(timezone.utc).isoformat() if recovered_recordings else self._last_recovery_summary.get("last_recovery_at"),
                "recovery_errors": errors,
            }
        return recovered_recordings
