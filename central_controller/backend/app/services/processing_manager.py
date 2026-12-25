"""Server-side scientific processing orchestration, configuration management, background execution, and exports."""

from __future__ import annotations

import asyncio
import concurrent.futures
import io
import json
import logging
import shutil
import threading
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from app.core.config import Settings
from app.database.connection import DatabaseManager
from app.database.models_orm import (
    ProcessingConfigORM,
    ProcessingRunORM,
    ProcessingStageResultORM,
)
from app.database.repositories.processing_repo import ProcessingRepository
from app.database.repositories.session_repo import SessionRepository
from app.processing.pipeline_a.engine import PipelineAExecutor, compute_v5_heatmap
from app.processing.pipeline_b.engine import PipelineBExecutor
from app.processing.pipeline_b.math_core import heat_from, proposed_heat
from app.processing.shared.data_loader import load_experiment_raw_dataframe, parse_nb2_as_time
from app.processing.shared.discovery import ExperimentDiscoveryService, inspect_csv_file
from app.processing.shared.persistence import df_to_records, json_safe, load_stage_json
from app.processing.shared.schemas import (
    PIPELINE_A_ID,
    PIPELINE_A_STAGES,
    PIPELINE_B_ID,
    PIPELINE_B_STAGES,
    deep_merge,
    get_pipeline_catalog,
    get_pipeline_defaults,
    parse_nb1_timestamp,
    parse_nb2_period_ts,
    validate_pipeline_config,
)
from app.services.storage_manager import StorageManager
from app.services.websocket_manager import WebSocketManager

logger = logging.getLogger("vtw.controller.processing")


