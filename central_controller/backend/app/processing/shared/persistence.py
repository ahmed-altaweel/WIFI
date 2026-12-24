"""Result serialization, artifact persistence, and export utilities."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd


def json_safe(obj: Any) -> Any:
    """Recursively convert numpy/pandas/datetime objects to strict RFC-compliant JSON values."""
    if obj is None:
        return None
    if isinstance(obj, (bool, np.bool_)):
        return bool(obj)
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        v = float(obj)
        return None if (math.isnan(v) or math.isinf(v)) else v
    if isinstance(obj, (pd.Timestamp,)):
        return None if pd.isna(obj) else obj.isoformat()
    if isinstance(obj, (pd.Timedelta,)):
        return None if pd.isna(obj) else obj.total_seconds()
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, np.ndarray):
        return [json_safe(x) for x in obj.tolist()]
    if isinstance(obj, pd.Index):
        return [json_safe(x) for x in obj.tolist()]
    if isinstance(obj, pd.Series):
        return {str(k): json_safe(v) for k, v in obj.items()}
    if isinstance(obj, pd.DataFrame):
        return df_to_records(obj)
    if isinstance(obj, dict):
        return {str(k): json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [json_safe(x) for x in obj]
    try:
        if pd.isna(obj):
            return None
    except Exception:
        pass
    return str(obj) if not isinstance(obj, str) else obj


def df_to_records(df: Optional[pd.DataFrame], max_rows: Optional[int] = None) -> Dict[str, Any]:
    """Convert a DataFrame (preserving index if named or meaningful) to {columns, rows, total_rows}."""
    if df is None:
        return {"columns": [], "rows": [], "total_rows": 0}
    total = len(df)
    view = df.iloc[:max_rows] if max_rows is not None and total > max_rows else df
    reset = view.copy()
    if not isinstance(reset.index, pd.RangeIndex) or reset.index.name is not None:
        reset = reset.reset_index()
    cols = [
        "-".join(map(str, c)) if isinstance(c, tuple) else str(c)
        for c in reset.columns
    ]
    rows: List[Dict[str, Any]] = []
    for rec in reset.itertuples(index=False, name=None):
        rows.append({col: json_safe(val) for col, val in zip(cols, rec)})
    return {"columns": cols, "rows": rows, "total_rows": total}


def matrix_df_to_payload(df: Optional[pd.DataFrame]) -> Dict[str, Any]:
    """Serialize an RX x TX or square matrix DataFrame into {rows, cols, values}."""
    if df is None or df.empty:
        return {"row_labels": [], "col_labels": [], "values": []}
    row_labels = ["-".join(map(str, x)) if isinstance(x, tuple) else str(x) for x in df.index]
    col_labels = ["-".join(map(str, x)) if isinstance(x, tuple) else str(x) for x in df.columns]
    vals = [[json_safe(v) for v in row] for row in df.to_numpy(dtype=float)]
    return {"row_labels": row_labels, "col_labels": col_labels, "values": vals}


def save_stage_json(run_dir: Path, stage_id: str, payload: Dict[str, Any]) -> Path:
    stage_dir = run_dir / stage_id
    stage_dir.mkdir(parents=True, exist_ok=True)
    out_path = stage_dir / "result.json"
    out_path.write_text(json.dumps(json_safe(payload), ensure_ascii=False, indent=2), encoding="utf-8")
    return out_path


def load_stage_json(run_dir: Path, stage_id: str) -> Optional[Dict[str, Any]]:
    path = run_dir / stage_id / "result.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))
