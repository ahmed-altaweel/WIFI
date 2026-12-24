"""Direct measurement file discovery, inspection, and experiment grouping."""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from app.core.config import Settings
from app.database.connection import DatabaseManager
from app.database.repositories.network_repo import NetworkRepository
from app.database.repositories.processing_repo import ProcessingRepository
from app.database.repositories.session_repo import SessionRepository
from app.database.repositories.upload_repo import UploadRepository
from app.services.storage_manager import StorageManager


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def canonical_device_id(raw_id: Any, known_devices: Optional[set[str]] = None) -> str:
    s = str(raw_id or "").strip()
    if not s:
        return ""
    if known_devices and s in known_devices:
        return s
    # Match RX-1 -> RX1, Tx1 -> TX1, rx_2 -> RX2
    m = re.match(r"^(rx|tx)[-_ ]?(\d+)$", s, re.IGNORECASE)
    if m:
        cand = f"{m.group(1).upper()}{m.group(2)}"
        if not known_devices or cand in known_devices:
            return cand
    if known_devices:
        upper_map = {k.upper(): k for k in known_devices}
        if s.upper() in upper_map:
            return upper_map[s.upper()]
    return s


def _parse_timestamps_series(raw_series: pd.Series, tz: str = "UTC") -> pd.Series:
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


def inspect_csv_file(
    path: Path,
    upload_meta: Optional[Dict[str, Any]] = None,
    tz: str = "Etc/GMT-3",
) -> Dict[str, Any]:
    """Read a measurement CSV file non-destructively and extract metadata + measurement time range."""
    stat = path.stat()
    info: Dict[str, Any] = {
        "file_path": str(path.resolve()),
        "filename": path.name,
        "file_size_bytes": stat.st_size,
        "sha256": _sha256_file(path),
        "upload_id": (upload_meta or {}).get("upload_id"),
        "recording_id": (upload_meta or {}).get("recording_id"),
        "session_id": (upload_meta or {}).get("session_id"),
        "uploading_device": (upload_meta or {}).get("device_id"),
        "upload_time": (upload_meta or {}).get("completed_at")
        or datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
        "columns": [],
        "row_count": 0,
        "schema_type": "unknown",
        "time_min_utc": None,
        "time_max_utc": None,
        "time_min_local": None,
        "time_max_local": None,
        "session_ids_in_file": [],
        "receivers": [],
        "transmitters": [],
        "bssids": [],
        "bssid_tx_pairs": {},
        "status_counts": {},
        "valid_rssi_count": 0,
        "missing_rssi_count": 0,
        "error": None,
    }

    try:
        df = pd.read_csv(path)
    except Exception as exc:
        info["error"] = f"تعذر قراءة الملف: {exc}"
        return info

    cols = list(df.columns)
    info["columns"] = cols
    info["row_count"] = int(len(df))

    if {"Scan_Start", "Receiver", "Transmitter", "RSSI_dBm"}.issubset(cols):
        info["schema_type"] = "notebook"
        time_col, rx_col, tx_col = "Scan_Start", "Receiver", "Transmitter"
    elif {"Timestamp", "Receiver_ID", "RSSI_dBm"}.issubset(cols):
        info["schema_type"] = "receiver_agent"
        time_col, rx_col, tx_col = "Timestamp", "Receiver_ID", "Transmitter_ID"
    else:
        time_col = next((c for c in ("Scan_Start", "Timestamp", "time") if c in cols), None)
        rx_col = next((c for c in ("Receiver", "Receiver_ID", "rx") if c in cols), None)
        tx_col = next((c for c in ("Transmitter", "Transmitter_ID", "tx") if c in cols), None)

    if df.empty:
        return info

    if time_col and time_col in df:
        ts = _parse_timestamps_series(df[time_col], tz=tz).dropna()
        if not ts.empty:
            t0_utc, t1_utc = ts.min(), ts.max()
            info["time_min_utc"] = t0_utc.isoformat()
            info["time_max_utc"] = t1_utc.isoformat()
            info["time_min_local"] = t0_utc.tz_convert(tz).strftime("%Y-%m-%d %H:%M:%S")
            info["time_max_local"] = t1_utc.tz_convert(tz).strftime("%Y-%m-%d %H:%M:%S")

    if "Session_ID" in df:
        sids = sorted({str(x).strip() for x in df["Session_ID"].dropna() if str(x).strip()})
        info["session_ids_in_file"] = sids
        if not info["session_id"] and len(sids) == 1:
            info["session_id"] = sids[0]

    if rx_col and rx_col in df:
        rxs = sorted({str(x).strip() for x in df[rx_col].dropna() if str(x).strip()})
        info["receivers"] = rxs
        if not info["uploading_device"] and len(rxs) == 1:
            info["uploading_device"] = rxs[0]

    if tx_col and tx_col in df:
        info["transmitters"] = sorted({str(x).strip() for x in df[tx_col].dropna() if str(x).strip()})

    if "BSSID" in df:
        info["bssids"] = sorted({str(x).strip().lower() for x in df["BSSID"].dropna() if str(x).strip()})
        if tx_col and tx_col in df:
            pairs: Dict[str, str] = {}
            sub = df[["BSSID", tx_col]].dropna()
            for b, t in zip(sub["BSSID"], sub[tx_col]):
                bs = str(b).strip().lower()
                ts_val = str(t).strip()
                if bs and ts_val and bs not in pairs:
                    pairs[bs] = canonical_device_id(ts_val)
            info["bssid_tx_pairs"] = pairs

    if "Status" in df:
        vc = df["Status"].fillna("<NA>").astype(str).value_counts().to_dict()
        info["status_counts"] = {str(k): int(v) for k, v in vc.items()}

    if "RSSI_dBm" in df:
        rnum = pd.to_numeric(df["RSSI_dBm"], errors="coerce")
        info["valid_rssi_count"] = int(rnum.notna().sum())
        info["missing_rssi_count"] = int(rnum.isna().sum())

    return info


