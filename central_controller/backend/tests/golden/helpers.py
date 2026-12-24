"""Golden baseline utilities for Pipeline A (V5) and Pipeline B (Original & Improved).

All fixtures produced here are explicitly synthetic and deterministic.
"""

from __future__ import annotations

import copy
import csv
import gzip
import io
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import numpy as np
import pandas as pd

BACKEND_DIR = Path(__file__).resolve().parents[3]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings  # noqa: E402
from app.database.connection import DatabaseManager  # noqa: E402
from app.database.models_orm import ProcessingConfigORM, ProcessingRunORM  # noqa: E402
from app.processing.shared.schemas import PIPELINE_A_ID, PIPELINE_B_ID, get_pipeline_defaults  # noqa: E402
from app.services.processing_manager import ProcessingManager  # noqa: E402
from app.services.storage_manager import StorageManager  # noqa: E402
from app.services.websocket_manager import WebSocketManager  # noqa: E402

GOLDEN_DIR = Path(__file__).resolve().parent
FIXTURES_DIR = GOLDEN_DIR / "fixtures"
SNAPSHOTS_DIR = GOLDEN_DIR / "snapshots"

SYNTHETIC_DEVICES: Dict[str, List[float]] = {
    "TX1": [0.0, 4.0],
    "TX2": [2.5, 8.0],
    "TX3": [5.0, 4.0],
    "TX4": [2.5, 0.0],
    "TX5": [0.0, 8.0],
    "TX6": [5.0, 8.0],
    "TX7": [0.0, 0.0],
    "TX8": [5.0, 0.0],
    "RX1": [0.0, 4.0],
    "RX2": [0.0, 8.0],
    "RX3": [5.0, 4.0],
    "RX4": [5.0, 8.0],
    "RX5": [5.0, 0.0],
    "RX6": [0.0, 0.0],
}

TX_BSSIDS: Dict[str, str] = {
    f"TX{i}": f"aa:bb:cc:dd:ee:{i:02x}" for i in range(1, 9)
}
BSSID_TX_MAP: Dict[str, str] = {v: k for k, v in TX_BSSIDS.items()}


def generate_synthetic_notebook_native_csv(dest: Path) -> Path:
    """Create a deterministic synthetic Notebook-native CSV (6 RX x 8 TX = 48 links).

    Includes REF, EMPTY, and PERSON phases (two moving targets), missing readings
    (Status='not_seen'), out-of-range values, and duplicate (t, rx, tx) rows.
    """
    rng = np.random.default_rng(202601)
    tz = "Etc/GMT-3"
    start = pd.Timestamp("2026-12-23 12:34:00", tz=tz)
    times = pd.date_range(start, start + pd.Timedelta(minutes=17), freq="3s", inclusive="left")
    rx_list = sorted(k for k in SYNTHETIC_DEVICES if k.startswith("RX"))
    tx_list = sorted(k for k in SYNTHETIC_DEVICES if k.startswith("TX"))
    links = [(r, t) for r in rx_list for t in tx_list]

    rows: List[Dict[str, Any]] = []
    for scan_num, ts in enumerate(times, start=1):
        sec = (ts - start).total_seconds()
        targets: List[np.ndarray] = []
        if sec >= 600:  # PERSON starts at 12:44:00
            frac = min(1.0, (sec - 600.0) / 420.0)
            targets.append(np.array([1.2 + 2.4 * frac, 5.8 - 3.2 * frac]))
            if sec >= 720:  # Second simultaneous target during second half of PERSON
                frac2 = min(1.0, (sec - 720.0) / 300.0)
                targets.append(np.array([4.0 - 2.2 * frac2, 6.2 - 4.0 * frac2]))

        for r, t in links:
            p1, p2 = np.array(SYNTHETIC_DEVICES[r]), np.array(SYNTHETIC_DEVICES[t])
            link_len = float(np.hypot(*(p1 - p2)))
            base = -45.0 - 2.0 * link_len + rng.normal(0.0, 0.5)
            if link_len > 0.05:
                for p_xy in targets:
                    excess = float(np.hypot(*(p_xy - p1)) + np.hypot(*(p_xy - p2)) - link_len)
                    if excess < 0.8:
                        base -= 10.0 * math.exp(-(excess ** 2) / (2 * 0.35 ** 2))

            status = "detected"
            rssi: Any = round(float(base), 2)
            if scan_num % 71 == 0 and r == "RX1" and t == "TX2":
                status = "not_seen"
                rssi = np.nan
            elif scan_num % 83 == 0 and r == "RX3" and t == "TX4":
                status = "detected"
                rssi = -115.0  # Out-of-range reading filtered in preprocessing

            row = {
                "Scan_Start": ts.isoformat(),
                "Scan_End": (ts + pd.Timedelta(seconds=1)).isoformat(),
                "Scan_ID": f"scan-{scan_num:05d}",
                "Session_ID": "sess-synthetic-nb",
                "Receiver": r,
                "Transmitter": t,
                "RSSI_dBm": rssi,
                "Status": status,
            }
            rows.append(row)
            if scan_num % 67 == 0 and r == "RX2" and t == "TX1":
                rows.append(dict(row))  # Intentional duplicate row

    dest.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(dest, index=False)
    return dest


