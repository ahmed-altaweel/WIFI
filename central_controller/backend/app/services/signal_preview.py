"""Read-only downsampled RSSI signal preview helper for visual interval selection.

Strictly read-only: never modifies measurement CSV files, data_loader.py,
discovery.py, or schemas.py. Uses usecols projection and vectorized pandas/numpy
aggregation so large datasets run quickly off the asyncio event loop.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from app.core.config import Settings
from app.database.connection import DatabaseManager
from app.database.repositories.session_repo import SessionRepository
from app.database.repositories.upload_repo import UploadRepository
from app.services.storage_manager import StorageManager


def _validate_experiment_id(experiment_id: str) -> str:
    raw = str(experiment_id or "").strip()
    if not raw or "/" in raw or "\\" in raw or ".." in raw or "\x00" in raw:
        raise ValueError("معرف التجربة غير صالح.")
    return raw


def _validate_timezone(tz: str) -> str:
    tz_clean = str(tz or "Etc/GMT-3").strip()
    try:
        ZoneInfo(tz_clean)
    except Exception as exc:
        raise ValueError(f"المنطقة الزمنية غير صالحة: {tz_clean}") from exc
    return tz_clean


def _parse_timestamps_vectorized(raw_series: pd.Series, tz: str) -> pd.Series:
    """Parse numeric epochs or mixed timestamps to tz-aware UTC Series without modifying files."""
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


def _finite_round(val: Any, digits: int = 2) -> Optional[float]:
    if val is None or pd.isna(val):
        return None
    f = float(val)
    if not math.isfinite(f):
        return None
    return round(f, digits)


def _discover_experiment_csv_paths_readonly(
    db_manager: DatabaseManager,
    settings: Settings,
    storage_manager: StorageManager,
    experiment_id: str,
) -> List[Path]:
    """Locate CSV paths belonging to experiment_id safely without modifying discovery.py."""
    safe_id = _validate_experiment_id(experiment_id)
    session_repo = SessionRepository()
    upload_repo = UploadRepository()

    allowed_roots = [
        p.resolve()
        for p in (
            [storage_manager.get_default_root(), (settings.data_dir / "datasets").resolve()]
            + list(settings.allowed_storage_roots or [])
        )
    ]

    def _is_within_allowed(p: Path) -> bool:
        rp = p.resolve()
        return any(rp.is_relative_to(root) for root in allowed_roots)

    with db_manager.session() as db:
        sess = session_repo.get_session(db, safe_id)
        if sess:
            uploads = upload_repo.list_all(db, session_id=safe_id)
            csv_paths: List[Path] = []
            seen: set[str] = set()
            for u in uploads:
                if u.status == "Completed" and u.destination_path and u.format.upper() == "CSV":
                    p = Path(u.destination_path).resolve()
                    if p.is_file() and _is_within_allowed(p) and str(p) not in seen:
                        seen.add(str(p))
                        csv_paths.append(p)
            if csv_paths:
                return csv_paths

    datasets_root = (settings.data_dir / "datasets").resolve()
    if datasets_root.is_dir():
        for ds_dir in sorted(datasets_root.iterdir()):
            if not ds_dir.is_dir():
                continue
            mpath = ds_dir / "dataset_manifest.json"
            if not mpath.is_file():
                continue
            try:
                manifest = json.loads(mpath.read_text(encoding="utf-8"))
            except Exception:
                continue
            if str(manifest.get("experiment_id") or "") == safe_id:
                return sorted(p.resolve() for p in ds_dir.glob("*.csv") if p.is_file())
    if safe_id.startswith("uploaded-"):
        raise KeyError(f"Experiment '{safe_id}' not found")

    csv_paths = []
    seen = set()
    for root in (storage_manager.get_default_root(), datasets_root):
        if not root.exists():
            continue
        for p in sorted(root.rglob("*.csv")):
            rp = p.resolve()
            if str(rp) in seen:
                continue
            if rp.parent.is_relative_to(datasets_root) and (rp.parent / "dataset_manifest.json").is_file():
                continue
            if safe_id == f"standalone-{rp.stem}":
                seen.add(str(rp))
                csv_paths.append(rp)
                continue
            try:
                head = pd.read_csv(rp, nrows=5)
            except Exception:
                continue
            if "Session_ID" in head.columns:
                sids = {str(x).strip() for x in head["Session_ID"].dropna() if str(x).strip()}
                if safe_id in sids:
                    seen.add(str(rp))
                    csv_paths.append(rp)

    if csv_paths:
        return csv_paths
    raise KeyError(f"Experiment '{safe_id}' not found")


def get_experiment_signal_preview(
    db_manager: DatabaseManager,
    settings: Settings,
    storage_manager: StorageManager,
    experiment_id: str,
    *,
    tz: str = "Etc/GMT-3",
    max_points: int = 240,
    file_paths: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Return downsampled RSSI curve points for an experiment without mutating any files."""
    safe_id = _validate_experiment_id(experiment_id)
    tz_clean = _validate_timezone(tz)
    capped_points = max(20, min(600, int(max_points)))

    discovered_paths = _discover_experiment_csv_paths_readonly(
        db_manager, settings, storage_manager, safe_id
    )

    if file_paths:
        allowed_map = {str(p.resolve()): p.resolve() for p in discovered_paths}
        selected_paths: List[Path] = []
        seen_sel: set[str] = set()
        for raw_fp in file_paths:
            if not str(raw_fp or "").strip():
                continue
            resolved = str(Path(raw_fp).resolve())
            if resolved not in allowed_map:
                raise PermissionError("Requested file does not belong to the selected experiment.")
            if resolved not in seen_sel:
                seen_sel.add(resolved)
                selected_paths.append(allowed_map[resolved])
    else:
        selected_paths = discovered_paths

    frames: List[pd.DataFrame] = []
    total_raw_rows = 0

    for path in selected_paths:
        if not path.is_file() or path.stat().st_size == 0:
            continue
        try:
            cols = list(pd.read_csv(path, nrows=0).columns)
        except Exception:
            continue
        time_col = next((c for c in ("Scan_Start", "Timestamp", "time") if c in cols), None)
        if not time_col:
            continue
        rssi_col = "RSSI_dBm" if "RSSI_dBm" in cols else None
        usecols = [time_col] + ([rssi_col] if rssi_col else [])
        try:
            df_part = pd.read_csv(path, usecols=usecols)
        except Exception:
            continue
        if df_part.empty:
            continue

        total_raw_rows += int(len(df_part))
        ts_utc = _parse_timestamps_vectorized(df_part[time_col], tz_clean)
        rssi_vals = (
            pd.to_numeric(df_part[rssi_col], errors="coerce")
            if rssi_col
            else pd.Series(np.nan, index=df_part.index, dtype="float64")
        )
        valid_ts = ts_utc.notna()
        if not valid_ts.any():
            continue

        ts_ns = ts_utc.loc[valid_ts].dt.as_unit("ns").astype("int64").to_numpy()
        frames.append(
            pd.DataFrame(
                {
                    "ts_ns": ts_ns,
                    "rssi": rssi_vals.loc[valid_ts].to_numpy(dtype="float64"),
                }
            )
        )

    if not frames:
        return {
            "experiment_id": safe_id,
            "tz": tz_clean,
            "total_rows": total_raw_rows,
            "valid_rssi_rows": 0,
            "bucket_seconds": 1,
            "time_min_local": None,
            "time_max_local": None,
            "time_min_epoch_ms": None,
            "time_max_epoch_ms": None,
            "points": [],
        }

    combined = pd.concat(frames, ignore_index=True)
    min_ns = int(combined["ts_ns"].min())
    max_ns = int(combined["ts_ns"].max())

    t_min_local = pd.Timestamp(min_ns, tz="UTC").tz_convert(tz_clean)
    t_max_local = pd.Timestamp(max_ns, tz="UTC").tz_convert(tz_clean)

    span_s = max(1.0, (max_ns - min_ns) / 1e9)
    bucket_seconds = max(1, int(math.ceil(span_s / capped_points)))
    bucket_ns = bucket_seconds * 1_000_000_000

    combined["bucket"] = (combined["ts_ns"] - min_ns) // bucket_ns
    grouped = (
        combined.groupby("bucket", sort=True)["rssi"]
        .agg(
            count="size",
            valid_count="count",
            mean_rssi="mean",
            min_rssi="min",
            max_rssi="max",
        )
        .reset_index()
    )

    points: List[Dict[str, Any]] = []
    for row in grouped.itertuples(index=False):
        b_idx = int(row.bucket)
        b_ts_utc = pd.Timestamp(min_ns + b_idx * bucket_ns, tz="UTC")
        b_ts_local = b_ts_utc.tz_convert(tz_clean)
        points.append(
            {
                "t": b_ts_local.strftime("%Y-%m-%d %H:%M:%S"),
                "hms": b_ts_local.strftime("%H:%M:%S"),
                "epoch_ms": int(b_ts_utc.timestamp() * 1000),
                "mean_rssi": _finite_round(row.mean_rssi, 2),
                "min_rssi": _finite_round(row.min_rssi, 2),
                "max_rssi": _finite_round(row.max_rssi, 2),
                "count": int(row.count),
                "valid_count": int(row.valid_count),
            }
        )

    return {
        "experiment_id": safe_id,
        "tz": tz_clean,
        "total_rows": int(len(combined)),
        "valid_rssi_rows": int(combined["rssi"].notna().sum()),
        "bucket_seconds": bucket_seconds,
        "time_min_local": t_min_local.strftime("%Y-%m-%d %H:%M:%S"),
        "time_max_local": t_max_local.strftime("%Y-%m-%d %H:%M:%S"),
        "time_min_epoch_ms": int(min_ns // 1_000_000),
        "time_max_epoch_ms": int(max_ns // 1_000_000),
        "points": points,
    }
