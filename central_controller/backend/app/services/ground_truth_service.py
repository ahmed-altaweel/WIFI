"""Ground Truth CSV builder & validator compatible with Pipeline A (V5) and Pipeline B (Comprehensive)."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Literal, Optional, Tuple

import pandas as pd

GroundTruthFormat = Literal["both", "pipeline_a", "pipeline_b"]


def _parse_utc_timestamp(raw_val: Any) -> pd.Timestamp:
    s = str(raw_val or "").strip()
    if not s:
        raise ValueError("توقيت العلامة المرجعية فارغ.")
    try:
        ts = pd.Timestamp(s)
    except Exception as exc:
        raise ValueError(f"صيغة التوقيت غير صالحة '{s}': {exc}") from exc
    if pd.isna(ts):
        raise ValueError(f"صيغة التوقيت غير صالحة '{s}'.")
    if ts.tzinfo is None:
        ts = ts.tz_localize(timezone.utc)
    else:
        ts = ts.tz_convert(timezone.utc)
    return ts


def _format_utc_iso(ts: pd.Timestamp, *, whole_second: bool = False) -> str:
    if whole_second:
        ts = ts.floor("1s")
        return ts.strftime("%Y-%m-%dT%H:%M:%S+00:00")
    return ts.strftime("%Y-%m-%dT%H:%M:%S.") + f"{ts.microsecond // 1000:03d}+00:00"


def build_ground_truth_csv(
    markers: Iterable[Dict[str, Any]],
    *,
    room_length: float,
    room_width: float,
    export_format: GroundTruthFormat = "both",
    align_step_seconds: Optional[int] = None,
    align_offset_seconds: Optional[int] = None,
    align_reference_utc: Optional[str] = None,
) -> Tuple[bytes, Dict[str, Any]]:
    """Convert raw UTC markers into exact CSV bytes accepted by Pipeline A and/or Pipeline B.

    Guarantees:
    - Zero NaN values across all exported columns.
    - All coordinates validated inside [0, room_length] x [0, room_width].
    - For Pipeline B & Dual ('both') formats: Start is UTC ISO-8601, last-wins deduplication
      on (Start, ID) prevents Pipeline B's duplicated(["Start", "ID"]) failure, and rows are
      sorted monotonically ascending by time per person for Pipeline A's np.interp.
    """
    if not math.isfinite(float(room_length)) or float(room_length) <= 0:
        raise ValueError("يجب أن يكون طول الغرفة أكبر من الصفر.")
    if not math.isfinite(float(room_width)) or float(room_width) <= 0:
        raise ValueError("يجب أن يكون عرض الغرفة أكبر من الصفر.")
    rl = float(room_length)
    rw = float(room_width)

    if export_format not in ("both", "pipeline_a", "pipeline_b"):
        raise ValueError("صيغة التصدير غير مدعومة؛ اختر both أو pipeline_a أو pipeline_b.")

    if align_step_seconds is not None:
        if isinstance(align_step_seconds, bool) or int(align_step_seconds) < 1 or int(align_step_seconds) > 60:
            raise ValueError("خطوة المحاذاة الزمنية يجب أن تكون بين 1 و 60 ثانية.")
        align_step_seconds = int(align_step_seconds)

    ref_str = str(align_reference_utc).strip() if align_reference_utc is not None else ""
    if align_offset_seconds is not None and ref_str:
        raise ValueError("لا يمكن استخدام align_offset_seconds و align_reference_utc معاً.")

    phase_s = 0.0
    if align_offset_seconds is not None:
        if isinstance(align_offset_seconds, bool) or int(align_offset_seconds) < 0 or int(align_offset_seconds) > 59:
            raise ValueError("إزاحة المحاذاة الزمنية يجب أن تكون بين 0 و 59 ثانية.")
        if align_step_seconds is not None:
            phase_s = float(int(align_offset_seconds) % align_step_seconds)
    elif ref_str:
        ref_ts = _parse_utc_timestamp(ref_str)
        if align_step_seconds is not None:
            phase_s = float(int(ref_ts.floor("1s").timestamp()) % align_step_seconds)

    parsed_rows: List[Dict[str, Any]] = []
    for idx, item in enumerate(markers):
        person = str(item.get("person") if item.get("person") is not None else "").strip()
        if not person:
            raise ValueError(f"معرّف الشخص فارغ في العلامة رقم {idx + 1}.")
        if len(person) > 64:
            raise ValueError(f"معرّف الشخص '{person}' طويل جداً.")
        try:
            x = float(item.get("x"))
            y = float(item.get("y"))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"إحداثيات غير صالحة في العلامة رقم {idx + 1}.") from exc
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError(f"إحداثيات غير محدودة (NaN/Inf) في العلامة رقم {idx + 1}.")
        if not (0.0 <= x <= rl) or not (0.0 <= y <= rw):
            raise ValueError(
                f"إحداثيات العلامة ({x}, {y}) خارج حدود الغرفة [0..{rl}] × [0..{rw}]."
            )

        ts_utc = _parse_utc_timestamp(item.get("timestamp_utc"))
        if align_step_seconds is not None:
            epoch_s = ts_utc.timestamp()
            snapped_s = phase_s + math.floor(((epoch_s - phase_s) + align_step_seconds / 2.0) / align_step_seconds) * align_step_seconds
            start_ts = pd.Timestamp(snapped_s, unit="s", tz=timezone.utc)
        else:
            start_ts = ts_utc.floor("1s")

        parsed_rows.append(
            {
                "_seq": idx,
                "_ts_utc": ts_utc,
                "_start_ts": start_ts,
                "time": _format_utc_iso(ts_utc, whole_second=False),
                "person": person,
                "x": round(x, 4),
                "y": round(y, 4),
                "Start": _format_utc_iso(start_ts, whole_second=True),
                "ID": person,
                "X": round(x, 4),
                "Y": round(y, 4),
            }
        )

    if not parsed_rows:
        raise ValueError("لا توجد علامات مرجعية لتصديرها؛ انقر على خريطة الغرفة أولاً.")

    df = pd.DataFrame(parsed_rows)

    if export_format == "pipeline_a":
        df = df.sort_values(["_ts_utc", "person", "_seq"], kind="mergesort")
        out_df = df[["time", "person", "x", "y"]].reset_index(drop=True)
        compat = ["pipeline_a_v5"]
    else:
        # Enforce last-wins deduplication on (Start, ID) so Pipeline B never rejects duplicates,
        # and sort monotonically ascending by Start/time per person for Pipeline A np.interp.
        df = df.sort_values(["_ts_utc", "_seq"], kind="mergesort")
        df = df.drop_duplicates(subset=["Start", "ID"], keep="last")
        df = df.sort_values(["_start_ts", "_ts_utc", "ID"], kind="mergesort")
        if export_format == "pipeline_b":
            out_df = df[["Start", "ID", "X", "Y"]].reset_index(drop=True)
            compat = ["pipeline_b_comprehensive"]
        else:
            # In 'both' mode, ensure 'time' is also strictly non-decreasing per person even after snapping
            df["time"] = df["_ts_utc"].map(lambda t: _format_utc_iso(t, whole_second=False))
            out_df = df[["time", "person", "x", "y", "Start", "ID", "X", "Y"]].reset_index(drop=True)
            compat = ["pipeline_a_v5", "pipeline_b_comprehensive"]

    if out_df.isna().any().any():
        raise ValueError("فشل التحقق الداخلي: يحتوي جدول Ground Truth الناتج على قيم فارغة.")

    csv_text = out_df.to_csv(index=False)
    return csv_text.encode("utf-8"), {
        "rows": int(len(out_df)),
        "columns": list(out_df.columns),
        "compatible_pipelines": compat,
        "csv_content": csv_text,
    }