def generate_synthetic_receiver_agent_csvs(dest_dir: Path) -> List[Path]:
    """Create 6 deterministic synthetic Receiver Agent CSVs (one per RX1..RX6).

    Exercises multi-file loading, UTC timestamps, unnormalized device IDs,
    empty Transmitter_ID resolved via BSSID map, Status='MISSING', and duplicates.
    """
    rng = np.random.default_rng(202602)
    tz = "Etc/GMT-3"
    start = pd.Timestamp("2026-12-23 12:34:00", tz=tz)
    times = pd.date_range(start, start + pd.Timedelta(minutes=17), freq="3s", inclusive="left")
    rx_list = sorted(k for k in SYNTHETIC_DEVICES if k.startswith("RX"))
    tx_list = sorted(k for k in SYNTHETIC_DEVICES if k.startswith("TX"))

    rx_raw_variants = {
        "RX1": "rx-1",
        "RX2": "RX-2",
        "RX3": "rx_3",
        "RX4": "RX4",
        "RX5": "rx5",
        "RX6": "RX-6",
    }

    dest_dir.mkdir(parents=True, exist_ok=True)
    paths: List[Path] = []
    for rx in rx_list:
        rows: List[Dict[str, Any]] = []
        seq = 1
        for scan_num, ts in enumerate(times, start=1):
            sec = (ts - start).total_seconds()
            target_xy = None
            if sec >= 600:
                frac = min(1.0, (sec - 600.0) / 420.0)
                target_xy = np.array([1.4 + 2.2 * frac, 5.5 - 3.0 * frac])

            for tx in tx_list:
                p1, p2 = np.array(SYNTHETIC_DEVICES[rx]), np.array(SYNTHETIC_DEVICES[tx])
                link_len = float(np.hypot(*(p1 - p2)))
                base = -46.0 - 1.9 * link_len + rng.normal(0.0, 0.5)
                if target_xy is not None and link_len > 0.05:
                    excess = float(np.hypot(*(target_xy - p1)) + np.hypot(*(target_xy - p2)) - link_len)
                    if excess < 0.8:
                        base -= 9.5 * math.exp(-(excess ** 2) / (2 * 0.35 ** 2))

                status = "OK"
                rssi: Any = round(float(base), 2)
                freq: Any = 2437
                chan: Any = 6
                if scan_num % 79 == 0 and tx == "TX3":
                    status = "MISSING"
                    rssi = ""
                    freq = ""
                    chan = ""

                # Leave Transmitter_ID empty on TX2 rows to verify BSSID->TX resolution
                tx_field = "" if tx == "TX2" else (tx.lower() if tx == "TX1" else tx)
                row = {
                    "Timestamp": ts.tz_convert("UTC").isoformat(),
                    "Session_ID": "sess-synthetic-agent",
                    "Recording_ID": f"rec-{rx.lower()}",
                    "Receiver_ID": rx_raw_variants[rx],
                    "Transmitter_ID": tx_field,
                    "SSID": f"VTW_{tx}",
                    "BSSID": TX_BSSIDS[tx],
                    "RSSI_dBm": rssi,
                    "Frequency_MHz": freq,
                    "Channel": chan,
                    "Scan_ID": f"scan-{rx}-{scan_num:05d}",
                    "Sequence_Number": seq,
                    "Adapter_ID": "sim-wlan0",
                    "Status": status,
                }
                rows.append(row)
                seq += 1
                if scan_num % 89 == 0 and tx == "TX1":
                    rows.append(dict(row))  # Intentional duplicate row

        out_file = dest_dir / f"synthetic_agent_{rx.lower()}.csv"
        pd.DataFrame(rows).to_csv(out_file, index=False)
        paths.append(out_file)
    return paths