class ProcessingManager:
    def __init__(
        self,
        db_manager: DatabaseManager,
        settings: Settings,
        storage_manager: StorageManager,
        ws_manager: WebSocketManager,
    ):
        self.db_manager = db_manager
        self.settings = settings
        self.storage_manager = storage_manager
        self.ws_manager = ws_manager
        self.repo = ProcessingRepository()
        self.discovery = ExperimentDiscoveryService(db_manager, settings, storage_manager)
        self._executor = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="vtw-proc")
        self._cancel_events: Dict[str, threading.Event] = {}
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def set_event_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def shutdown(self) -> None:
        for ev in self._cancel_events.values():
            ev.set()
        self._executor.shutdown(wait=False)

    def seed_defaults(self) -> None:
        with self.db_manager.session() as db:
            for pid, cid, name, desc in [
                (
                    PIPELINE_A_ID,
                    "cfg-default-v5",
                    "الافتراضي الأصلي — WiFi Localization V5",
                    "الإعدادات الافتراضية المطابقة لدفتر wifi_localization_v5.ipynb.",
                ),
                (
                    PIPELINE_B_ID,
                    "cfg-default-comprehensive",
                    "الافتراضي الأصلي — التحليل الشامل والتوطين والتتبع",
                    "الإعدادات الافتراضية المطابقة لدفتر wifi_localization_analysis_and_tracking.ipynb.",
                ),
            ]:
                if not self.repo.get_config(db, cid):
                    self.repo.create_config(
                        db,
                        ProcessingConfigORM(
                            config_id=cid,
                            name=name,
                            pipeline_id=pid,
                            experiment_id=None,
                            description=desc,
                            config_json=json.dumps(get_pipeline_defaults(pid), ensure_ascii=False),
                            is_default=True,
                            created_by="system",
                        ),
                    )

    @staticmethod
    def _validate_single_segment(raw_value: str, label: str = "المعرّف") -> str:
        raw = (raw_value or "").strip()
        if not raw:
            raise ValueError(f"{label} مطلوب.")
        if raw in (".", "..") or ".." in raw or "/" in raw or "\\" in raw or "\x00" in raw or Path(raw).name != raw:
            raise PermissionError(f"{label} غير مسموح به.")
        return raw

    def _resolve_run_dir(self, run_id: str, *, require_exists: bool = True) -> Path:
        raw_id = self._validate_single_segment(run_id, "معرّف التشغيل")
        runs_root = self.settings.processing_runs_dir.resolve()
        run_dir = (runs_root / raw_id).resolve()
        if run_dir == runs_root or not run_dir.is_relative_to(runs_root):
            raise PermissionError("مسار التشغيل خارج الدليل المسموح به.")
        if require_exists:
            with self.db_manager.session() as db:
                row = self.repo.get_run(db, raw_id)
                if not row:
                    raise KeyError(f"Run '{raw_id}' not found")
        return run_dir

    # ---- Discovery ----
    def list_experiments(self, tz: str = "Etc/GMT-3") -> List[Dict[str, Any]]:
        return self.discovery.discover_experiments(tz=tz)

    def get_experiment_preview(self, experiment_id: str, tz: str = "Etc/GMT-3", limit: int = 40) -> Dict[str, Any]:
        safe_id = self._validate_single_segment(experiment_id, "معرّف التجربة")
        exp = self.discovery.get_experiment(safe_id, tz=tz)
        if not exp:
            raise KeyError(f"Experiment '{safe_id}' not found")
        paths = [Path(f["file_path"]) for f in exp["files"] if f["row_count"] > 0]
        if not paths:
            return {"experiment": exp, "sample": {"columns": [], "rows": [], "total_rows": 0}, "timeline": []}

        raw, load_report = load_experiment_raw_dataframe(
            paths,
            bssid_tx_map=exp.get("bssid_tx_map"),
            auto_adapt_receiver_schema=True,
            normalize_device_ids=True,
            resolve_bssid_from_session=True,
        )
        timeline: List[Dict[str, Any]] = []
        if "Scan_Start" in raw.columns:
            ts = parse_nb2_as_time(raw["Scan_Start"], tz).dropna()
            if not ts.empty:
                buckets = ts.dt.floor("10s").value_counts().sort_index()
                timeline = [{"t": k.strftime("%Y-%m-%d %H:%M:%S"), "iso": k.isoformat(), "rows": int(v)} for k, v in buckets.items()]
        return {
            "experiment": exp,
            "loading_report": load_report,
            "sample": df_to_records(raw, max_rows=limit),
            "timeline": timeline,
        }

    # ---- Catalog & Configs ----
    def get_pipelines_catalog(self) -> List[Dict[str, Any]]:
        return get_pipeline_catalog()

    def _config_to_dict(self, row: ProcessingConfigORM) -> Dict[str, Any]:
        return {
            "config_id": row.config_id,
            "name": row.name,
            "pipeline_id": row.pipeline_id,
            "experiment_id": row.experiment_id,
            "description": row.description,
            "config": json.loads(row.config_json),
            "is_default": row.is_default,
            "created_by": row.created_by,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }

    def list_configs(self, pipeline_id: Optional[str] = None, experiment_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self.db_manager.session() as db:
            return [self._config_to_dict(r) for r in self.repo.list_configs(db, pipeline_id=pipeline_id, experiment_id=experiment_id)]

    def create_config(
        self,
        *,
        name: str,
        pipeline_id: str,
        config: Dict[str, Any],
        experiment_id: Optional[str] = None,
        description: str = "",
        created_by: str = "admin",
    ) -> Dict[str, Any]:
        errors, _, normalized = validate_pipeline_config(pipeline_id, config)
        if errors:
            raise ValueError("; ".join(errors))
        cid = f"cfg-{uuid.uuid4().hex[:12]}"
        with self.db_manager.session() as db:
            row = self.repo.create_config(
                db,
                ProcessingConfigORM(
                    config_id=cid,
                    name=name.strip() or f"إعداد {cid}",
                    pipeline_id=pipeline_id,
                    experiment_id=experiment_id,
                    description=description,
                    config_json=json.dumps(normalized, ensure_ascii=False),
                    is_default=False,
                    created_by=created_by,
                ),
            )
            return self._config_to_dict(row)

    def update_config(
        self,
        config_id: str,
        *,
        name: Optional[str] = None,
        description: Optional[str] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        with self.db_manager.session() as db:
            row = self.repo.get_config(db, config_id)
            if not row:
                raise KeyError(f"Config '{config_id}' not found")
            if row.is_default:
                raise ValueError("لا يمكن تعديل الإعداد الافتراضي للنظام؛ احفظ نسخة جديدة بدلاً منه.")
            if name is not None:
                row.name = name.strip() or row.name
            if description is not None:
                row.description = description
            if config is not None:
                errors, _, normalized = validate_pipeline_config(row.pipeline_id, config)
                if errors:
                    raise ValueError("; ".join(errors))
                row.config_json = json.dumps(normalized, ensure_ascii=False)
            db.flush()
            return self._config_to_dict(row)

    def delete_config(self, config_id: str) -> None:
        with self.db_manager.session() as db:
            row = self.repo.get_config(db, config_id)
            if not row:
                raise KeyError(f"Config '{config_id}' not found")
            if row.is_default:
                raise ValueError("لا يمكن حذف الإعدادات الافتراضية للنظام.")
            self.repo.delete_config(db, row)

    def validate_for_experiment(
        self,
        pipeline_id: str,
        config: Dict[str, Any],
        experiment_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        errors, warnings, normalized = validate_pipeline_config(pipeline_id, config)
        if experiment_id:
            exp = self.discovery.get_experiment(experiment_id, tz=normalized.get("tz", "Etc/GMT-3"))
            if not exp:
                errors.append(f"التجربة '{experiment_id}' غير موجودة.")
            else:
                if exp["total_rows"] == 0:
                    errors.append("التجربة المختارة لا تحتوي على صفوف قياس صالحة.")
                if exp.get("time_min_utc") and exp.get("time_max_utc"):
                    tmin = pd.Timestamp(exp["time_min_utc"])
                    tmax = pd.Timestamp(exp["time_max_utc"])
                    tz = normalized["tz"]
                    if pipeline_id == PIPELINE_A_ID:
                        r0 = parse_nb1_timestamp(normalized["reference_start"], tz).tz_convert("UTC")
                        r1 = parse_nb1_timestamp(normalized["reference_end"], tz).tz_convert("UTC")
                        a0 = parse_nb1_timestamp(normalized["analyze_start"], tz).tz_convert("UTC")
                        a1 = parse_nb1_timestamp(normalized["analyze_end"], tz).tz_convert("UTC")
                        if r1 <= tmin or r0 >= tmax:
                            warnings.append("فترة المرجع المحددة تقع خارج نطاق توقيتات ملفات التجربة.")
                        if a1 <= tmin or a0 >= tmax:
                            warnings.append("فترة التحليل المحددة تقع خارج نطاق توقيتات ملفات التجربة.")
                    else:
                        day = str(normalized["day"])
                        rs = parse_nb2_period_ts(normalized["ref_start"], day, tz).tz_convert("UTC")
                        pe = parse_nb2_period_ts(normalized["person_end"], day, tz).tz_convert("UTC")
                        if pe <= tmin or rs >= tmax:
                            warnings.append("نطاق التجربة (REF..PERSON) يقع خارج نطاق توقيتات الملفات المسجلة.")
                if exp.get("recommended_status_ok") and normalized.get("status_ok") != exp["recommended_status_ok"]:
                    warnings.append(
                        f"عمود Status في هذه التجربة يستخدم '{exp['recommended_status_ok']}' بينما الإعداد الحالي '{normalized.get('status_ok')}'."
                    )
        return {"valid": len(errors) == 0, "errors": errors, "warnings": warnings, "normalized_config": normalized}

    def _resolve_ground_truth_dir(self, experiment_id: str, *, require_exists: bool = True) -> Path:
        raw_id = (experiment_id or "").strip()
        if not raw_id:
            raise ValueError("معرّف التجربة مطلوب.")
        if raw_id in (".", "..") or ".." in raw_id or "/" in raw_id or "\\" in raw_id or "\x00" in raw_id or Path(raw_id).name != raw_id:
            raise PermissionError("مسار معرّف التجربة غير مسموح به.")
        gt_root = (self.settings.data_dir / "ground_truth").resolve()
        gt_dir = (gt_root / raw_id).resolve()
        if gt_dir == gt_root or not gt_dir.is_relative_to(gt_root):
            raise PermissionError("مسار حفظ Ground Truth خارج الدليل المسموح به.")
        if require_exists:
            with self.db_manager.session() as db:
                has_session = SessionRepository().get_session(db, raw_id) is not None
            if not has_session and self.discovery.get_experiment(raw_id) is None:
                raise KeyError(f"Experiment or session '{raw_id}' not found")
        return gt_dir

    def _save_ground_truth_source(
        self,
        experiment_id: str,
        filename: str,
        *,
        content: Optional[bytes] = None,
        src_path: Optional[Path] = None,
    ) -> Dict[str, Any]:
        raw_filename = (filename or "").strip()
        if not raw_filename or ".." in raw_filename or "/" in raw_filename or "\\" in raw_filename or "\x00" in raw_filename:
            raise PermissionError("اسم ملف Ground Truth غير مسموح به.")
        safe_name = Path(raw_filename).name
        if not safe_name.lower().endswith(".csv") or not Path(safe_name).stem.strip("."):
            raise ValueError("يجب أن يكون ملف Ground Truth بصيغة CSV.")

        size_bytes = len(content) if content is not None else (src_path.stat().st_size if src_path is not None else 0)
        if size_bytes <= 0:
            raise ValueError("ملف Ground Truth فارغ.")
        if size_bytes > self.settings.max_upload_bytes:
            raise ValueError("حجم ملف Ground Truth يتجاوز الحد المسموح به.")

        gt_dir = self._resolve_ground_truth_dir(experiment_id, require_exists=True)
        try:
            df = pd.read_csv(src_path if src_path is not None else io.BytesIO(content or b""))
        except Exception as exc:
            raise ValueError(f"تعذر قراءة ملف Ground Truth بصيغة CSV: {exc}") from exc

        cols = list(df.columns)
        compat_a = {"time", "person", "x", "y"}.issubset(cols)
        compat_b = {"Start", "ID", "X", "Y"}.issubset(cols)
        if not (compat_a or compat_b):
            raise ValueError("أعمدة Ground Truth غير مطابقة: يلزم (time,person,x,y) لـ V5 أو (Start,ID,X,Y) للتحليل الشامل.")

        gt_dir.mkdir(parents=True, exist_ok=True)
        dest = (gt_dir / f"{uuid.uuid4().hex[:8]}_{safe_name}").resolve()
        if not dest.is_relative_to(gt_dir):
            raise PermissionError("مسار حفظ ملف Ground Truth غير صالح.")
        if src_path is not None:
            shutil.copyfile(src_path, dest)
        else:
            dest.write_bytes(content or b"")
        return {
            "ground_truth_path": str(dest),
            "filename": safe_name,
            "rows": int(len(df)),
            "columns": cols,
            "compatible_pipelines": [
                p for p, ok in [(PIPELINE_A_ID, compat_a), (PIPELINE_B_ID, compat_b)] if ok
            ],
        }

    def save_ground_truth(self, experiment_id: str, filename: str, content: bytes) -> Dict[str, Any]:
        return self._save_ground_truth_source(experiment_id, filename, content=content)

    def save_ground_truth_file(self, experiment_id: str, filename: str, src_path: Path) -> Dict[str, Any]:
        return self._save_ground_truth_source(experiment_id, filename, src_path=src_path)

    def list_ground_truth_files(self, experiment_id: str) -> List[Dict[str, Any]]:
        gt_dir = self._resolve_ground_truth_dir(experiment_id, require_exists=True)
        if not gt_dir.is_dir():
            return []
        files: List[Dict[str, Any]] = []
        for p in sorted(gt_dir.glob("*.csv"), key=lambda x: x.stat().st_mtime, reverse=True):
            rp = p.resolve()
            if not rp.is_relative_to(gt_dir) or not rp.is_file():
                continue
            try:
                df = pd.read_csv(rp)
                cols = list(df.columns)
                compat_a = {"time", "person", "x", "y"}.issubset(cols)
                compat_b = {"Start", "ID", "X", "Y"}.issubset(cols)
                display_name = p.name.split("_", 1)[1] if len(p.name) > 9 and "_" in p.name else p.name
                files.append(
                    {
                        "ground_truth_path": str(rp),
                        "filename": display_name,
                        "stored_filename": p.name,
                        "rows": int(len(df)),
                        "columns": cols,
                        "compatible_pipelines": [
                            pid for pid, ok in [(PIPELINE_A_ID, compat_a), (PIPELINE_B_ID, compat_b)] if ok
                        ],
                        "modified_at": datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc).isoformat(),
                    }
                )
            except Exception:
                continue
        return files

    def _save_dataset_entries(
        self,
        entries: List[Tuple[str, Any]],
        *,
        is_paths: bool,
        name: Optional[str] = None,
        tz: str = "Etc/GMT-3",
    ) -> Dict[str, Any]:
        if not entries:
            raise ValueError("يرجى اختيار ملف CSV واحد على الأقل للرفع.")

        datasets_root = (self.settings.data_dir / "datasets").resolve()
        datasets_root.mkdir(parents=True, exist_ok=True)
        exp_id = f"uploaded-{uuid.uuid4().hex[:10]}"
        dest_dir = (datasets_root / exp_id).resolve()
        if not dest_dir.is_relative_to(datasets_root):
            raise ValueError("مسار الحفظ غير صالح.")
        dest_dir.mkdir(parents=True, exist_ok=True)

        saved_names: List[str] = []
        used_names: set[str] = set()
        total_bytes = 0
        try:
            for raw_name, source in entries:
                base_name = Path(raw_name or "dataset.csv").name
                if not base_name.lower().endswith(".csv"):
                    raise ValueError(f"الملف '{base_name}' ليس بصيغة CSV صالحة.")
                size_bytes = source.stat().st_size if is_paths else len(source)
                if size_bytes <= 0:
                    raise ValueError(f"الملف '{base_name}' فارغ.")
                total_bytes += size_bytes
                if size_bytes > self.settings.max_upload_bytes or total_bytes > self.settings.max_upload_bytes:
                    raise ValueError(f"حجم الملف '{base_name}' يتجاوز الحد المسموح به.")

                candidate_name = base_name
                if candidate_name in used_names:
                    stem = Path(base_name).stem
                    suffix = Path(base_name).suffix
                    idx = 2
                    while f"{stem}_{idx}{suffix}" in used_names:
                        idx += 1
                    candidate_name = f"{stem}_{idx}{suffix}"
                used_names.add(candidate_name)

                dest_path = (dest_dir / candidate_name).resolve()
                if not dest_path.is_relative_to(dest_dir):
                    raise ValueError("اسم ملف غير صالح.")
                if is_paths:
                    shutil.move(str(source), str(dest_path))
                else:
                    dest_path.write_bytes(source)

                info = inspect_csv_file(dest_path, tz=tz)
                if info.get("error"):
                    raise ValueError(f"فشل تحليل '{candidate_name}': {info['error']}")
                if len(info.get("columns") or []) < 2 or info.get("row_count", 0) <= 0:
                    raise ValueError(f"الملف '{candidate_name}' لا يحتوي على بيانات قياس صالحة.")
                saved_names.append(candidate_name)

            display_name = (name or "").strip()
            if not display_name:
                display_name = (
                    Path(saved_names[0]).stem
                    if len(saved_names) == 1
                    else f"{Path(saved_names[0]).stem} (+{len(saved_names) - 1})"
                )

            manifest = {
                "experiment_id": exp_id,
                "name": display_name,
                "source_type": "uploaded",
                "created_at": datetime.now().astimezone().isoformat(),
                "filenames": saved_names,
            }
            (dest_dir / "dataset_manifest.json").write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            shutil.rmtree(dest_dir, ignore_errors=True)
            raise

        exp = self.discovery.get_experiment(exp_id, tz=tz)
        if not exp:
            shutil.rmtree(dest_dir, ignore_errors=True)
            raise ValueError("تعذر اكتشاف التجربة بعد رفع الملفات.")
        return exp

    def save_uploaded_dataset(
        self,
        files: List[Tuple[str, bytes]],
        *,
        name: Optional[str] = None,
        tz: str = "Etc/GMT-3",
    ) -> Dict[str, Any]:
        return self._save_dataset_entries(files, is_paths=False, name=name, tz=tz)

    def save_uploaded_dataset_from_paths(
        self,
        files: List[Tuple[str, Path]],
        *,
        name: Optional[str] = None,
        tz: str = "Etc/GMT-3",
    ) -> Dict[str, Any]:
        return self._save_dataset_entries(files, is_paths=True, name=name, tz=tz)

    def delete_uploaded_dataset(self, experiment_id: str) -> None:
        safe_id = self._validate_single_segment(experiment_id, "معرّف مجموعة البيانات")
        if not safe_id.startswith("uploaded-"):
            raise ValueError("لا يمكن حذف إلا ملفات البيانات المرفوعة يدوياً.")
        datasets_root = (self.settings.data_dir / "datasets").resolve()
        target_dir = (datasets_root / safe_id).resolve()
        if target_dir == datasets_root or not target_dir.is_relative_to(datasets_root) or not target_dir.is_dir():
            raise KeyError(f"Dataset '{experiment_id}' not found")
        if not (target_dir / "dataset_manifest.json").is_file():
            raise KeyError(f"Dataset '{experiment_id}' not found")
        shutil.rmtree(target_dir)

    # ---- Runs & Execution ----
    def _broadcast_async(self, event: str, data: Any) -> None:
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(self.ws_manager.broadcast(event, data), self._loop)

    def _run_to_dict(self, row: ProcessingRunORM, stages: Optional[List[ProcessingStageResultORM]] = None) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "run_id": row.run_id,
            "experiment_id": row.experiment_id,
            "experiment_label": row.experiment_label,
            "pipeline_id": row.pipeline_id,
            "pipeline_version": row.pipeline_version,
            "config_id": row.config_id,
            "config_snapshot": json.loads(row.config_snapshot_json),
            "input_files": json.loads(row.input_files_json),
            "ground_truth_path": row.ground_truth_path,
            "status": row.status,
            "current_stage": row.current_stage,
            "total_stages": row.total_stages,
            "completed_stages": row.completed_stages,
            "error_message": row.error_message,
            "summary": json.loads(row.summary_json or "{}"),
            "started_by": row.started_by,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "started_at": row.started_at.isoformat() if row.started_at else None,
            "finished_at": row.finished_at.isoformat() if row.finished_at else None,
            "duration_seconds": row.duration_seconds,
        }
        if stages is not None:
            out["stages"] = [
                {
                    "stage_order": s.stage_order,
                    "stage_id": s.stage_id,
                    "stage_name": s.stage_name,
                    "status": s.status,
                    "reason": s.reason,
                    "started_at": s.started_at.isoformat() if s.started_at else None,
                    "finished_at": s.finished_at.isoformat() if s.finished_at else None,
                    "duration_seconds": s.duration_seconds,
                    "metrics": json.loads(s.metrics_json or "{}"),
                    "artifacts": json.loads(s.artifacts_json or "{}"),
                }
                for s in stages
            ]
        return out

    def list_runs(self, experiment_id: Optional[str] = None, pipeline_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self.db_manager.session() as db:
            return [self._run_to_dict(r) for r in self.repo.list_runs(db, experiment_id=experiment_id, pipeline_id=pipeline_id)]

    def get_run(self, run_id: str) -> Dict[str, Any]:
        with self.db_manager.session() as db:
            r = self.repo.get_run(db, run_id)
            if not r:
                raise KeyError(f"Run '{run_id}' not found")
            stages = self.repo.list_stages(db, run_id)
            return self._run_to_dict(r, stages=stages)

    def start_run(
        self,
        *,
        experiment_id: str,
        pipeline_id: str,
        config: Dict[str, Any],
        config_id: Optional[str] = None,
        selected_files: Optional[List[str]] = None,
        ground_truth_path: Optional[str] = None,
        started_by: str = "admin",
    ) -> Dict[str, Any]:
        val = self.validate_for_experiment(pipeline_id, config, experiment_id=experiment_id)
        if not val["valid"]:
            raise ValueError("; ".join(val["errors"]))
        normalized = val["normalized_config"]

        exp = self.discovery.get_experiment(experiment_id, tz=normalized.get("tz", "Etc/GMT-3"))
        if not exp:
            raise KeyError(f"Experiment '{experiment_id}' not found")

        files = exp["files"]
        if selected_files:
            sel_set = {str(Path(p).resolve()) for p in selected_files}
            files = [f for f in files if str(Path(f["file_path"]).resolve()) in sel_set]
        non_empty = [f for f in files if f["row_count"] > 0]
        if not non_empty:
            raise ValueError("لا توجد ملفات قياس غير فارغة للتنفيذ.")

        run_id = f"run-{uuid.uuid4().hex[:12]}"
        out_dir = (self.settings.processing_runs_dir / run_id).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)

        stage_defs = PIPELINE_A_STAGES if pipeline_id == PIPELINE_A_ID else PIPELINE_B_STAGES
        with self.db_manager.session() as db:
            run_orm = ProcessingRunORM(
                run_id=run_id,
                experiment_id=experiment_id,
                experiment_label=exp["name"],
                pipeline_id=pipeline_id,
                pipeline_version=str(normalized.get("revision", "1.0")),
                config_id=config_id,
                config_snapshot_json=json.dumps(normalized, ensure_ascii=False),
                input_files_json=json.dumps(non_empty, ensure_ascii=False),
                ground_truth_path=ground_truth_path,
                status="Pending",
                total_stages=len(stage_defs),
                completed_stages=0,
                output_dir=str(out_dir),
                started_by=started_by,
            )
            self.repo.create_run(db, run_orm)
            for st in stage_defs:
                self.repo.upsert_stage(
                    db,
                    ProcessingStageResultORM(
                        run_id=run_id,
                        stage_order=st["order"],
                        stage_id=st["id"],
                        stage_name=st["name"],
                        status="Pending",
                    ),
                )
            initial = self._run_to_dict(run_orm, self.repo.list_stages(db, run_id))

        self._launch_worker(run_id, non_empty, normalized, exp.get("bssid_tx_map") or {}, ground_truth_path, out_dir, pipeline_id)
        return initial

    def retry_run(self, run_id: str) -> Dict[str, Any]:
        with self.db_manager.session() as db:
            r = self.repo.get_run(db, run_id)
            if not r:
                raise KeyError(f"Run '{run_id}' not found")
            if r.status in ("Pending", "Running"):
                raise ValueError("المهمة قيد التشغيل حالياً.")
            cfg = json.loads(r.config_snapshot_json)
            files = json.loads(r.input_files_json)
            out_dir = Path(r.output_dir)
            pipeline_id = r.pipeline_id
            gt_path = r.ground_truth_path
            exp_id = r.experiment_id
            r.status = "Pending"
            r.error_message = None
            r.completed_stages = 0
            r.current_stage = None
            r.finished_at = None
            r.duration_seconds = None
            for st in self.repo.list_stages(db, run_id):
                st.status = "Pending"
                st.reason = ""
                st.started_at = None
                st.finished_at = None
                st.duration_seconds = None
            db.flush()
            snap = self._run_to_dict(r, self.repo.list_stages(db, run_id))

        exp = self.discovery.get_experiment(exp_id, tz=cfg.get("tz", "Etc/GMT-3"))
        bssid_map = (exp or {}).get("bssid_tx_map") or {}
        self._launch_worker(run_id, files, cfg, bssid_map, gt_path, out_dir, pipeline_id)
        return snap

    def cancel_run(self, run_id: str) -> Dict[str, Any]:
        ev = self._cancel_events.get(run_id)
        if ev:
            ev.set()
        with self.db_manager.session() as db:
            r = self.repo.get_run(db, run_id)
            if not r:
                raise KeyError(f"Run '{run_id}' not found")
            if r.status == "Pending":
                r.status = "Cancelled"
                r.finished_at = datetime.now(timezone.utc)
            return self._run_to_dict(r, self.repo.list_stages(db, run_id))

    def _launch_worker(
        self,
        run_id: str,
        files: List[Dict[str, Any]],
        cfg: Dict[str, Any],
        bssid_map: Dict[str, str],
        ground_truth_path: Optional[str],
        out_dir: Path,
        pipeline_id: str,
    ) -> None:
        cancel_ev = threading.Event()
        self._cancel_events[run_id] = cancel_ev
        file_paths = [Path(f["file_path"]) for f in files]
        gt = Path(ground_truth_path) if ground_truth_path else None

        def on_stage(ev: Dict[str, Any]) -> None:
            with self.db_manager.session() as db:
                self.repo.upsert_stage(
                    db,
                    ProcessingStageResultORM(
                        run_id=run_id,
                        stage_order=ev["stage_order"],
                        stage_id=ev["stage_id"],
                        stage_name=ev["stage_name"],
                        status=ev["status"],
                        reason=ev.get("reason", ""),
                        started_at=ev.get("started_at"),
                        finished_at=ev.get("finished_at"),
                        duration_seconds=ev.get("duration_seconds"),
                        metrics_json=json.dumps(json_safe(ev.get("metrics", {})), ensure_ascii=False),
                        artifacts_json=json.dumps(json_safe(ev.get("artifacts", {})), ensure_ascii=False),
                    ),
                )
                run_row = self.repo.get_run(db, run_id)
                if run_row:
                    run_row.current_stage = ev["stage_id"]
                    if ev["status"] in ("Completed", "Skipped"):
                        done_cnt = sum(
                            1 for s in self.repo.list_stages(db, run_id) if s.status in ("Completed", "Skipped")
                        )
                        run_row.completed_stages = done_cnt
                    run_payload = self._run_to_dict(run_row)
            self._broadcast_async("processing_stage_updated", {"run_id": run_id, **json_safe(ev)})
            if run_row:
                self._broadcast_async("processing_run_updated", run_payload)

        def worker() -> None:
            started_at = datetime.now(timezone.utc)
            with self.db_manager.session() as db:
                run_row = self.repo.get_run(db, run_id)
                if run_row:
                    run_row.status = "Running"
                    run_row.started_at = started_at
                    self._broadcast_async("processing_run_updated", self._run_to_dict(run_row))

            try:
                if pipeline_id == PIPELINE_A_ID:
                    executor = PipelineAExecutor(
                        run_id=run_id,
                        file_paths=file_paths,
                        config=cfg,
                        output_dir=out_dir,
                        bssid_tx_map=bssid_map,
                        ground_truth_path=gt,
                        cancel_event=cancel_ev,
                        on_stage_update=on_stage,
                    )
                else:
                    executor = PipelineBExecutor(
                        run_id=run_id,
                        file_paths=file_paths,
                        config=cfg,
                        output_dir=out_dir,
                        bssid_tx_map=bssid_map,
                        ground_truth_path=gt,
                        cancel_event=cancel_ev,
                        on_stage_update=on_stage,
                    )
                summary = executor.execute()
                finished_at = datetime.now(timezone.utc)
                dur = (finished_at - started_at).total_seconds()
                with self.db_manager.session() as db:
                    run_row = self.repo.get_run(db, run_id)
                    if run_row:
                        run_row.status = "Completed"
                        run_row.finished_at = finished_at
                        run_row.duration_seconds = dur
                        run_row.summary_json = json.dumps(json_safe(summary), ensure_ascii=False)
                        snap = self._run_to_dict(run_row, self.repo.list_stages(db, run_id))
                self._broadcast_async("processing_run_updated", snap)
            except InterruptedError as exc:
                finished_at = datetime.now(timezone.utc)
                with self.db_manager.session() as db:
                    run_row = self.repo.get_run(db, run_id)
                    if run_row:
                        run_row.status = "Cancelled"
                        run_row.error_message = str(exc)
                        run_row.finished_at = finished_at
                        run_row.duration_seconds = (finished_at - started_at).total_seconds()
                        snap = self._run_to_dict(run_row, self.repo.list_stages(db, run_id))
                self._broadcast_async("processing_run_updated", snap)
            except Exception as exc:
                logger.exception("Processing run %s failed: %s", run_id, exc)
                finished_at = datetime.now(timezone.utc)
                with self.db_manager.session() as db:
                    run_row = self.repo.get_run(db, run_id)
                    if run_row:
                        run_row.status = "Failed"
                        run_row.error_message = str(exc)
                        run_row.finished_at = finished_at
                        run_row.duration_seconds = (finished_at - started_at).total_seconds()
                        snap = self._run_to_dict(run_row, self.repo.list_stages(db, run_id))
                self._broadcast_async("processing_run_updated", snap)
            finally:
                self._cancel_events.pop(run_id, None)

        self._executor.submit(worker)

    # ---- Stage Results, Interactive Heatmaps, Media & Exports ----
    def get_stage_result(self, run_id: str, stage_id: str) -> Dict[str, Any]:
        with self.db_manager.session() as db:
            run_row = self.repo.get_run(db, run_id)
            if not run_row:
                raise KeyError(f"Run '{run_id}' not found")
            st = self.repo.get_stage(db, run_id, stage_id)
            if not st:
                raise KeyError(f"Stage '{stage_id}' not found in run '{run_id}'")
            out_dir = Path(run_row.output_dir)
            payload = load_stage_json(out_dir, stage_id) or {}
            return {
                "run_id": run_id,
                "stage_order": st.stage_order,
                "stage_id": st.stage_id,
                "stage_name": st.stage_name,
                "status": st.status,
                "reason": st.reason,
                "duration_seconds": st.duration_seconds,
                "metrics": json.loads(st.metrics_json or "{}"),
                "artifacts": json.loads(st.artifacts_json or "{}"),
                "data": payload,
            }

    def get_heatmap_frame(self, run_id: str, method: str, frame_index: int) -> Dict[str, Any]:
        run_info = self.get_run(run_id)
        out_dir = Path(self.settings.processing_runs_dir / run_id).resolve()
        if run_info["pipeline_id"] == PIPELINE_A_ID:
            npz_path = out_dir / "v5_arrays.npz"
            if not npz_path.is_file():
                raise FileNotFoundError("بيانات الخرائط الحرارية غير متاحة لهذا التشغيل.")
            with np.load(npz_path) as data:
                Z = data["Z"]
                thr = data["thr"]
                Wm = data["Wm"]
                xs = data["xs"]
                ys = data["ys"]
                times = data["times"]
                if frame_index < 0 or frame_index >= len(times):
                    raise IndexError("frame_index خارج النطاق")
                ev = np.clip(Z[frame_index] - thr, 0, 6)
                den = Wm.sum(0) + 0.15 * Wm.sum(0).max()
                h = (ev @ Wm / den).reshape(len(ys), len(xs))
                return {
                    "frame_index": frame_index,
                    "xs": xs.tolist(),
                    "ys": ys.tolist(),
                    "values": json_safe(h),
                    "vmax": max(float(h.max()), 1.0),
                    "max_val": float(h.max()),
                }

        # Pipeline B
        m_name = "Original" if method.lower() == "original" else "Improved"
        npz_path = out_dir / f"heatmap_{m_name}.npz"
        if not npz_path.is_file():
            raise FileNotFoundError(f"خرائط {m_name} غير متاحة لهذا التشغيل.")
        den_reg = float(run_info["config_snapshot"].get("den_reg", 0.6))
        with np.load(npz_path, allow_pickle=False) as data:
            W = data["W"]
            ev = data["ev"]
            va = data["va"]
            xs = data["xs"]
            ys = data["ys"]
            times = data["times"]
            periods = data["periods"]
            if frame_index < 0 or frame_index >= len(times):
                raise IndexError("frame_index خارج النطاق")
            if m_name == "Original":
                h = heat_from(ev[frame_index], va[frame_index], W, (len(ys), len(xs)), den_reg)
            else:
                rel = data["rel"][frame_index]
                h = proposed_heat(W, ev[frame_index], va[frame_index], rel, (len(ys), len(xs)), den_reg)
            return {
                "frame_index": frame_index,
                "method": m_name,
                "timestamp": str(times[frame_index]),
                "period": str(periods[frame_index]),
                "xs": xs.tolist(),
                "ys": ys.tolist(),
                "values": json_safe(h),
                "max_val": float(h.max()),
            }

    def resolve_media_path(self, run_id: str, rel_path: str) -> Path:
        base = self._resolve_run_dir(run_id, require_exists=True)
        raw_rel = (rel_path or "").strip()
        if not raw_rel or "\x00" in raw_rel or Path(raw_rel).is_absolute():
            raise PermissionError("Invalid media path")
        cand = (base / raw_rel).resolve()
        if cand == base or not cand.is_relative_to(base):
            raise PermissionError("Invalid media path")
        if not cand.is_file():
            raise FileNotFoundError("Media file not found")
        return cand

    def build_export_bundle(self, run_id: str, fmt: str = "bundle") -> tuple[bytes, str, str]:
        if fmt not in ("bundle", "json", "report"):
            raise ValueError(f"Unsupported export format '{fmt}'")
        out_dir = self._resolve_run_dir(run_id, require_exists=True)
        run_detail = self.get_run(run_id)

        if fmt == "json":
            stages_full = {}
            for st in run_detail["stages"]:
                if st["status"] == "Completed":
                    stages_full[st["stage_id"]] = load_stage_json(out_dir, st["stage_id"])
            full = {
                "traceability": {
                    "run_id": run_id,
                    "experiment_id": run_detail["experiment_id"],
                    "pipeline_id": run_detail["pipeline_id"],
                    "pipeline_version": run_detail["pipeline_version"],
                    "software_version": self.settings.version,
                    "executed_at": run_detail["started_at"],
                    "input_files": run_detail["input_files"],
                    "config_snapshot": run_detail["config_snapshot"],
                },
                "run": run_detail,
                "stages_data": stages_full,
            }
            return json.dumps(json_safe(full), ensure_ascii=False, indent=2).encode("utf-8"), f"{run_id}_results.json", "application/json"

        if fmt == "report":
            lines = [
                f"# Processing Report: {run_detail['experiment_label']} ({run_id})",
                "",
                f"- **Pipeline:** `{run_detail['pipeline_id']}` (rev `{run_detail['pipeline_version']}`)",
                f"- **Status:** {run_detail['status']} | **Duration:** {run_detail.get('duration_seconds')}s",
                f"- **Started:** {run_detail.get('started_at')} | **Finished:** {run_detail.get('finished_at')}",
                f"- **Input Files:** {len(run_detail['input_files'])}",
                "",
                "## Input Files Traceability",
            ]
            for f in run_detail["input_files"]:
                lines.append(f"- `{f['filename']}` ({f.get('row_count')} rows, sha256=`{f.get('sha256','')[:16]}...`)")
            lines.extend(["", "## Stages Execution"])
            for st in run_detail["stages"]:
                lines.append(f"### {st['stage_order']}. {st['stage_name']} (`{st['stage_id']}`) — **{st['status']}**")
                if st.get("reason"):
                    lines.append(f"- Reason: {st['reason']}")
                if st.get("metrics"):
                    lines.append(f"- Metrics: `{json.dumps(st['metrics'], ensure_ascii=False)}`")
            lines.extend(["", "## Effective Configuration Snapshot", "```json", json.dumps(run_detail["config_snapshot"], ensure_ascii=False, indent=2), "```"])
            return "\n".join(lines).encode("utf-8"), f"{run_id}_report.md", "text/markdown; charset=utf-8"

        # Default: ZIP bundle of all CSVs, PNGs, JSONs, and traceability manifest
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            manifest = {
                "run_id": run_id,
                "experiment_id": run_detail["experiment_id"],
                "pipeline_id": run_detail["pipeline_id"],
                "config_snapshot": run_detail["config_snapshot"],
                "input_files": run_detail["input_files"],
                "stages": run_detail["stages"],
            }
            zf.writestr("manifest.json", json.dumps(json_safe(manifest), ensure_ascii=False, indent=2))
            if out_dir.exists():
                for p in out_dir.rglob("*"):
                    if p.is_file() and p.suffix.lower() in (".csv", ".png", ".gif", ".json"):
                        zf.write(p, arcname=p.relative_to(out_dir).as_posix())
        return buf.getvalue(), f"{run_id}_bundle.zip", "application/zip"
