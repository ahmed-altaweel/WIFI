"""Local recording storage, atomic writing, SHA-256 checksums, and upload manifest tracking."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, OrderedDict

from agent.data_schema import DataSchema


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
        self._json_records: List[Dict[str, Any]] = []
        self._finalized = False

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

        if "JSON" in self.formats:
            self._json_records.append(dict(record))

    def finalize(self) -> List[Dict[str, Any]]:
        if self._finalized:
            return []
        self._finalized = True
        outputs: List[Dict[str, Any]] = []

        if self._csv_file is not None:
            self._csv_file.flush()
            os.fsync(self._csv_file.fileno())
            self._csv_file.close()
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

        if self._jsonl_file is not None:
            self._jsonl_file.flush()
            os.fsync(self._jsonl_file.fileno())
            self._jsonl_file.close()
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

        if "JSON" in self.formats:
            final_json = self.recording_dir / "RSSI.json"
            atomic_write_text(final_json, json.dumps(self._json_records, indent=2, ensure_ascii=False))
            outputs.append(
                {
                    "filename": final_json.name,
                    "format": "JSON",
                    "path": final_json,
                    "checksum": compute_sha256(final_json),
                    "size_bytes": final_json.stat().st_size,
                }
            )

        return outputs


class LocalStorageManager:
    """Manages local ReceiverData/<Session_ID>/<Recording_ID>/ folders and upload manifest."""

    def __init__(self, base_dir: Path):
        self.base_dir = Path(base_dir).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.base_dir / "pending_uploads.json"
        self._queue_lock = threading.RLock()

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

    def load_upload_queue(self) -> List[Dict[str, Any]]:
        with self._queue_lock:
            if not self.manifest_path.exists():
                return []
            try:
                data = json.loads(self.manifest_path.read_text(encoding="utf-8"))
                return data if isinstance(data, list) else []
            except Exception:
                return []

    def save_upload_queue(self, items: List[Dict[str, Any]]) -> None:
        with self._queue_lock:
            atomic_write_text(self.manifest_path, json.dumps(items, indent=2, ensure_ascii=False))

    def enqueue_upload(
        self,
        session_id: str,
        recording_id: str,
        file_info: Dict[str, Any],
        created_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        with self._queue_lock:
            queue = self.load_upload_queue()
            entry = {
                "session_id": session_id,
                "recording_id": recording_id,
                "filename": file_info["filename"],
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
            for item in queue:
                if (
                    item.get("session_id") == session_id
                    and item.get("recording_id") == recording_id
                    and item.get("filename") == filename
                ):
                    item.update(updates)
                    updated = True
            if updated:
                self.save_upload_queue(queue)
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

    def get_upload_summary(self) -> Dict[str, int]:
        """Return counts of upload manifest items by status."""
        with self._queue_lock:
            queue = self.load_upload_queue()
            summary = {"total": len(queue), "pending": 0, "retry_wait": 0, "completed": 0, "failed": 0}
            for item in queue:
                st = str(item.get("status") or "pending")
                if st in summary:
                    summary[st] += 1
                else:
                    summary["pending"] += 1
            return summary