def sanitize_json_payload(obj: Any) -> Any:
    """Strip only runtime durations, run IDs, wall-clock metadata, and absolute paths."""
    if isinstance(obj, dict):
        if obj.get("index") == "Runtime (s)":
            return {"index": "Runtime (s)"}
        cleaned: Dict[str, Any] = {}
        for k, v in obj.items():
            if k in {
                "runtime_s",
                "duration_seconds",
                "Seconds",
                "Runtime (s)",
                "run_id",
                "started_at",
                "finished_at",
                "created_at",
                "executed_at",
            }:
                continue
            if k == "path" and isinstance(v, str):
                cleaned[k] = Path(v).name
                continue
            cleaned[k] = sanitize_json_payload(v)
        return cleaned
    if isinstance(obj, list):
        return [sanitize_json_payload(item) for item in obj]
    return obj


def _assert_scalar_equal(a: Any, b: Any, context: str) -> None:
    if isinstance(a, float) and isinstance(b, float):
        if math.isnan(a) and math.isnan(b):
            return
        if a == b:
            return
        raise AssertionError(f"{context}: float mismatch {a!r} != {b!r}")
    if type(a) is not type(b):
        # Allow int/float distinction only if exact JSON representation matches? No, keep strict.
        raise AssertionError(f"{context}: type mismatch {type(a).__name__} != {type(b).__name__} ({a!r} vs {b!r})")
    if a != b:
        raise AssertionError(f"{context}: value mismatch {a!r} != {b!r}")


def assert_json_exact(actual: Any, expected: Any, path: str = "$") -> None:
    """Assert exact JSON structural & scalar equality (with NaN == NaN)."""
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            raise AssertionError(f"{path}: expected dict, got {type(actual).__name__}")
        exp_keys = set(expected.keys())
        act_keys = set(actual.keys())
        if exp_keys != act_keys:
            raise AssertionError(f"{path}: key mismatch missing={sorted(exp_keys - act_keys)} extra={sorted(act_keys - exp_keys)}")
        for k in sorted(exp_keys):
            assert_json_exact(actual[k], expected[k], f"{path}.{k}")
        return
    if isinstance(expected, list):
        if not isinstance(actual, list):
            raise AssertionError(f"{path}: expected list, got {type(actual).__name__}")
        if len(actual) != len(expected):
            raise AssertionError(f"{path}: list length {len(actual)} != {len(expected)}")
        for idx, (a_item, e_item) in enumerate(zip(actual, expected)):
            assert_json_exact(a_item, e_item, f"{path}[{idx}]")
        return
    _assert_scalar_equal(actual, expected, path)