class ExperimentDiscoveryService:
    """Discovers measurement CSVs from storage and groups them into experiments."""

    def __init__(
        self,
        db_manager: DatabaseManager,
        settings: Settings,
        storage_manager: StorageManager,
    ):
        self.db_manager = db_manager
        self.settings = settings
        self.storage_manager = storage_manager
        self.upload_repo = UploadRepository()
        self.session_repo = SessionRepository()
        self.network_repo = NetworkRepository()
        self.processing_repo = ProcessingRepository()

    def _collect_csv_sources(self, tz: str = "Etc/GMT-3") -> Tuple[List[Dict[str, Any]], Dict[str, Any], Dict[str, str], List[Dict[str, Any]]]:
        with self.db_manager.session() as db:
            uploads = self.upload_repo.list_all(db)
            sessions = {s.session_id: s for s in self.session_repo.list_sessions(db)}
            runs = self.processing_repo.list_runs(db)
            # Global BSSID -> transmitter fallback from transmitter_mappings
            global_bssid_map: Dict[str, str] = {}
            for s in sessions.values():
                try:
                    net_sel = json.loads(s.network_selections_json or "{}")
                    for dev_list in net_sel.values():
                        for item in dev_list or []:
                            b = str(item.get("bssid") or "").strip().lower()
                            tx = str(item.get("transmitter_id") or "").strip()
                            if b and tx and b not in global_bssid_map:
                                global_bssid_map[b] = canonical_device_id(tx)
                except Exception:
                    pass
            # Also query device-level mappings
            from sqlalchemy import select
            from app.database.models_orm import TransmitterMappingORM

            for m in db.scalars(select(TransmitterMappingORM)).all():
                b = (m.bssid or "").strip().lower()
                tx = (m.transmitter_id or "").strip()
                if b and tx and b not in global_bssid_map:
                    global_bssid_map[b] = canonical_device_id(tx)

        upload_by_path: Dict[str, Dict[str, Any]] = {}
        for u in uploads:
            if u.status == "Completed" and u.destination_path:
                p = Path(u.destination_path).resolve()
                upload_by_path[str(p)] = {
                    "upload_id": u.upload_id,
                    "recording_id": u.recording_id,
                    "session_id": u.session_id,
                    "device_id": u.device_id,
                    "completed_at": u.completed_at.isoformat() if u.completed_at else None,
                }

        candidate_paths: List[Path] = []
        seen_paths: set[str] = set()

        for p_str in upload_by_path:
            p = Path(p_str)
            if p.is_file() and p.suffix.lower() == ".csv":
                seen_paths.add(str(p))
                candidate_paths.append(p)

        search_roots = [self.storage_manager.get_default_root(), self.settings.data_dir / "datasets"]
        for root in search_roots:
            if root.exists():
                for p in sorted(root.rglob("*.csv")):
                    rp = str(p.resolve())
                    if rp not in seen_paths:
                        seen_paths.add(rp)
                        candidate_paths.append(p.resolve())

        files_meta: List[Dict[str, Any]] = []
        manifest_cache: Dict[Path, Optional[Dict[str, Any]]] = {}
        datasets_root = (self.settings.data_dir / "datasets").resolve()
        for p in candidate_paths:
            info = inspect_csv_file(p, upload_meta=upload_by_path.get(str(p)), tz=tz)
            parent = p.resolve().parent
            if parent.is_relative_to(datasets_root):
                if parent not in manifest_cache:
                    mpath = parent / "dataset_manifest.json"
                    if mpath.is_file():
                        try:
                            manifest_cache[parent] = json.loads(mpath.read_text(encoding="utf-8"))
                        except Exception:
                            manifest_cache[parent] = None
                    else:
                        manifest_cache[parent] = None
                manifest = manifest_cache[parent]
                if manifest and manifest.get("experiment_id"):
                    info["dataset_experiment_id"] = str(manifest["experiment_id"])
                    info["dataset_name"] = manifest.get("name")
                    info["dataset_source_type"] = str(manifest.get("source_type") or "uploaded")
            files_meta.append(info)
        run_list = [
            {
                "run_id": r.run_id,
                "experiment_id": r.experiment_id,
                "pipeline_id": r.pipeline_id,
                "status": r.status,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in runs
        ]
        session_meta = {
            sid: {
                "session_id": s.session_id,
                "name": s.name,
                "description": s.description,
                "status": s.status,
                "selected_receivers": json.loads(s.selected_receivers_json or "[]"),
                "network_selections": json.loads(s.network_selections_json or "{}"),
                "created_at": s.created_at.isoformat() if s.created_at else None,
                "started_at": s.started_at.isoformat() if s.started_at else None,
                "stopped_at": s.stopped_at.isoformat() if s.stopped_at else None,
            }
            for sid, s in sessions.items()
        }
        return files_meta, session_meta, global_bssid_map, run_list

    def discover_experiments(self, tz: str = "Etc/GMT-3") -> List[Dict[str, Any]]:
        files_meta, session_meta, global_bssid_map, runs = self._collect_csv_sources(tz=tz)

        grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for f in files_meta:
            if f.get("dataset_experiment_id"):
                exp_id = f["dataset_experiment_id"]
            elif f.get("session_id"):
                exp_id = f["session_id"]
            elif f.get("session_ids_in_file"):
                exp_id = f["session_ids_in_file"][0]
            else:
                # Standalone CSV grouped by stem + date
                stem = Path(f["filename"]).stem
                exp_id = f"standalone-{stem}"
            grouped[exp_id].append(f)

        runs_by_exp: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for r in runs:
            runs_by_exp[r["experiment_id"]].append(r)

        experiments: List[Dict[str, Any]] = []
        for exp_id, files in grouped.items():
            sess = session_meta.get(exp_id)
            total_rows = sum(f["row_count"] for f in files)
            non_empty_files = [f for f in files if f["row_count"] > 0]

            t_mins = [pd.Timestamp(f["time_min_utc"]) for f in files if f.get("time_min_utc")]
            t_maxs = [pd.Timestamp(f["time_max_utc"]) for f in files if f.get("time_max_utc")]
            tmin = min(t_mins) if t_mins else None
            tmax = max(t_maxs) if t_maxs else None

            # Detect disjoint time segments across files (gap > 120s between sorted file windows)
            intervals = sorted(
                [
                    (
                        pd.Timestamp(f["time_min_utc"]),
                        pd.Timestamp(f["time_max_utc"]),
                        f["filename"],
                        f.get("uploading_device"),
                    )
                    for f in files
                    if f.get("time_min_utc") and f.get("time_max_utc")
                ],
                key=lambda x: x[0],
            )
            segments: List[Dict[str, Any]] = []
            for start_t, end_t, fname, dev in intervals:
                if not segments or (start_t - pd.Timestamp(segments[-1]["end_utc"])).total_seconds() > 120:
                    segments.append(
                        {
                            "start_utc": start_t.isoformat(),
                            "end_utc": end_t.isoformat(),
                            "start_local": start_t.tz_convert(tz).strftime("%Y-%m-%d %H:%M:%S"),
                            "end_local": end_t.tz_convert(tz).strftime("%Y-%m-%d %H:%M:%S"),
                            "file_count": 1,
                            "devices": [dev] if dev else [],
                        }
                    )
                else:
                    if end_t > pd.Timestamp(segments[-1]["end_utc"]):
                        segments[-1]["end_utc"] = end_t.isoformat()
                        segments[-1]["end_local"] = end_t.tz_convert(tz).strftime("%Y-%m-%d %H:%M:%S")
                    segments[-1]["file_count"] += 1
                    if dev and dev not in segments[-1]["devices"]:
                        segments[-1]["devices"].append(dev)

            # Merge BSSID->TX mappings from session + files + global mappings
            bssid_map: Dict[str, str] = {}
            if sess:
                for dev_list in (sess.get("network_selections") or {}).values():
                    for item in dev_list or []:
                        b = str(item.get("bssid") or "").strip().lower()
                        tx = str(item.get("transmitter_id") or "").strip()
                        if b and tx:
                            bssid_map[b] = canonical_device_id(tx)
            for f in files:
                for b, tx in (f.get("bssid_tx_pairs") or {}).items():
                    if b not in bssid_map and tx:
                        bssid_map[b] = canonical_device_id(tx)
            for f in files:
                for b in f.get("bssids") or []:
                    if b not in bssid_map and b in global_bssid_map:
                        bssid_map[b] = global_bssid_map[b]

            for f in files:
                if f.get("row_count", 0) > 0:
                    f_rxs = f.get("receivers") or ([f["uploading_device"]] if f.get("uploading_device") else [])
                else:
                    f_rxs = f.get("receivers") or []
                f["canonical_receivers"] = sorted(
                    {canonical_device_id(r) for r in f_rxs if str(r).strip()}
                )
                f_txs = {
                    canonical_device_id(t)
                    for t in (f.get("transmitters") or [])
                    if str(t).strip()
                }
                for b in f.get("bssids") or []:
                    mapped_tx = bssid_map.get(str(b).strip().lower())
                    if mapped_tx:
                        f_txs.add(canonical_device_id(mapped_tx))
                f["canonical_transmitters"] = sorted(f_txs)

            receivers = sorted({r for f in files for r in (f.get("receivers") or [])})
            canonical_receivers = sorted({r for f in files for r in f["canonical_receivers"]})
            canonical_transmitters = sorted({t for f in files for t in f["canonical_transmitters"]})
            file_bssids = {str(b).strip().lower() for f in files for b in (f.get("bssids") or [])}
            transmitters = sorted(
                {t for f in files for t in (f.get("transmitters") or [])}
                | {bssid_map[b] for b in file_bssids if b in bssid_map}
            )
            bssids = sorted(file_bssids)
            unmapped_bssids = [b for b in bssids if b not in bssid_map]
            schema_types = sorted({f["schema_type"] for f in non_empty_files if f["schema_type"] != "unknown"})
            status_totals: Dict[str, int] = defaultdict(int)
            for f in files:
                for st, cnt in (f.get("status_counts") or {}).items():
                    status_totals[st] += cnt

            warnings: List[str] = []
            if len(files) > len(non_empty_files):
                warnings.append(f"يوجد {len(files) - len(non_empty_files)} ملف(ات) فارغة بدون صفوف.")
            if len(segments) > 1:
                warnings.append(
                    f"تم رصد {len(segments)} فترات زمنية منفصلة بفجوات تتجاوز دقيقتين؛ راجع تحديد الفترات قبل التشغيل."
                )
            if unmapped_bssids:
                warnings.append(f"توجد شبكات BSSID بدون ربط مرسل Transmitter_ID: {', '.join(unmapped_bssids)}")
            if sess and sess.get("selected_receivers"):
                expected_rx = {canonical_device_id(x) for x in sess["selected_receivers"]}
                actual_rx = {canonical_device_id(x) for x in receivers}
                missing_rx = sorted(expected_rx - actual_rx)
                if missing_rx:
                    warnings.append(f"أجهزة استقبال مسجلة في الجلسة بلا ملفات غير فارغة: {', '.join(missing_rx)}")

            exp_runs = runs_by_exp.get(exp_id, [])
            last_run = exp_runs[0] if exp_runs else None

            uploaded_name = next((f.get("dataset_name") for f in files if f.get("dataset_name")), None)
            is_uploaded = any(f.get("dataset_source_type") == "uploaded" for f in files)
            experiments.append(
                {
                    "experiment_id": exp_id,
                    "name": uploaded_name or (sess["name"] if sess else None) or exp_id,
                    "source_type": "uploaded" if is_uploaded else ("session" if sess else "standalone"),
                    "session_status": sess["status"] if sess else None,
                    "file_count": len(files),
                    "non_empty_file_count": len(non_empty_files),
                    "total_rows": total_rows,
                    "total_bytes": sum(f["file_size_bytes"] for f in files),
                    "schema_types": schema_types,
                    "recommended_status_ok": "detected" if "detected" in status_totals else ("OK" if "OK" in status_totals else "detected"),
                    "status_counts": dict(status_totals),
                    "receivers": receivers,
                    "canonical_receivers": canonical_receivers,
                    "transmitters": transmitters,
                    "canonical_transmitters": canonical_transmitters,
                    "bssids": bssids,
                    "bssid_tx_map": bssid_map,
                    "unmapped_bssids": unmapped_bssids,
                    "time_min_utc": tmin.isoformat() if tmin is not None else None,
                    "time_max_utc": tmax.isoformat() if tmax is not None else None,
                    "time_min_local": tmin.tz_convert(tz).strftime("%Y-%m-%d %H:%M:%S") if tmin is not None else None,
                    "time_max_local": tmax.tz_convert(tz).strftime("%Y-%m-%d %H:%M:%S") if tmax is not None else None,
                    "duration_seconds": round((tmax - tmin).total_seconds(), 2) if (tmin is not None and tmax is not None) else 0.0,
                    "time_segments": segments,
                    "warnings": warnings,
                    "files": sorted(files, key=lambda x: (x.get("time_min_utc") or "", x["filename"])),
                    "run_count": len(exp_runs),
                    "last_run": last_run,
                }
            )

        experiments.sort(key=lambda e: e.get("time_max_utc") or "", reverse=True)
        return experiments

    def get_experiment(self, experiment_id: str, tz: str = "Etc/GMT-3") -> Optional[Dict[str, Any]]:
        for exp in self.discover_experiments(tz=tz):
            if exp["experiment_id"] == experiment_id:
                return exp
        return None
