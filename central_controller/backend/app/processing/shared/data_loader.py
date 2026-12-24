"""Shared CSV reading, schema adaptation, timestamp parsing, and device normalization."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from app.processing.shared.discovery import canonical_device_id


def parse_nb1_seconds(col: pd.Series, tz: str) -> pd.Series:
    """Exact timestamp-to-Unix-seconds conversion from wifi_localization_v5.ipynb."""
    num = pd.to_numeric(col, errors="coerce")
    if len(num) > 0 and num.notna().mean() > 0.9:
        return num / (1000.0 if num.median() > 1e11 else 1.0)
    s = pd.to_datetime(col, format="mixed", errors="coerce")
    if pd.api.types.is_datetime64_any_dtype(s):
        if s.dt.tz is None:
            s = s.dt.tz_localize(tz, ambiguous="NaT", nonexistent="NaT")
    else:
        s = pd.to_datetime(
            s.map(lambda x: x.tz_localize(tz) if pd.notna(x) and getattr(x, "tzinfo", None) is None else x),
            utc=True,
            errors="coerce",
        )
    return (s - pd.Timestamp(0, tz="UTC")).dt.total_seconds()


def parse_nb2_as_time(s: pd.Series, tz: str) -> pd.Series:
    """Exact timestamp conversion from wifi_localization_analysis_and_tracking.ipynb."""
    return pd.to_datetime(s, format="mixed", errors="coerce", utc=True).dt.tz_convert(tz)


def load_experiment_raw_dataframe(
    file_paths: List[Path],
    *,
    known_devices: Optional[Dict[str, Any]] = None,
    bssid_tx_map: Optional[Dict[str, str]] = None,
    auto_adapt_receiver_schema: bool = True,
    normalize_device_ids: bool = True,
    resolve_bssid_from_session: bool = True,
    cols_override: Optional[Dict[str, str]] = None,
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Load one or more CSVs belonging to an experiment without altering files on disk.

    Returns (raw_df, loading_report).
    """
    if not file_paths:
        raise ValueError("لا توجد ملفات قياس مدخلة للتجربة.")

    frames: List[pd.DataFrame] = []
    file_reports: List[Dict[str, Any]] = []
    combined_sha = hashlib.sha256()

    for p in file_paths:
        if not p.is_file():
            raise FileNotFoundError(f"ملف القياس غير موجود: {p}")
        with p.open("rb") as fh:
            fhash = hashlib.sha256()
            while chunk := fh.read(1024 * 1024):
                fhash.update(chunk)
                combined_sha.update(chunk)
        df_part = pd.read_csv(p)
        file_reports.append(
            {
                "path": str(p.resolve()),
                "filename": p.name,
                "rows": int(len(df_part)),
                "columns": list(df_part.columns),
                "sha256": fhash.hexdigest(),
            }
        )
        if len(df_part) > 0 or len(frames) == 0:
            frames.append(df_part)

    raw = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    original_columns = list(raw.columns)

    adaptations: List[str] = []
    cols_cfg = cols_override or {}
    time_col = cols_cfg.get("time", "Scan_Start")
    rx_col = cols_cfg.get("rx", "Receiver")
    tx_col = cols_cfg.get("tx", "Transmitter")
    rssi_col = cols_cfg.get("rssi", "RSSI_dBm")
    status_col = cols_cfg.get("status", "Status")

    if auto_adapt_receiver_schema and not raw.empty:
        if time_col not in raw.columns and "Timestamp" in raw.columns:
            raw[time_col] = raw["Timestamp"]
            adaptations.append("Timestamp -> Scan_Start")
        if "Scan_End" not in raw.columns and time_col in raw.columns:
            raw["Scan_End"] = raw[time_col]
            adaptations.append("Scan_Start -> Scan_End")
        if rx_col not in raw.columns and "Receiver_ID" in raw.columns:
            raw[rx_col] = raw["Receiver_ID"]
            adaptations.append("Receiver_ID -> Receiver")
        if tx_col not in raw.columns and "Transmitter_ID" in raw.columns:
            raw[tx_col] = raw["Transmitter_ID"]
            adaptations.append("Transmitter_ID -> Transmitter")
        if "Scan_ID" not in raw.columns:
            raw["Scan_ID"] = np.arange(len(raw)).astype(str)
            adaptations.append("Generated Scan_ID")
        if "Session_ID" not in raw.columns:
            raw["Session_ID"] = "default_session"
            adaptations.append("Default Session_ID")

    bssid_resolved_count = 0
    if resolve_bssid_from_session and bssid_tx_map and not raw.empty and "BSSID" in raw.columns and tx_col in raw.columns:
        tx_series = raw[tx_col].astype("object")
        empty_mask = tx_series.isna() | (tx_series.astype(str).str.strip() == "") | (tx_series.astype(str).str.lower() == "nan")
        if empty_mask.any():
            bssid_norm = raw.loc[empty_mask, "BSSID"].astype(str).str.strip().str.lower()
            mapped = bssid_norm.map(bssid_tx_map)
            hit = mapped.notna()
            if hit.any():
                raw.loc[mapped.index[hit], tx_col] = mapped[hit]
                bssid_resolved_count = int(hit.sum())
                adaptations.append(f"Resolved {bssid_resolved_count} empty Transmitter values from BSSID mapping")

    normalized_rx_count = 0
    normalized_tx_count = 0
    known_set = set(known_devices.keys()) if known_devices else None
    if normalize_device_ids and not raw.empty:
        if rx_col in raw.columns:
            before_rx = raw[rx_col].astype(str)
            after_rx = raw[rx_col].map(lambda x: canonical_device_id(x, known_set) if pd.notna(x) and str(x).strip() else x)
            normalized_rx_count = int((before_rx != after_rx.astype(str)).sum())
            raw[rx_col] = after_rx
        if tx_col in raw.columns:
            before_tx = raw[tx_col].astype(str)
            after_tx = raw[tx_col].map(lambda x: canonical_device_id(x, known_set) if pd.notna(x) and str(x).strip() else x)
            normalized_tx_count = int((before_tx != after_tx.astype(str)).sum())
            raw[tx_col] = after_tx

    # Exact duplicate row detection report (non-destructive)
    dup_rows = int(raw.duplicated().sum()) if not raw.empty else 0
    status_values = sorted(raw[status_col].dropna().astype(str).unique().tolist()) if status_col in raw.columns else []

    report = {
        "file_count": len(file_reports),
        "files": file_reports,
        "combined_sha256": combined_sha.hexdigest(),
        "total_rows": int(len(raw)),
        "original_columns": original_columns,
        "effective_columns": list(raw.columns),
        "adaptations": adaptations,
        "bssid_resolved_count": bssid_resolved_count,
        "normalized_rx_count": normalized_rx_count,
        "normalized_tx_count": normalized_tx_count,
        "exact_duplicate_rows": dup_rows,
        "status_values": status_values,
        "rssi_col_present": rssi_col in raw.columns,
    }
    return raw, report