def assert_npz_exact(actual_npz: Path, expected_npz: Path) -> None:
    """Assert exact array & key equality between two .npz files with NaN positions equal."""
    with np.load(actual_npz, allow_pickle=False) as act, np.load(expected_npz, allow_pickle=False) as exp:
        if sorted(act.files) != sorted(exp.files):
            raise AssertionError(f"{actual_npz.name}: keys {sorted(act.files)} != {sorted(exp.files)}")
        for key in exp.files:
            a = act[key]
            e = exp[key]
            if a.shape != e.shape:
                raise AssertionError(f"{actual_npz.name}[{key}]: shape {a.shape} != {e.shape}")
            if a.dtype != e.dtype:
                raise AssertionError(f"{actual_npz.name}[{key}]: dtype {a.dtype} != {e.dtype}")
            if np.issubdtype(e.dtype, np.floating):
                if not np.array_equal(a, e, equal_nan=True):
                    diff_idx = np.argwhere(~(np.equal(a, e) | (np.isnan(a) & np.isnan(e))))
                    first = tuple(diff_idx[0]) if len(diff_idx) else None
                    raise AssertionError(f"{actual_npz.name}[{key}]: float array mismatch at {first}: {a[first] if first else None} != {e[first] if first else None}")
            else:
                if not np.array_equal(a, e):
                    raise AssertionError(f"{actual_npz.name}[{key}]: array mismatch")


def normalize_csv_table(csv_path: Path) -> Tuple[List[str], List[List[Any]]]:
    """Read a CSV preserving numeric NaN vs float values; drop Seconds column in execution.csv."""
    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.reader(fh)
        rows = list(reader)
    if not rows:
        return [], []
    header = rows[0]
    drop_idx = header.index("Seconds") if csv_path.name == "execution.csv" and "Seconds" in header else None
    if drop_idx is not None:
        header = [c for i, c in enumerate(header) if i != drop_idx]
    out_rows: List[List[Any]] = []
    for raw_row in rows[1:]:
        if csv_path.name == "assessment.csv" and raw_row and raw_row[0] == "Runtime (s)":
            continue
        vals = [c for i, c in enumerate(raw_row) if i != drop_idx]
        parsed: List[Any] = []
        for cell in vals:
            try:
                num = float(cell)
                if math.isnan(num):
                    parsed.append(("nan",))
                else:
                    parsed.append(("num", num) if ("." in cell or "e" in cell.lower()) else ("str", cell))
            except ValueError:
                parsed.append(("str", cell))
        out_rows.append(parsed)
    return header, out_rows


def assert_csv_exact(actual_csv: Path, expected_csv: Path) -> None:
    ah, ar = normalize_csv_table(actual_csv)
    eh, er = normalize_csv_table(expected_csv)
    if ah != eh:
        raise AssertionError(f"{actual_csv.name}: headers {ah} != {eh}")
    if len(ar) != len(er):
        raise AssertionError(f"{actual_csv.name}: row count {len(ar)} != {len(er)}")
    for r_idx, (a_row, e_row) in enumerate(zip(ar, er)):
        if a_row != e_row:
            raise AssertionError(f"{actual_csv.name} row {r_idx}: {a_row} != {e_row}")


def dataframe_to_snapshot(df: pd.DataFrame) -> Dict[str, Any]:
    """Serialize a DataFrame losslessly with explicit NaN/None markers and column dtypes."""
    records: List[Dict[str, Any]] = []
    for row in df.to_dict(orient="records"):
        clean_row: Dict[str, Any] = {}
        for k, v in row.items():
            if v is None or (isinstance(v, float) and math.isnan(v)) or pd.isna(v):
                clean_row[str(k)] = {"__nan__": True}
            elif isinstance(v, (np.floating, float)):
                clean_row[str(k)] = float(v)
            elif isinstance(v, (np.integer, int)) and not isinstance(v, bool):
                clean_row[str(k)] = int(v)
            else:
                clean_row[str(k)] = v
        records.append(clean_row)
    return {
        "columns": [str(c) for c in df.columns],
        "dtypes": {str(c): str(dt) for c, dt in df.dtypes.items()},
        "row_count": int(len(df)),
        "rows": records,
    }


