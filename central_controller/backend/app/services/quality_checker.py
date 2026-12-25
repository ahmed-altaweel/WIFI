"""Standalone read-only post-recording & dataset quality analyzer.

Strictly read-only: never modifies measurement CSV files, discovery.py, or data_loader.py.
Uses vectorized pandas/numpy operations and column projection (usecols) so large datasets
can be analyzed off the asyncio event loop without stalling heartbeats or WebSockets.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from sqlalchemy import select

from app.core.config import Settings
from app.database.connection import DatabaseManager
from app.database.models_orm import TransmitterMappingORM
from app.database.repositories.session_repo import SessionRepository
from app.database.repositories.upload_repo import UploadRepository
from app.services.storage_manager import StorageManager

MIN_VALID_LINKS_PIPELINE_B = 18
_CANON_RX_TX_RE = re.compile(r"^(rx|tx)[-_ ]?(\d+)$", re.IGNORECASE)

_CANDIDATE_USECOLS = {
    "Scan_Start",
    "Timestamp",
    "time",
    "Receiver",
    "Receiver_ID",
    "rx",
    "Transmitter",
    "Transmitter_ID",
    "tx",
    "BSSID",
    "RSSI_dBm",
    "Status",
    "Session_ID",
}


def _canonical_id(raw_id: Any) -> str:
    s = str(raw_id or "").strip()
    if not s:
        return ""
    m = _CANON_RX_TX_RE.match(s)
    if m:
        return f"{m.group(1).upper()}{m.group(2)}"
    return s


def _canonicalize_series(series: pd.Series) -> pd.Series:
    if series.empty:
        return pd.Series([], index=series.index, dtype="object")
    s = series.where(series.notna(), "").astype(str).str.strip()
    uniques = s.unique()
    mapping = {u: _canonical_id(u) for u in uniques}
    return s.map(mapping)


def _validate_experiment_id(experiment_id: str) -> str:
    raw = str(experiment_id or "").strip()
    if not raw or "/" in raw or "\\" in raw or ".." in raw or "\x00" in raw:
        raise ValueError("معرّف التجربة غير صالح.")
    return raw


def _validate_timezone(tz: str) -> str:
    tz_clean = str(tz or "Etc/GMT-3").strip()
    try:
        ZoneInfo(tz_clean)
    except Exception as exc:
        raise ValueError(f"المنطقة الزمنية غير صالحة: {tz_clean}") from exc
    return tz_clean


def _filter_allowed_paths(
    discovered_paths: List[Path],
    file_paths: Optional[Sequence[str]],
) -> List[Path]:
    if file_paths is None:
        return discovered_paths
    allowed_map = {str(p.resolve()): p.resolve() for p in discovered_paths}
    selected: List[Path] = []
    seen_sel: set[str] = set()
    for raw_fp in file_paths:
        fp_str = str(raw_fp or "").strip()
        if not fp_str or "\x00" in fp_str:
            raise ValueError("مسار الملف المحدد غير صالح.")
        resolved = str(Path(fp_str).resolve())
        if resolved not in allowed_map:
            raise ValueError("أحد مسارات الملفات المحددة لا ينتمي إلى هذه التجربة.")
        if resolved not in seen_sel:
            seen_sel.add(resolved)
            selected.append(allowed_map[resolved])
    if not selected:
        raise ValueError("يرجى اختيار ملف قياس واحد على الأقل.")
    return selected


def _parse_timestamps_vectorized(raw_series: pd.Series, tz: str = "Etc/GMT-3") -> pd.Series:
    if raw_series.empty:
        return pd.Series([], index=raw_series.index, dtype="datetime64[ns, UTC]")
    num = pd.to_numeric(raw_series, errors="coerce")
    if len(num) > 0 and num.notna().mean() > 0.9:
        med = float(num.median())
        sec = num / (1000.0 if med > 1e11 else 1.0)
        return pd.to_datetime(sec, unit="s", utc=True, errors="coerce")
    dt = pd.to_datetime(raw_series, format="mixed", errors="coerce")
    if pd.api.types.is_datetime64_any_dtype(dt):
        if dt.dt.tz is None:
            dt = dt.dt.tz_localize(tz, ambiguous="NaT", nonexistent="NaT")
        return dt.dt.tz_convert("UTC")
    return pd.to_datetime(
        dt.map(lambda x: x.tz_localize(tz) if pd.notna(x) and getattr(x, "tzinfo", None) is None else x),
        utc=True,
        errors="coerce",
    )


class QualityCheckerService:
    """Read-only CSV quality checker for completed recording sessions and experiments."""

    def __init__(
        self,
        db_manager: DatabaseManager,
        settings: Settings,
        storage_manager: StorageManager,
    ):
        self.db_manager = db_manager
        self.settings = settings
        self.storage_manager = storage_manager
        self.session_repo = SessionRepository()
        self.upload_repo = UploadRepository()

    def _load_bssid_tx_map(self, session_id: Optional[str] = None) -> Tuple[Dict[str, str], Optional[Dict[str, Any]]]:
        bssid_map: Dict[str, str] = {}
        sess_info: Optional[Dict[str, Any]] = None
        with self.db_manager.session() as db:
            if session_id:
                sess = self.session_repo.get_session(db, session_id)
                if sess:
                    selected_receivers = json.loads(sess.selected_receivers_json or "[]")
                    net_sel = json.loads(sess.network_selections_json or "{}")
                    for dev_list in net_sel.values():
                        for item in dev_list or []:
                            b = str(item.get("bssid") or "").strip().lower()
                            tx = str(item.get("transmitter_id") or "").strip()
                            if b and tx and b not in bssid_map:
                                bssid_map[b] = _canonical_id(tx)
                    recs = self.session_repo.list_recordings_for_session(db, session_id)
                    uploads = [u for u in self.upload_repo.list_all(db, session_id=session_id)]
                    sess_info = {
                        "session_id": sess.session_id,
                        "name": sess.name,
                        "status": sess.status,
                        "selected_receivers": selected_receivers,
                        "recordings": [
                            {"recording_id": r.recording_id, "device_id": r.device_id, "status": r.status}
                            for r in recs
                        ],
                        "uploads": [
                            {
                                "upload_id": u.upload_id,
                                "device_id": u.device_id,
                                "filename": u.filename,
                                "format": u.format,
                                "status": u.status,
                                "destination_path": u.destination_path,
                            }
                            for u in uploads
                        ],
                    }

            for m in db.scalars(select(TransmitterMappingORM)).all():
                b = (m.bssid or "").strip().lower()
                tx = (m.transmitter_id or "").strip()
                if b and tx and b not in bssid_map:
                    bssid_map[b] = _canonical_id(tx)

        return bssid_map, sess_info

    def _discover_experiment_files_readonly(self, experiment_id: str) -> Tuple[List[Path], Dict[str, str], Optional[str]]:
        """Locate CSV files for an experiment without altering discovery.py or any files."""
        safe_id = _validate_experiment_id(experiment_id)
        bssid_map, sess_info = self._load_bssid_tx_map(session_id=safe_id)
        if sess_info:
            csv_paths: List[Path] = []
            seen: set[str] = set()
            for u in sess_info["uploads"]:
                if u["status"] == "Completed" and u["destination_path"] and u["format"].upper() == "CSV":
                    p = Path(u["destination_path"]).resolve()
                    if p.is_file() and str(p) not in seen:
                        seen.add(str(p))
                        csv_paths.append(p)
            return csv_paths, bssid_map, sess_info["name"]

        # Uploaded dataset folder check
        datasets_root = (self.settings.data_dir / "datasets").resolve()
        if safe_id.startswith("uploaded-"):
            ds_dir = (datasets_root / safe_id).resolve()
            if ds_dir.is_relative_to(datasets_root) and ds_dir.is_dir():
                manifest_path = ds_dir / "dataset_manifest.json"
                label = safe_id
                if manifest_path.is_file():
                    try:
                        label = json.loads(manifest_path.read_text(encoding="utf-8")).get("name") or safe_id
                    except Exception:
                        pass
                return sorted(p.resolve() for p in ds_dir.glob("*.csv") if p.is_file()), bssid_map, label

        # Fallback: scan storage root and datasets for standalone/session CSVs matching experiment_id
        csv_paths = []
        seen = set()
        search_roots = [self.storage_manager.get_default_root(), datasets_root]
        for root in search_roots:
            if not root.exists():
                continue
            for p in sorted(root.rglob("*.csv")):
                rp = str(p.resolve())
                if rp in seen:
                    continue
                if safe_id == f"standalone-{p.stem}":
                    seen.add(rp)
                    csv_paths.append(p.resolve())
                    continue
                try:
                    head = pd.read_csv(p, nrows=5)
                except Exception:
                    continue
                if "Session_ID" in head.columns:
                    sids = {str(x).strip() for x in head["Session_ID"].dropna() if str(x).strip()}
                    if safe_id in sids:
                        seen.add(rp)
                        csv_paths.append(p.resolve())
        if csv_paths:
            return csv_paths, bssid_map, safe_id
        raise KeyError(f"Experiment '{safe_id}' not found")

    def check_session_quality(
        self,
        session_id: str,
        *,
        target_pipeline: Optional[str] = None,
        tz: str = "Etc/GMT-3",
        file_paths: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        safe_id = _validate_experiment_id(session_id)
        tz_clean = _validate_timezone(tz)
        bssid_map, sess_info = self._load_bssid_tx_map(session_id=safe_id)
        if not sess_info:
            raise KeyError(f"Session '{safe_id}' not found")

        csv_paths: List[Path] = []
        seen: set[str] = set()
        pending_uploads = 0
        failed_uploads = 0
        completed_csv_devices: set[str] = set()

        for u in sess_info["uploads"]:
            if u["format"].upper() != "CSV":
                continue
            if u["status"] == "Completed" and u["destination_path"]:
                p = Path(u["destination_path"]).resolve()
                if p.is_file() and str(p) not in seen:
                    seen.add(str(p))
                    csv_paths.append(p)
                    completed_csv_devices.add(_canonical_id(u["device_id"]))
            elif u["status"] in ("Pending", "Uploading"):
                pending_uploads += 1
            elif u["status"] == "Failed":
                failed_uploads += 1

        # Fallback: inspect storage_root for any CSV belonging to this session_id if upload record didn't exist
        storage_root = self.storage_manager.get_default_root()
        if not csv_paths and storage_root.exists():
            for p in sorted(storage_root.rglob("*.csv")):
                rp = str(p.resolve())
                if rp in seen:
                    continue
                try:
                    head = pd.read_csv(p, nrows=5)
                except Exception:
                    continue
                if "Session_ID" in head.columns:
                    sids = {str(x).strip() for x in head["Session_ID"].dropna() if str(x).strip()}
                    if safe_id in sids:
                        seen.add(rp)
                        csv_paths.append(p.resolve())

        filtered_paths = _filter_allowed_paths(csv_paths, file_paths)
        expected_receivers = [_canonical_id(r) for r in (sess_info["selected_receivers"] or []) if _canonical_id(r)]
        return self.analyze_csv_files(
            filtered_paths,
            scope_type="session",
            scope_id=safe_id,
            scope_label=sess_info["name"],
            bssid_tx_map=bssid_map,
            expected_receivers=expected_receivers,
            pending_csv_uploads=pending_uploads,
            failed_csv_uploads=failed_uploads,
            target_pipeline=target_pipeline,
            tz=tz_clean,
        )

    def check_experiment_quality(
        self,
        experiment_id: str,
        *,
        target_pipeline: Optional[str] = None,
        tz: str = "Etc/GMT-3",
        file_paths: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        safe_id = _validate_experiment_id(experiment_id)
        tz_clean = _validate_timezone(tz)
        _, sess_info = self._load_bssid_tx_map(session_id=safe_id)
        if sess_info:
            return self.check_session_quality(
                safe_id,
                target_pipeline=target_pipeline,
                tz=tz_clean,
                file_paths=file_paths,
            )
        csv_paths, bssid_map, label = self._discover_experiment_files_readonly(safe_id)
        filtered_paths = _filter_allowed_paths(csv_paths, file_paths)
        return self.analyze_csv_files(
            filtered_paths,
            scope_type="experiment",
            scope_id=safe_id,
            scope_label=label or safe_id,
            bssid_tx_map=bssid_map,
            expected_receivers=[],
            target_pipeline=target_pipeline,
            tz=tz_clean,
        )

    def analyze_csv_files(
        self,
        file_paths: List[Path],
        *,
        scope_type: str = "dataset",
        scope_id: str = "",
        scope_label: str = "",
        bssid_tx_map: Optional[Dict[str, str]] = None,
        expected_receivers: Optional[List[str]] = None,
        pending_csv_uploads: int = 0,
        failed_csv_uploads: int = 0,
        target_pipeline: Optional[str] = None,
        tz: str = "Etc/GMT-3",
    ) -> Dict[str, Any]:
        tz_clean = _validate_timezone(tz)
        bssid_map = {k.strip().lower(): _canonical_id(v) for k, v in (bssid_tx_map or {}).items() if k and v}
        expected_rx = sorted({_canonical_id(r) for r in (expected_receivers or []) if _canonical_id(r)})

        frames: List[pd.DataFrame] = []
        file_errors: List[Dict[str, str]] = []
        unmapped_bssids: set[str] = set()

        for p in file_paths:
            if not p.is_file():
                file_errors.append({"filename": p.name, "error": "الملف غير موجود على القرص."})
                continue
            try:
                header_cols = list(pd.read_csv(p, nrows=0).columns)
                usecols = [c for c in header_cols if c in _CANDIDATE_USECOLS]
                if not usecols:
                    file_errors.append({"filename": p.name, "error": "لا يحتوي الملف على أعمدة قياس معروفة."})
                    continue
                df_part = pd.read_csv(p, usecols=usecols)
            except Exception as exc:
                file_errors.append({"filename": p.name, "error": f"تعذر قراءة الملف: {exc}"})
                continue

            if df_part.empty:
                continue

            cols = set(df_part.columns)
            time_col = next((c for c in ("Scan_Start", "Timestamp", "time") if c in cols), None)
            rx_col = next((c for c in ("Receiver", "Receiver_ID", "rx") if c in cols), None)
            tx_col = next((c for c in ("Transmitter", "Transmitter_ID", "tx") if c in cols), None)

            ts_series = (
                _parse_timestamps_vectorized(df_part[time_col], tz=tz_clean)
                if time_col
                else pd.Series(pd.NaT, index=df_part.index, dtype="datetime64[ns, UTC]")
            )
            rx_series = (
                _canonicalize_series(df_part[rx_col])
                if rx_col
                else pd.Series("", index=df_part.index, dtype="object")
            )
            if tx_col:
                tx_series = _canonicalize_series(df_part[tx_col])
            else:
                tx_series = pd.Series("", index=df_part.index, dtype="object")

            if "BSSID" in cols:
                bssid_norm = df_part["BSSID"].where(df_part["BSSID"].notna(), "").astype(str).str.strip().str.lower()
                missing_tx_mask = tx_series == ""
                if missing_tx_mask.any():
                    mapped = bssid_norm.loc[missing_tx_mask].map(bssid_map)
                    hit = mapped.notna() & (mapped != "")
                    if hit.any():
                        tx_series.loc[mapped.index[hit]] = mapped[hit]
                    still_unmapped = bssid_norm.loc[missing_tx_mask][~hit]
                    unmapped_vals = still_unmapped[still_unmapped != ""].unique().tolist()
                    if unmapped_vals:
                        unmapped_bssids.update(unmapped_vals)
                        tx_series.loc[still_unmapped.index] = still_unmapped.where(still_unmapped != "", "")

            rssi_series = (
                pd.to_numeric(df_part["RSSI_dBm"], errors="coerce").replace([np.inf, -np.inf], np.nan)
                if "RSSI_dBm" in cols
                else pd.Series(np.nan, index=df_part.index, dtype="float64")
            )
            status_series = (
                df_part["Status"].where(df_part["Status"].notna(), "").astype(str).str.strip()
                if "Status" in cols
                else pd.Series("", index=df_part.index, dtype="object")
            )

            frames.append(
                pd.DataFrame(
                    {
                        "_ts": ts_series,
                        "_rx": rx_series,
                        "_tx": tx_series,
                        "_rssi": rssi_series,
                        "_status": status_series,
                    }
                )
            )

        if not frames:
            causes: List[str] = []
            if pending_csv_uploads > 0:
                causes.append(f"لا يزال هناك {pending_csv_uploads} ملف CSV قيد الرفع من أجهزة الاستقبال.")
            if failed_csv_uploads > 0:
                causes.append(f"فشل رفع {failed_csv_uploads} ملف CSV من أجهزة الاستقبال.")
            if file_errors:
                causes.append("تعذر تحليل ملفات القياس: " + "؛ ".join(f"{e['filename']}: {e['error']}" for e in file_errors))
            if not causes:
                causes.append("لا توجد أي صفوف قياس صالحة في ملفات CSV المكتملة لهذه الجلسة/التجربة.")
            return {
                "scope_type": scope_type,
                "scope_id": scope_id,
                "scope_label": scope_label,
                "target_pipeline": target_pipeline,
                "recommendation_code": "re_record",
                "recommendation_label": "أعد التسجيل",
                "badge_variant": "danger",
                "summary_ar": "لا تتوفر بيانات قياس كافية لإجراء المعالجة.",
                "causes": causes,
                "warnings": [],
                "metrics": {
                    "file_count": len(file_paths),
                    "total_rows": 0,
                    "valid_rows": 0,
                    "missing_rows": 0,
                    "missing_rate_pct": 100.0,
                    "repeat_pairs": 0,
                    "total_pairs": 0,
                    "repeat_ratio_pct": 0.0,
                    "max_stuck_seconds": 0.0,
                    "max_stuck_count": 0,
                    "stuck_links_count": 0,
                    "weak_links_count": 0,
                    "unstable_links_count": 0,
                    "weak_or_unstable_count": 0,
                    "total_links_observed": 0,
                    "valid_links_count": 0,
                    "min_valid_links_threshold": MIN_VALID_LINKS_PIPELINE_B,
                    "pipeline_a_ready": False,
                    "pipeline_b_ready": False,
                    "duration_seconds": 0.0,
                    "max_gap_seconds": 0.0,
                    "receivers_observed": [],
                    "transmitters_observed": [],
                    "expected_receivers": expected_rx,
                    "missing_receivers": expected_rx,
                    "unmapped_bssids": sorted(unmapped_bssids),
                    "pending_csv_uploads": pending_csv_uploads,
                    "failed_csv_uploads": failed_csv_uploads,
                },
                "links": [],
                "file_errors": file_errors,
            }

        df = pd.concat(frames, ignore_index=True)
        total_rows = int(len(df))

        status_lower = df["_status"].str.lower()
        has_status = (df["_status"] != "").any()
        explicit_missing_status = (
            status_lower.isin(["missing", "error", "failed", "na", "none", "not_detected", "lost"])
            if has_status
            else pd.Series(False, index=df.index)
        )
        plausible_rssi = df["_rssi"].notna() & df["_rssi"].between(-120.0, 0.0) & (~explicit_missing_status)

        valid_rows = int(plausible_rssi.sum())
        missing_rows = total_rows - valid_rows
        missing_rate_pct = round((missing_rows / total_rows) * 100.0, 2) if total_rows > 0 else 100.0

        valid_ts = df.loc[df["_ts"].notna(), "_ts"]
        duration_seconds = round(float((valid_ts.max() - valid_ts.min()).total_seconds()), 2) if len(valid_ts) >= 2 else 0.0

        # Global inter-scan max gap across unique sorted timestamps
        if len(valid_ts) >= 2:
            ts_sorted_unique = valid_ts.drop_duplicates().sort_values()
            global_gaps = ts_sorted_unique.diff().dt.total_seconds().dropna()
            max_gap_seconds = round(float(global_gaps.max()), 2) if not global_gaps.empty else 0.0
        else:
            max_gap_seconds = 0.0

        receivers_observed = sorted({r for r in df["_rx"].unique().tolist() if r})
        transmitters_observed = sorted({t for t in df["_tx"].unique().tolist() if t})
        missing_receivers = sorted(set(expected_rx) - set(receivers_observed))

        # Vectorized per-link analysis on rows with identified RX and TX
        link_df = df.loc[(df["_rx"] != "") & (df["_tx"] != "")].copy()
        link_df["_valid"] = plausible_rssi.loc[link_df.index]
        link_df["_eff_rssi"] = link_df["_rssi"].where(link_df["_valid"], np.nan)

        # Sort once by (_rx, _tx, _ts) for fully vectorized lag and streak metrics
        link_df = link_df.sort_values(["_rx", "_tx", "_ts"], kind="mergesort")

        # Per-link basic counts & stats (vectorized groupby)
        grp = link_df.groupby(["_rx", "_tx"], sort=True)
        basic_rows = grp.agg(
            total_rows=("_valid", "size"),
            valid_count=("_valid", "sum"),
            mean_rssi=("_eff_rssi", "mean"),
            std_rssi=("_eff_rssi", "std"),
            min_rssi=("_eff_rssi", "min"),
            max_rssi=("_eff_rssi", "max"),
        )

        # Vectorized sequential diffs & stuck streaks on valid RSSI rows
        vdf = link_df.loc[link_df["_valid"] & link_df["_ts"].notna(), ["_rx", "_tx", "_ts", "_eff_rssi"]].copy()
        if not vdf.empty:
            same_link = (vdf["_rx"] == vdf["_rx"].shift(1)) & (vdf["_tx"] == vdf["_tx"].shift(1))
            rssi_diff = vdf["_eff_rssi"].diff()
            ts_diff = vdf["_ts"].diff().dt.total_seconds()
            is_valid_pair = same_link & rssi_diff.notna()
            is_repeat_pair = is_valid_pair & (rssi_diff == 0.0)
            is_change_pair = is_valid_pair & (rssi_diff != 0.0)

            vdf["_pair"] = is_valid_pair.astype(np.int64)
            vdf["_repeat"] = is_repeat_pair.astype(np.int64)
            vdf["_change"] = is_change_pair.astype(np.int64)
            vdf["_gap_s"] = ts_diff.where(same_link, np.nan)

            # Vectorized run-length encoding for consecutive identical RSSI values per link
            run_break = (~same_link) | (rssi_diff != 0.0) | rssi_diff.isna()
            vdf["_run_id"] = run_break.cumsum()

            pair_stats = vdf.groupby(["_rx", "_tx"], sort=False).agg(
                pairs=("_pair", "sum"),
                repeats=("_repeat", "sum"),
                changes=("_change", "sum"),
                max_gap_s=("_gap_s", "max"),
                t_min=("_ts", "min"),
                t_max=("_ts", "max"),
            )
            pair_stats["duration_s"] = (pair_stats["t_max"] - pair_stats["t_min"]).dt.total_seconds().clip(lower=0.0)

            run_stats = (
                vdf.groupby(["_rx", "_tx", "_run_id"], sort=False)
                .agg(run_len=("_eff_rssi", "size"), run_t0=("_ts", "min"), run_t1=("_ts", "max"))
                .reset_index()
            )
            run_stats["run_sec"] = (run_stats["run_t1"] - run_stats["run_t0"]).dt.total_seconds().clip(lower=0.0)
            stuck_stats = run_stats.groupby(["_rx", "_tx"], sort=False).agg(
                max_stuck_count=("run_len", "max"),
                max_stuck_seconds=("run_sec", "max"),
            )
        else:
            pair_stats = pd.DataFrame(columns=["pairs", "repeats", "changes", "max_gap_s", "duration_s"])
            stuck_stats = pd.DataFrame(columns=["max_stuck_count", "max_stuck_seconds"])

        merged = basic_rows.join(pair_stats, how="left").join(stuck_stats, how="left")
        merged["pairs"] = merged["pairs"].fillna(0).astype(int)
        merged["repeats"] = merged["repeats"].fillna(0).astype(int)
        merged["changes"] = merged["changes"].fillna(0).astype(int)
        merged["max_stuck_count"] = merged["max_stuck_count"].fillna(0).astype(int)
        merged["max_stuck_seconds"] = merged["max_stuck_seconds"].fillna(0.0).astype(float)
        merged["duration_s"] = merged["duration_s"].fillna(0.0).astype(float)
        merged["max_gap_s"] = merged["max_gap_s"].fillna(0.0).astype(float)

        merged["missing_count"] = merged["total_rows"] - merged["valid_count"]
        merged["missing_pct"] = (merged["missing_count"] * 100.0 / merged["total_rows"].clip(lower=1)).round(2)
        merged["repeat_pct"] = np.where(
            merged["pairs"] > 0,
            (merged["repeats"] * 100.0 / merged["pairs"]).round(2),
            0.0,
        )
        merged["update_hz"] = np.where(
            merged["duration_s"] > 0,
            (merged["changes"] / merged["duration_s"]).round(3),
            0.0,
        )

        # Vectorized link health classification
        is_stuck = (merged["pairs"] >= 5) & ((merged["repeat_pct"] >= 50.0) | (merged["max_stuck_seconds"] >= 15.0))
        is_weak = (
            (merged["valid_count"] < 5)
            | (merged["mean_rssi"].isna())
            | (merged["mean_rssi"] < -85.0)
            | (merged["missing_pct"] > 40.0)
        )
        is_unstable = (merged["std_rssi"].fillna(0.0) > 8.0) | (merged["max_gap_s"] > 10.0) | is_stuck
        is_valid_link = (
            (merged["valid_count"] >= 3)
            & (merged["mean_rssi"].notna())
            & (merged["mean_rssi"] >= -95.0)
            & (~((merged["pairs"] >= 5) & (merged["repeat_pct"] >= 80.0)))
        )

        merged["is_stuck"] = is_stuck
        merged["is_weak"] = is_weak
        merged["is_unstable"] = is_unstable
        merged["is_valid_link"] = is_valid_link

        total_links_observed = int(len(merged))
        valid_links_count = int(is_valid_link.sum())
        stuck_links_count = int(is_stuck.sum())
        weak_links_count = int(is_weak.sum())
        unstable_links_count = int(is_unstable.sum())
        weak_or_unstable_count = int((is_weak | is_unstable).sum())

        total_pairs = int(merged["pairs"].sum())
        total_repeats = int(merged["repeats"].sum())
        repeat_ratio_pct = round((total_repeats / total_pairs) * 100.0, 2) if total_pairs > 0 else 0.0
        max_stuck_seconds = round(float(merged["max_stuck_seconds"].max()), 2) if total_links_observed > 0 else 0.0
        max_stuck_count = int(merged["max_stuck_count"].max()) if total_links_observed > 0 else 0

        # Build concise per-link diagnostics table (sorted by worst health first)
        merged["_sort_priority"] = (
            (~merged["is_valid_link"]).astype(int) * 4
            + merged["is_stuck"].astype(int) * 2
            + (merged["is_weak"] | merged["is_unstable"]).astype(int)
        )
        merged_sorted = merged.sort_values(["_sort_priority", "missing_pct", "repeat_pct"], ascending=[False, False, False])

        links_table: List[Dict[str, Any]] = []
        for (rx_id, tx_id), row in merged_sorted.iterrows():
            issues_ar: List[str] = []
            if row["is_stuck"]:
                issues_ar.append("قيم عالقة")
            if row["is_weak"]:
                issues_ar.append("ضعيف")
            if row["is_unstable"] and not row["is_stuck"]:
                issues_ar.append("غير مستقر")
            status_ar = " / ".join(issues_ar) if issues_ar else "صالح"
            links_table.append(
                {
                    "link": f"{rx_id}-{tx_id}",
                    "receiver": str(rx_id),
                    "transmitter": str(tx_id),
                    "total_rows": int(row["total_rows"]),
                    "valid_count": int(row["valid_count"]),
                    "missing_pct": float(row["missing_pct"]),
                    "repeat_pct": float(row["repeat_pct"]),
                    "max_stuck_seconds": round(float(row["max_stuck_seconds"]), 2),
                    "mean_rssi_dbm": None if pd.isna(row["mean_rssi"]) else round(float(row["mean_rssi"]), 2),
                    "std_rssi_db": None if pd.isna(row["std_rssi"]) else round(float(row["std_rssi"]), 2),
                    "update_hz": float(row["update_hz"]),
                    "valid_for_processing": bool(row["is_valid_link"]),
                    "status_label": status_ar,
                }
            )

        # Evaluate critical failures vs borderline warnings (Safeguard #1)
        critical_causes: List[str] = []
        warning_causes: List[str] = []

        if valid_rows < 10:
            critical_causes.append(f"عدد القراءات الصالحة ({valid_rows}) أقل من الحد الأدنى التشغيلي (10 قراءات).")
        if valid_links_count == 0:
            critical_causes.append("لم يتم رصد أي رابط صالح (RX-TX) يحتوي على قراءات RSSI كافية.")
        if missing_rate_pct >= 30.0:
            critical_causes.append(
                f"نسبة القراءات المفقودة مرتفعة جداً ({missing_rate_pct}% >= 30%)."
            )
        elif missing_rate_pct >= 10.0:
            warning_causes.append(
                f"نسبة القراءات المفقودة متوسطة ({missing_rate_pct}% ضمن النطاق الحدي 10%–30%)."
            )

        if repeat_ratio_pct >= 50.0 or (total_links_observed > 0 and stuck_links_count / total_links_observed > 0.5):
            critical_causes.append(
                f"نسبة القيم المتكررة/العالقة مرتفعة ({repeat_ratio_pct}%؛ {stuck_links_count} من {total_links_observed} رابط عالق)."
            )
        elif repeat_ratio_pct >= 25.0 or stuck_links_count >= 1:
            warning_causes.append(
                f"رُصدت قيم RSSI متكررة أو عالقة ({repeat_ratio_pct}%؛ {stuck_links_count} رابط عالق بحد أقصى {max_stuck_seconds} ث)."
            )

        if expected_rx and missing_receivers:
            if len(receivers_observed) == 0 or len(missing_receivers) / len(expected_rx) >= 0.5:
                critical_causes.append(
                    f"غابت ملفات قياس لأجهزة استقبال مشاركة في الجلسة: {', '.join(missing_receivers)}."
                )
            else:
                warning_causes.append(
                    f"بعض أجهزة الاستقبال المحددة في الجلسة لم ترفع ملفات صالحة: {', '.join(missing_receivers)}."
                )

        if pending_csv_uploads > 0:
            warning_causes.append(f"لا يزال هناك {pending_csv_uploads} ملف CSV قيد الرفع.")
        if failed_csv_uploads > 0:
            critical_causes.append(f"فشل رفع {failed_csv_uploads} ملف CSV لهذه الجلسة.")

        # Weak/unstable link ratio
        weak_unstable_ratio = (weak_or_unstable_count / total_links_observed) if total_links_observed > 0 else 0.0
        if weak_unstable_ratio >= 0.25 or weak_or_unstable_count >= 2:
            warning_causes.append(
                f"يوجد {weak_or_unstable_count} رابط ضعيف أو غير مستقر من أصل {total_links_observed} (ضعيف: {weak_links_count}، غير مستقر: {unstable_links_count})."
            )

        if 0.0 < duration_seconds < 20.0:
            warning_causes.append(f"مدة التسجيل قصيرة ({duration_seconds} ثانية فقط؛ أقل من طول النافذة الافتراضية 20 ثانية).")
        if max_gap_seconds > 5.0:
            warning_causes.append(f"رُصد انقطاع زمني بين القراءات يصل إلى {max_gap_seconds} ثانية.")
        if unmapped_bssids:
            warning_causes.append(f"توجد شبكات BSSID بدون ربط مرسل Transmitter_ID: {', '.join(sorted(unmapped_bssids))}.")

        critical_signal_failure = len(critical_causes) > 0
        pipeline_a_ready = bool(valid_links_count >= 1 and valid_rows >= 10 and not critical_signal_failure)
        pipeline_b_ready = bool(
            valid_links_count >= MIN_VALID_LINKS_PIPELINE_B and valid_rows >= 10 and not critical_signal_failure
        )

        # Link-count readiness evaluation against min_valid_links=18 (Safeguard #1)
        if 1 <= valid_links_count < MIN_VALID_LINKS_PIPELINE_B:
            msg_18 = (
                f"عدد الروابط الصالحة ({valid_links_count}) أقل من عتبة المسار ب الشامل "
                f"(min_valid_links = {MIN_VALID_LINKS_PIPELINE_B})، ولكنه كافٍ للمسار أ (V5) فقط."
            )
            if target_pipeline == "pipeline_b_comprehensive":
                critical_causes.append(msg_18)
            else:
                warning_causes.append(msg_18)

        if critical_causes:
            rec_code = "re_record"
            rec_label = "أعد التسجيل"
            badge_variant = "danger"
            summary_ar = "جودة التسجيل غير كافية للمعالجة الموثوقة؛ يُوصى بإعادة التسجيل ومعالجة الأسباب أدناه."
        elif warning_causes:
            rec_code = "proceed_with_caution"
            rec_label = "تابع بحذر"
            badge_variant = "warning"
            if not pipeline_b_ready and pipeline_a_ready:
                summary_ar = (
                    f"البيانات صالحة للمسار أ (V5) فقط؛ عدد الروابط ({valid_links_count}) دون عتبة المسار ب (18)، مع وجود الملاحظات التالية."
                )
            else:
                summary_ar = "يمكن متابعة المعالجة مع مراعاة التنبيهات المحدودة المرصودة أدناه."
        else:
            rec_code = "proceed"
            rec_label = "تابع للمعالجة"
            badge_variant = "success"
            summary_ar = (
                f"جودة القياسات ممتازة: {valid_links_count} رابطاً صالحاً (يتجاوز عتبة 18) مع فقد وتكرار منخفضين."
            )

        all_causes = critical_causes if rec_code == "re_record" else warning_causes
        if rec_code == "re_record" and warning_causes:
            all_causes = critical_causes + warning_causes

        return {
            "scope_type": scope_type,
            "scope_id": scope_id,
            "scope_label": scope_label,
            "target_pipeline": target_pipeline,
            "recommendation_code": rec_code,
            "recommendation_label": rec_label,
            "badge_variant": badge_variant,
            "summary_ar": summary_ar,
            "causes": all_causes,
            "warnings": warning_causes,
            "metrics": {
                "file_count": len(file_paths),
                "total_rows": total_rows,
                "valid_rows": valid_rows,
                "missing_rows": missing_rows,
                "missing_rate_pct": missing_rate_pct,
                "repeat_pairs": total_repeats,
                "total_pairs": total_pairs,
                "repeat_ratio_pct": repeat_ratio_pct,
                "max_stuck_seconds": max_stuck_seconds,
                "max_stuck_count": max_stuck_count,
                "stuck_links_count": stuck_links_count,
                "weak_links_count": weak_links_count,
                "unstable_links_count": unstable_links_count,
                "weak_or_unstable_count": weak_or_unstable_count,
                "total_links_observed": total_links_observed,
                "valid_links_count": valid_links_count,
                "min_valid_links_threshold": MIN_VALID_LINKS_PIPELINE_B,
                "pipeline_a_ready": pipeline_a_ready,
                "pipeline_b_ready": pipeline_b_ready,
                "duration_seconds": duration_seconds,
                "max_gap_seconds": max_gap_seconds,
                "receivers_observed": receivers_observed,
                "transmitters_observed": transmitters_observed,
                "expected_receivers": expected_rx,
                "missing_receivers": missing_receivers,
                "unmapped_bssids": sorted(unmapped_bssids),
                "pending_csv_uploads": pending_csv_uploads,
                "failed_csv_uploads": failed_csv_uploads,
            },
            "links": links_table,
            "file_errors": file_errors,
        }