def write_json_gz(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    with gzip.open(path, "wb", compresslevel=9) as fh:
        fh.write(raw)


def read_json_gz(path: Path) -> Any:
    with gzip.open(path, "rb") as fh:
        return json.loads(fh.read().decode("utf-8"))


def query_heatmap_frames(
    tmp_root: Path,
    run_id: str,
    pipeline_id: str,
    config_snapshot: Dict[str, Any],
    run_output_dir: Path,
    queries: List[Tuple[str, int]],
) -> List[Dict[str, Any]]:
    """Invoke ProcessingManager.get_heatmap_frame directly on a completed run directory."""
    runs_dir = run_output_dir.parent
    data_dir = tmp_root / "pm_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    settings = Settings(
        data_dir=data_dir,
        database_url=f"sqlite:///{(data_dir / 'pm.db').as_posix()}",
        storage_root=data_dir / "recordings",
        allowed_storage_roots=[data_dir / "recordings"],
        upload_staging_dir=data_dir / "staging",
        processing_runs_dir=runs_dir,
        mqtt_enabled=False,
    )
    db_mgr = DatabaseManager(settings.database_url)
    db_mgr.create_tables()
    try:
        storage_mgr = StorageManager(db_mgr, settings)
        ws_mgr = WebSocketManager()
        pm = ProcessingManager(db_mgr, settings, storage_mgr, ws_mgr)
        cfg_id = f"cfg-{run_id}"
        with db_mgr.session() as db:
            db.add(
                ProcessingConfigORM(
                    config_id=cfg_id,
                    name="golden",
                    pipeline_id=pipeline_id,
                    config_json=json.dumps(config_snapshot),
                    created_by="golden",
                )
            )
            db.add(
                ProcessingRunORM(
                    run_id=run_id,
                    experiment_id="exp-golden",
                    experiment_label="exp-golden",
                    pipeline_id=pipeline_id,
                    pipeline_version="1.0",
                    config_id=cfg_id,
                    config_snapshot_json=json.dumps(config_snapshot),
                    input_files_json="[]",
                    status="Completed",
                    total_stages=1,
                    completed_stages=1,
                    output_dir=str(run_output_dir),
                )
            )
        results: List[Dict[str, Any]] = []
        for method, frame_idx in queries:
            resp = pm.get_heatmap_frame(run_id, method, frame_idx)
            results.append({"method_arg": method, "frame_index": frame_idx, "response": resp})
        return results
    finally:
        db_mgr.engine.dispose()


def build_pipeline_a_config(*, status_ok: str) -> Dict[str, Any]:
    cfg = copy.deepcopy(get_pipeline_defaults(PIPELINE_A_ID))
    cfg["devices"] = copy.deepcopy(SYNTHETIC_DEVICES)
    cfg["status_ok"] = status_ok
    cfg["reference_start"] = "2026-12-23 12:34:00"
    cfg["reference_end"] = "2026-12-23 12:44:00"
    cfg["analyze_start"] = "2026-12-23 12:44:00"
    cfg["analyze_end"] = "2026-12-23 12:51:00"
    cfg["generate_animation"] = False
    return cfg


def build_pipeline_b_config(
    *,
    mode: str,
    status_ok: str,
    improved_model: str = "excess",
    improved_strategy: str = "soft",
    frequency_ghz: Optional[float] = 2.4,
    run_config_override: Optional[Dict[str, bool]] = None,
) -> Dict[str, Any]:
    cfg = copy.deepcopy(get_pipeline_defaults(PIPELINE_B_ID))
    cfg["devices"] = copy.deepcopy(SYNTHETIC_DEVICES)
    cfg["mode"] = mode
    cfg["status_ok"] = status_ok
    cfg["day"] = "2026-12-23"
    cfg["ref_start"], cfg["ref_end"] = "12:34:00", "12:43:00"
    cfg["empty_start"], cfg["empty_end"] = "12:43:00", "12:44:00"
    cfg["person_start"], cfg["person_end"] = "12:44:00", "12:51:00"
    cfg["improved"]["model"] = improved_model
    cfg["improved"]["strategy"] = improved_strategy
    cfg["improved"]["frequency_ghz"] = frequency_ghz
    cfg["generate_animations"] = False
    if run_config_override:
        cfg["run_config"].update(run_config_override)
    return cfg
