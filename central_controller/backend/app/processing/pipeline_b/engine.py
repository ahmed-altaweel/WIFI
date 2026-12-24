"""Exact server-side execution engine for Pipeline B (wifi_localization_analysis_and_tracking.ipynb)."""

from __future__ import annotations

import threading
import time
from time import perf_counter
import warnings
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
import numpy as np
import pandas as pd
from scipy.signal import find_peaks
from scipy.spatial.distance import pdist

from app.processing.pipeline_b.math_core import (
    KEY,
    REQUIRED_COLS,
    SOURCE_FIELDS,
    GeometryContext,
    OnlineTracker,
    Unavailable,
    base_quality,
    build_tracks,
    clustering,
    density_map,
    evaluate_gt,
    evidence,
    extract_improved,
    find_sources_original,
    grid_df,
    heat_from,
    hit_mask,
    independent_links,
    link_stats,
    link_z,
    period_rows,
    phase_df,
    proposed_heat,
    stats,
    subset_df,
    to_polar,
    track_metrics,
    vectors,
    window_table,
)
from app.processing.shared.data_loader import load_experiment_raw_dataframe, parse_nb2_as_time
from app.processing.shared.persistence import df_to_records, json_safe, matrix_df_to_payload, save_stage_json
from app.processing.shared.schemas import PIPELINE_B_STAGES, parse_nb2_period_ts


class PipelineBExecutor:
    """Executes all 21 ordered stages of Pipeline B, preserving exact notebook behavior."""

    def __init__(
        self,
        *,
        run_id: str,
        file_paths: List[Path],
        config: Dict[str, Any],
        output_dir: Path,
        bssid_tx_map: Optional[Dict[str, str]] = None,
        ground_truth_path: Optional[Path] = None,
        cancel_event: Optional[threading.Event] = None,
        on_stage_update: Optional[Callable[[Dict[str, Any]], None]] = None,
    ):
        self.run_id = run_id
        self.file_paths = file_paths
        self.config = config
        self.output_dir = output_dir
        self.bssid_tx_map = bssid_tx_map or {}
        self.ground_truth_path = ground_truth_path
        self.cancel_event = cancel_event or threading.Event()
        self.on_stage_update = on_stage_update

        self.state: Dict[str, Any] = {}
        self.cache: Dict[str, Any] = {}
        self.execution: List[Dict[str, Any]] = []
        self.plots_dir = self.output_dir / "plots"

    def _check_cancel(self) -> None:
        if self.cancel_event.is_set():
            raise InterruptedError("تم إلغاء المعالجة بناءً على طلب المستخدم.")

    def _resolve_run_config(self) -> Dict[str, bool]:
        base_rc = dict(self.config.get("run_config") or {})
        mode = self.config.get("mode", "custom")
        if mode == "custom":
            return base_rc
        base_steps = {"load_data", "preprocessing", "reference_analysis"}
        both_steps = {"original_localization", "improved_localization"}
        modes = {
            "raw": {"load_data", "raw_analysis", "final_report"},
            "original": base_steps | {"original_localization", "final_report"},
            "improved": base_steps | {"improved_localization", "final_report"},
            "compare": base_steps | both_steps | {"localization_comparison", "spatial_analysis", "final_report"},
            "tracks": {"load_data", "offline_tracking", "live_tracking", "final_report"},
            "all": set(base_rc.keys()) | {"final_report"},
        }
        selected = modes.get(mode, set(base_rc.keys()))
        return {k: (k in selected) for k in base_rc}

    def _emit(
        self,
        order: int,
        stage_id: str,
        stage_name: str,
        status: str,
        *,
        reason: str = "",
        started_at: Optional[datetime] = None,
        finished_at: Optional[datetime] = None,
        duration: Optional[float] = None,
        metrics: Optional[Dict[str, Any]] = None,
        artifacts: Optional[Dict[str, Any]] = None,
    ) -> None:
        if self.on_stage_update:
            self.on_stage_update(
                {
                    "stage_order": order,
                    "stage_id": stage_id,
                    "stage_name": stage_name,
                    "status": status,
                    "reason": reason,
                    "started_at": started_at,
                    "finished_at": finished_at,
                    "duration_seconds": duration,
                    "metrics": metrics or {},
                    "artifacts": artifacts or {},
                }
            )

    def _save_fig(self, fig: Any, filename: str) -> str:
        self.plots_dir.mkdir(parents=True, exist_ok=True)
        out = self.plots_dir / filename
        fig.savefig(out, dpi=115, bbox_inches="tight")
        plt.close(fig)
        return f"plots/{filename}"

    def _local_axis(self, ax: Any, tz: str) -> None:
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M:%S", tz=tz))
        ax.tick_params(axis="x", rotation=24)
        ax.set_xlabel(f"Local time ({tz})")

    def _shade(self, ax: Any, periods: Dict[str, Tuple[pd.Timestamp, pd.Timestamp, str]]) -> None:
        for a, b, color in periods.values():
            ax.axvspan(a, b, color=color, alpha=0.09)
            ax.axvline(a, color=color, lw=0.6)
            ax.axvline(b, color=color, lw=0.6)

    def _draw_room(self, ax: Any, geom: GeometryContext, heat: np.ndarray, title: str, vmax: Optional[float] = None) -> Any:
        im = ax.imshow(
            heat,
            origin="lower",
            extent=(0, geom.room_length, 0, geom.room_width),
            cmap="inferno",
            vmin=0,
            vmax=vmax or max(1e-8, float(heat.max())),
        )
        ax.add_patch(Rectangle((0, 0), geom.room_length, geom.room_width, fill=False, edgecolor="#6c7a90", lw=1.4))
        for k, (x, y) in geom.devices.items():
            tx = k.startswith("TX")
            ax.scatter(
                x, y,
                marker="^" if tx else "s",
                s=45 if tx else 115,
                c="#ff9757" if tx else "#44bdff",
                edgecolors="white",
                zorder=6 if tx else 5,
            )
            ax.annotate(
                k, (x, y),
                xytext=(6 if x < geom.room_length else -6, 5 if tx else -10),
                textcoords="offset points",
                ha="left" if x < geom.room_length else "right",
                fontsize=8,
                color="#152c49",
                bbox=dict(facecolor="white", alpha=0.86, pad=0.4, edgecolor="none"),
                zorder=9,
            )
        ax.set(
            xlim=(-0.65, geom.room_length + 0.65),
            ylim=(-0.65, geom.room_width + 0.7),
            xlabel="X (m)",
            ylabel="Y (m)",
            title=title,
        )
        ax.set_xticks(np.arange(0, geom.room_length + 0.01, geom.cell_size))
        ax.set_yticks(np.arange(0, geom.room_width + 0.01, geom.cell_size))
        ax.grid(alpha=0.17)
        return im

    def execute(self, start_from_stage: Optional[str] = None) -> Dict[str, Any]:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.plots_dir.mkdir(parents=True, exist_ok=True)
        cfg = self.config
        run_cfg = self._resolve_run_config()
        tz = str(cfg["tz"])
        day = str(cfg["day"])

        plt.rcParams.update(
            {
                "timezone": tz,
                "axes.spines.top": False,
                "axes.spines.right": False,
                "axes.titleweight": "bold",
                "figure.dpi": 95,
                "font.size": 9,
            }
        )

        ref_start = parse_nb2_period_ts(cfg["ref_start"], day, tz)
        ref_end = parse_nb2_period_ts(cfg["ref_end"], day, tz)
        empty_start = parse_nb2_period_ts(cfg["empty_start"], day, tz)
        empty_end = parse_nb2_period_ts(cfg["empty_end"], day, tz)
        person_start = parse_nb2_period_ts(cfg["person_start"], day, tz)
        person_end = parse_nb2_period_ts(cfg["person_end"], day, tz)
        periods = {
            "REF": (ref_start, ref_end, "#2674b9"),
            "EMPTY": (empty_start, empty_end, "#129969"),
            "PERSON": (person_start, person_end, "#d45739"),
        }
        delta = pd.Timedelta(seconds=int(cfg["window_seconds"]))
        step = pd.Timedelta(seconds=int(cfg["step_seconds"]))

        geom = GeometryContext(
            devices=cfg["devices"],
            room_length=float(cfg["room_length"]),
            room_width=float(cfg["room_width"]),
            cell_size=float(cfg["cell_size"]),
            pixel=float(cfg["pixel"]),
            spatial_sigma=float(cfg["spatial_sigma"]),
        )
        imp = cfg["improved"]
        status_ok = str(cfg.get("status_ok", "detected"))
        rssi_min, rssi_max = float(cfg["rssi_min"]), float(cfg["rssi_max"])
        sigma_floor = float(cfg["sigma_floor"])
        min_readings = int(cfg["min_readings"])
        alpha = float(cfg["alpha"])

        def methods() -> Dict[str, Any]:
            return {v["name"]: v for k, v in self.state.items() if k in ("original_localization", "improved_localization")}

        def no_methods() -> str:
            return "" if methods() else "لا نتائج توطين متاحة"

        def get_windows() -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
            if "windows" not in self.cache:
                self.cache["windows"] = window_table(
                    self.cache["clean_data"], ref_start, person_end, delta, step, geom, min_readings, alpha
                )
            return self.cache["windows"]

        def get_inputs() -> List[Tuple[str, pd.Timestamp, pd.DataFrame, np.ndarray, np.ndarray]]:
            if "inputs" not in self.cache:
                ref_mat = self.cache["ref_matrix"]
                sig_mat = self.cache["sigma_matrix"]
                z_floor = float(cfg["z_floor"])
                att_only = bool(cfg["attenuation_only"])
                streams = []
                for p, series in [("EMPTY", self.cache["empty_windows"]), ("PERSON", self.cache["person_windows"])]:
                    for t, m in series:
                        z = link_z(m, ref_mat, sig_mat, geom.ok_mask)
                        ev, va = vectors(z, geom, z_floor, att_only)
                        streams.append((p, t, z, ev, va))
                self.cache["inputs"] = streams
            streams = self.cache["inputs"]
            for phase_name in ("EMPTY", "PERSON"):
                if not any(v.sum() > 0 for p, t, z, e, v in streams if p == phase_name):
                    raise Unavailable("لا روابط قابلة للقياس في " + phase_name)
            return streams

        def get_reliability() -> Tuple[Dict[pd.Timestamp, np.ndarray], Dict[pd.Timestamp, np.ndarray]]:
            if "reliability" in self.cache:
                return self.cache["reliability"]
            parts = self.cache["parts"]
            clean_data = self.cache["clean_data"]
            ref_vec = self.cache["ref_vec"]
            sig_vec = self.cache["sig_vec"]

            q = link_stats(phase_df(clean_data, periods, "REF")).reindex(geom.use)
            q["REF_SD"] = q["std"]
            completeness = parts["REF"][0].loc[:, geom.use].notna().mean()
            floor = float(imp["sensitivity_floor"])
            base = ((floor + (1 - floor) * base_quality(q, float(imp["target_hz"]), sigma_floor).fillna(0)) * completeness).to_numpy()
            if base.max() <= 0:
                raise Unavailable("نوافذ المرجع غير كافية لتقدير الثقة")

            def normalized(p: str) -> pd.DataFrame:
                return ((parts[p][0] - ref_vec) / sig_vec).loc[:, geom.use]

            cutoff = normalized("REF").abs().quantile(0.99)

            def exceed(p: str) -> pd.DataFrame:
                z = normalized(p).abs()
                return z.gt(cutoff).where(z.notna() & cutoff.notna()).astype(float)

            null = exceed("EMPTY").mean()
            past = exceed("PERSON").expanding().mean().shift(1)
            response = (past - null).clip(0, 1).fillna(0)
            previous: Dict[pd.Timestamp, np.ndarray] = {}
            for p in ("EMPTY", "PERSON"):
                g = normalized(p)
                for j, t in enumerate(g.index):
                    previous[t] = g.iloc[:j].corr(min_periods=6).to_numpy()
            rel = {
                t: base * (1 + float(imp["adapt"]) * response.loc[t].values) if p == "PERSON" else base
                for p, t, *_ in get_inputs()
            }
            self.cache["reliability"] = (rel, previous)
            return rel, previous

        def package_result(name: str, rows: List[Dict[str, Any]], threshold: float, t0: float, first: List[float], **extra: Any) -> Dict[str, Any]:
            src = pd.DataFrame(rows, columns=SOURCE_FIELDS)
            streams = get_inputs()
            idx = pd.DatetimeIndex([t for _, t, *_ in streams], name="Start")
            cnt = src.groupby("Start").size().reindex(idx, fill_value=0)
            counts = pd.DataFrame(
                {
                    "Period": [p for p, *_ in streams],
                    "Sources": cnt,
                    "Valid": [int(v.sum()) for _, _, _, _, v in streams],
                    "Peak": first,
                },
                index=idx,
            )
            return dict(name=name, sources=src, counts=counts, threshold=float(threshold), runtime=time.perf_counter() - t0, **extra)

        def load_truth_optional() -> Optional[pd.DataFrame]:
            if "truth_checked" in self.cache:
                return self.cache["truth"]
            self.cache["truth_checked"] = True
            if not self.ground_truth_path or not self.ground_truth_path.is_file():
                self.cache["truth"] = None
                return None
            gt = pd.read_csv(self.ground_truth_path, dtype={"ID": str})
            if not {"Start", "ID", "X", "Y"}.issubset(gt.columns):
                raise ValueError("يحتاج المرجع إلى Start, ID, X, Y")
            gt["Start"] = parse_nb2_as_time(gt.Start, tz)
            if gt[["Start", "ID", "X", "Y"]].isna().any().any() or gt.duplicated(["Start", "ID"]).any():
                raise ValueError("معرفات متكررة أو قيم مرجعية مفقودة")
            if not (gt.X.between(0, geom.room_length) & gt.Y.between(0, geom.room_width)).all():
                raise ValueError("موقع مرجعي خارج الغرفة")
            keep = gt.Start.isin(pd.date_range(person_start, person_end - delta, freq=step))
            if not keep.any():
                self.cache["truth"] = None
                return None
            self.cache["truth"] = gt.loc[keep]
            return self.cache["truth"]

        def measures(res: Dict[str, Any], include_truth: bool = True) -> Dict[str, Any]:
            s = res["sources"].loc[res["sources"].Period.eq("PERSON")].copy()
            c = res["counts"]
            empty, occupied = [c.loc[c.Period.eq(p)] for p in ("EMPTY", "PERSON")]
            distances, jaccards = [], []
            for _, g in s.groupby("Start"):
                if len(g) > 1:
                    distances.extend(pdist(g[["X", "Y"]].to_numpy(float)))
                    for a, b in combinations(map(set, g.Links), 2):
                        jaccards.append(len(a & b) / len(a | b))
            st: Dict[str, Any] = {
                "Number of Sources": int(len(s)),
                "Mean Peak Score": float(s.Score.mean()) if len(s) else np.nan,
                "Support Links": float(s.Support.mean()) if len(s) else np.nan,
                "Spatial Separation (m)": float(np.mean(distances)) if distances else np.nan,
                "Min separation (m)": float(min(distances, default=np.nan)) if distances else np.nan,
                "Pairs < cluster radius": int(sum(v < float(cfg["cluster_radius"]) for v in distances)),
                "Mean support Jaccard": float(np.mean(jaccards)) if jaccards else np.nan,
                "False Positives": int(empty.Sources.sum()),
                "Empty Detection Rate": float(empty.Sources.gt(0).mean()) if len(empty) else np.nan,
                "Person Detection Rate": float(occupied.Sources.gt(0).mean()) if len(occupied) else np.nan,
                "Multi-peak windows": int(occupied.Sources.gt(1).sum()),
                "Max simultaneous": int(occupied.Sources.max()) if len(occupied) else 0,
                "Runtime (s)": float(res["runtime"]),
            }
            if include_truth:
                truth_df = load_truth_optional()
                if truth_df is not None:
                    st.update(evaluate_gt(s, truth_df, float(imp["gt_gate_m"])))
            return st

        def map_at(res: Dict[str, Any], t: pd.Timestamp) -> np.ndarray:
            _, _, _, e, v = next(item for item in get_inputs() if item[1] == t)
            if res["name"] == "Original":
                W = geom.original_weights()
                return heat_from(e, v, W, geom.XX.shape, float(cfg["den_reg"]))
            W = geom.weights(res["model"], res["width"], imp.get("frequency_ghz"))
            rel_dict, _ = get_reliability()
            return proposed_heat(W, e, v, rel_dict[t], geom.XX.shape, float(cfg["den_reg"]))

        # ---- Stage Handlers ----

        def st_load_data() -> Tuple[Any, Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
            raw, load_report = load_experiment_raw_dataframe(
                self.file_paths,
                known_devices=geom.devices,
                bssid_tx_map=self.bssid_tx_map,
                auto_adapt_receiver_schema=bool(cfg.get("auto_adapt_receiver_schema", True)),
                normalize_device_ids=bool(cfg.get("normalize_device_ids", True)),
                resolve_bssid_from_session=bool(cfg.get("resolve_bssid_from_session", True)),
            )
            absent = set(REQUIRED_COLS) - set(raw.columns)
            if absent:
                raise ValueError("أعمدة ناقصة: " + str(sorted(absent)))
            if raw.empty:
                raise Unavailable("ملف بلا صفوف")
            d = raw.copy()
            d["Scan_Start"] = parse_nb2_as_time(raw.Scan_Start, tz)
            d["RSSI_dBm"] = pd.to_numeric(raw.RSSI_dBm, errors="coerce").replace([np.inf, -np.inf], np.nan)
            self.cache["raw"] = raw
            self.cache["typed"] = d

            in_range = int(d.Scan_Start.between(ref_start, person_end, inclusive="left").sum())
            invalid_time = int(d.Scan_Start.isna().sum())
            missing_rssi = int(d.RSSI_dBm.isna().sum())
            unknown_dev = int((~(d.Receiver.isin(geom.rx) & d.Transmitter.isin(geom.tx))).sum())
            dtypes_table = pd.DataFrame({"Column": raw.columns, "Type": raw.dtypes.astype(str).values, "Missing": raw.isna().sum().values})
            pair_counts = raw.groupby(KEY, dropna=False).size().unstack(fill_value=0)
            status_vc = raw.Status.value_counts(dropna=False).rename_axis("Status").reset_index(name="Count")

            metrics = {
                "rows": int(len(raw)),
                "columns_count": int(len(raw.columns)),
                "invalid_time": invalid_time,
                "missing_rssi": missing_rssi,
                "unknown_devices": unknown_dev,
                "rows_in_experiment_window": in_range,
                "time_min": d.Scan_Start.min(),
                "time_max": d.Scan_Start.max(),
            }
            payload = {
                "loading_report": load_report,
                "summary": metrics,
                "dtypes": df_to_records(dtypes_table),
                "status_counts": df_to_records(status_vc),
                "pair_counts_matrix": matrix_df_to_payload(pair_counts),
                "sample_head": df_to_records(raw.head(15)),
            }
            return raw, metrics, payload, {}

        def st_raw_analysis() -> Tuple[Any, Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
            d: pd.DataFrame = self.cache["typed"]
            raw: pd.DataFrame = self.cache["raw"]
            q = link_stats(d)
            period_stats_df = pd.DataFrame(
                {"All": stats(d.RSSI_dBm), **{p: stats(phase_df(d, periods, p).RSSI_dBm) for p in periods}}
            ).T
            times = d.Scan_Start.dropna().sort_values()
            seconds = times.dt.floor("s").value_counts().sort_index()
            gaps = times.diff().dt.total_seconds().dropna()

            rx = d.groupby("Receiver", dropna=False).RSSI_dBm.agg(["size", "count", "mean", "std"])
            rx["Missing"] = rx["size"] - rx["count"]
            rx["NonDetected"] = d.Status.ne(status_ok).groupby(d.Receiver, dropna=False).sum()
            dur_s = max((times.max() - times.min()).total_seconds(), 1.0) if len(times) else 1.0
            rx["Rate_Hz"] = d.groupby("Receiver").Scan_Start.count() / dur_s
            rx["MaxGap_s"] = d.sort_values("Scan_Start").groupby("Receiver").Scan_Start.diff().dt.total_seconds().groupby(d.Receiver).max()
            totals = q.groupby(level=0)[["Repeats", "Pairs"]].sum()
            rx["Repeated"] = totals.Repeats / totals.Pairs.replace(0, np.nan)
            core = rx.reindex(geom.rx)
            spread = (core - core.median()).abs()
            flags = (spread > 3 * 1.4826 * spread.median()) & core.notna()

            x = d.RSSI_dBm
            group = d.groupby(KEY, dropna=False).RSSI_dBm
            med = group.transform("median")
            lo, hi = [group.transform("quantile", v) for v in (0.25, 0.75)]
            mad = (x - med).abs().groupby([d[k] for k in KEY], dropna=False).transform("median")
            out = pd.DataFrame(
                {
                    "IQR": (x < lo - 1.5 * (hi - lo)) | (x > hi + 1.5 * (hi - lo)),
                    "Z": (x - group.transform("mean")).abs() / group.transform("std").replace(0, np.nan) > 3,
                    "MAD": 0.67449 * (x - med).abs() / mad.replace(0, np.nan) > 3.5,
                }
            )
            suspect = (
                d.Scan_Start.isna()
                | (~x.between(rssi_min, rssi_max, inclusive="neither") & d.Status.eq(status_ok))
                | (x.isna() & raw.RSSI_dBm.notna())
            )
            out["RecordingCheck"] = suspect
            events = d[KEY + ["Scan_Start", "RSSI_dBm", "Status"]].join(out).loc[out.any(axis=1)].copy()
            events["PossibleSignalChange"] = ~events.RecordingCheck & events.Status.eq(status_ok)

            out_summary = pd.DataFrame({"Count": out.sum(), "Pct_numeric": out.sum() * 100 / max(1, x.count())})
            event_counts = events.groupby(KEY, dropna=False)[out.columns.tolist()].sum() if not events.empty else pd.DataFrame()

            # Plot overview
            fig, axes = plt.subplots(2, 2, figsize=(14, 8), layout="constrained")
            if len(seconds):
                axes[0, 0].vlines(seconds.index, 0, seconds, color="#126b86", lw=1)
                self._local_axis(axes[0, 0], tz)
            axes[0, 0].set_title("Scans per second")
            if len(gaps):
                axes[0, 1].hist(gaps, bins=45, log=True, color="#297d82")
            axes[0, 1].set(xlabel="Time between rows (s)", ylabel="Count", title="Inter-row gaps")
            if d.RSSI_dBm.notna().any():
                axes[1, 0].hist(d.RSSI_dBm.dropna(), bins=45, color="#246988")
            axes[1, 0].set(xlabel="Raw RSSI (dBm)", ylabel="Count", title="Raw RSSI Distribution")
            if not q.empty:
                q["Repeated"].head(20).plot.bar(ax=axes[1, 1], color="#3479a1", title="Top Repeated Links", fontsize=7)
            p_raw = self._save_fig(fig, "raw_overview.png")

            # Histogram data for interactive chart
            rssi_vals = d.RSSI_dBm.dropna().to_numpy(float)
            hist_counts, hist_edges = np.histogram(rssi_vals, bins=30) if len(rssi_vals) else (np.array([]), np.array([]))

            metrics = {
                "total_links_observed": int(len(q)),
                "overall_repeat_ratio": float(q.Repeats.sum() / q.Pairs.sum()) if q.Pairs.sum() else None,
                "flagged_receivers": flags.index[flags.any(axis=1)].tolist(),
                "absent_receivers": core.index[core["size"].isna()].tolist(),
                "outlier_counts": {k: int(v) for k, v in out.sum().items()},
            }
            payload = {
                "summary": metrics,
                "period_stats": df_to_records(period_stats_df),
                "link_stats": df_to_records(q),
                "receiver_stats": df_to_records(rx),
                "receiver_flags": df_to_records(flags),
                "outlier_summary": df_to_records(out_summary),
                "outlier_by_link": df_to_records(event_counts),
                "outlier_events_sample": df_to_records(events.head(50)),
                "rssi_histogram": {"counts": hist_counts.tolist(), "edges": hist_edges.tolist()},
                "scans_per_second": [{"t": t.isoformat(), "count": int(c)} for t, c in list(seconds.items())[:400]],
            }
            res = dict(links=q, receivers=rx, events=events, seconds=seconds, gaps=gaps)
            return res, metrics, payload, {"raw_overview_png": p_raw}

        def st_signal_analysis() -> Tuple[Any, Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
            d = subset_df(self.cache["typed"], ref_start, person_end)
            valid = d.dropna(subset=["RSSI_dBm"])
            if valid.empty:
                raise Unavailable("لا قيم عددية مرتبطة بزمن التجربة")
            rows = []
            series_sample: Dict[str, Any] = {}
            artifacts: Dict[str, Any] = {}
            for r in geom.rx:
                fig, axs = plt.subplots(max(1, len(geom.tx)), 1, figsize=(13, max(4, 1.8 * len(geom.tx))), sharex=True, layout="constrained", squeeze=False)
                for t, ax in zip(geom.tx, axs[:, 0]):
                    s = valid.loc[(valid.Receiver == r) & (valid.Transmitter == t)].set_index("Scan_Start").RSSI_dBm.sort_index(kind="stable")
                    self._shade(ax, periods)
                    ax.set_ylabel(f"{t} (dBm)")
                    ax.set_xlim(ref_start, person_end)
                    if s.empty:
                        ax.text(0.5, 0.5, "No samples", transform=ax.transAxes, ha="center")
                        continue
                    roll = s.rolling(delta, min_periods=1)
                    f = pd.DataFrame(dict(RSSI=s, RollingMean=roll.mean(), RollingStd=roll.std(), Diff=s.diff(), AbsDiff=s.diff().abs()))
                    ref_m = s[(s.index >= ref_start) & (s.index < ref_end)].mean()
                    ax.plot(s.index, s.values, ".", color="#788695", ms=2)
                    ax.plot(s.index, f.RollingMean, color="black", lw=1)
                    if pd.notna(ref_m):
                        ax.axhline(ref_m, color="tab:blue", ls="--")
                    peaks, _ = find_peaks(
                        f.AbsDiff.fillna(0).values,
                        height=max(sigma_floor, 3 * f.AbsDiff.median()) if len(s) > 1 else sigma_floor,
                    )
                    rows.append(
                        dict(
                            Link=f"{r}-{t}",
                            Variance=s.var(),
                            MAD=(s - s.median()).abs().median(),
                            MeanAbs=f.AbsDiff.mean(),
                            Jumps=len(peaks),
                            RefMean=ref_m,
                            **{p + "_SD": s[(s.index >= a) & (s.index < b)].std() for p, (a, b, _) in periods.items()},
                        )
                    )
                    # Downsample for interactive UI chart (max 250 points per link)
                    stride = max(1, len(f) // 250)
                    f_sub = f.iloc[::stride]
                    series_sample[f"{r}-{t}"] = {
                        "t": [ts_i.isoformat() for ts_i in f_sub.index],
                        "rssi": [json_safe(v) for v in f_sub.RSSI],
                        "rolling_mean": [json_safe(v) for v in f_sub.RollingMean],
                        "rolling_std": [json_safe(v) for v in f_sub.RollingStd],
                        "ref_mean": json_safe(ref_m),
                    }
                self._local_axis(axs[-1, 0], tz)
                fig.suptitle(f"{r} / Samples · rolling mean · REF mean")
                artifacts[f"signal_{r}"] = self._save_fig(fig, f"signal_{r}.png")

            report = pd.DataFrame(rows)
            metrics = {
                "links_analyzed": int(len(report)),
                "total_jumps": int(report["Jumps"].sum()) if not report.empty else 0,
                "out_of_range_rows": int(len(self.cache["typed"]) - len(d)),
                "missing_value_rows": int(len(d) - len(valid)),
            }
            payload = {
                "summary": metrics,
                "report": df_to_records(report),
                "periods": {p: {"start": a.isoformat(), "end": b.isoformat(), "color": c} for p, (a, b, c) in periods.items()},
                "series": series_sample,
            }
            return (series_sample, report), metrics, payload, artifacts

        def st_link_quality() -> Tuple[Any, Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
            d = subset_df(self.cache["typed"], ref_start, person_end)
            if d.empty:
                raise Unavailable("لا قراءات في زمن التجربة")
            q = link_stats(d).reindex(geom.cols)
            for p in periods:
                group = phase_df(d, periods, p).groupby(KEY).RSSI_dBm
                q[p + "_SD"], q[p + "_mean"] = group.std(), group.mean()
            q["Contrast"] = ((q.PERSON_mean - q.REF_mean).abs() - (q.EMPTY_mean - q.REF_mean).abs()) / q.REF_SD.clip(lower=sigma_floor)
            boost = q.Contrast.clip(lower=0)
            q["Base"] = base_quality(q, float(imp["target_hz"]), sigma_floor)
            q["Quality"] = q.Base * (1 + boost / (1 + boost)) / 2
            q = q.sort_values("Quality", ascending=False)

            fig, axs = plt.subplots(4, 1, figsize=(15, 9), sharex=True, layout="constrained")
            for ax, k in zip(axs, ["Repeated", "Update_Hz", "Unique", "Contrast"]):
                ax.bar(range(len(q)), q[k].fillna(0), color="#167872")
                ax.set_ylabel(k)
            axs[-1].set_xticks(range(len(q)), ["-".join(k) for k in q.index], rotation=65)
            fig.suptitle("Raw links · ranked by quality and sensitivity")
            p_qual = self._save_fig(fig, "link_quality.png")

            metrics = {
                "ranked_links": int(q["Quality"].notna().sum()),
                "top_link": "-".join(q.index[0]) if len(q) else None,
                "top_quality": json_safe(q["Quality"].iloc[0]) if len(q) else None,
                "mean_quality": json_safe(q["Quality"].mean()),
            }
            payload = {"summary": metrics, "table": df_to_records(q)}
            return q, metrics, payload, {"link_quality_png": p_qual}

        def st_preprocessing() -> Tuple[Any, Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
            d = self.cache["typed"].copy()
            raw = self.cache["raw"]
            records: List[Tuple[str, int, int]] = [("الخام", len(d), 0)]

            def keep(mask: pd.Series, reason: str) -> None:
                nonlocal d
                before = len(d)
                d = d.loc[mask].copy()
                records.append((reason, len(d), before - len(d)))

            keep(d.Scan_Start.notna(), "وقت صالح")
            keep(d.Status.eq(status_ok), status_ok)
            keep(d.RSSI_dBm.notna(), "قراءة عددية منتهية")
            keep(d.RSSI_dBm.between(rssi_min, rssi_max, inclusive="neither"), "داخل حدود الإشارة")
            keep(d.Receiver.isin(geom.rx) & d.Transmitter.isin(geom.tx), "أجهزة معرّفة")
            missing_scan_id = int(d.Scan_ID.isna().sum())
            keep(~d.duplicated(KEY + ["Scan_Start", "Scan_ID"]), "مفتاح مسح فريد")
            d = d.sort_values("Scan_Start").reset_index(drop=True)
            records.append(("ترتيب زمني", len(d), 0))
            audit = pd.DataFrame(records, columns=["الخطوة", "المتبقي", "المستبعد"])
            assert len(raw) == len(d) + int(audit["المستبعد"].sum())
            counts = pd.DataFrame({p: phase_df(d, periods, p).groupby(KEY).size().reindex(geom.cols, fill_value=0) for p in periods})
            if d.empty:
                raise Unavailable("لم تبق أي صفوف بعد التنظيف")
            self.cache["clean_data"] = d

            metrics = {
                "raw_rows": int(len(raw)),
                "clean_rows": int(len(d)),
                "removed_rows": int(len(raw) - len(d)),
                "missing_scan_id_before_dedup": missing_scan_id,
                "clean_outside_periods": int(len(d) - counts.sum().sum()),
                "period_totals": {p: int(counts[p].sum()) for p in periods},
            }
            payload = {
                "summary": metrics,
                "audit": df_to_records(audit),
                "period_counts": df_to_records(counts),
                "ref_count_matrix": matrix_df_to_payload(counts["REF"].unstack().reindex(index=geom.rx, columns=geom.tx)),
            }
            return (d, audit, counts), metrics, payload, {}

        def _waterfall_fig(table: pd.DataFrame, title: str, cmap: str, filename: str, lo: Optional[float] = None, hi: Optional[float] = None) -> str:
            fig, ax = plt.subplots(figsize=(15, 7), layout="constrained")
            if len(table) > 0:
                dt = int(cfg["step_seconds"]) / 120.0
                x = (table.index - ref_start).total_seconds() / 60.0
                im = ax.imshow(
                    table.to_numpy(float).T,
                    aspect="auto",
                    cmap=cmap,
                    vmin=lo,
                    vmax=hi,
                    interpolation="nearest",
                    extent=[x[0] - dt, x[-1] + dt, len(table.columns), 0],
                )
                for p, (a, b, c) in periods.items():
                    v = (a - ref_start).total_seconds() / 60.0
                    ax.axvline(v, color=c)
                    ax.text(v + 0.02, -0.45, p, color=c)
                fig.colorbar(im, ax=ax, shrink=0.75)
            ax.set_yticks(np.arange(len(table.columns)) + 0.5, ["-".join(k) for k in table.columns], fontsize=8)
            ax.set(title=title, xlabel="Window start · minutes from REF")
            ax.title.set_y(1.04)
            return self._save_fig(fig, filename)

        def st_window_analysis() -> Tuple[Any, Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
            m, s, c = get_windows()
            summary = pd.DataFrame(
                {
                    "Insufficient": (c < min_readings).sum(),
                    "Empty": (c == 0).sum(),
                    "Mean_n": c.mean(),
                    "Mean_dBm": m.mean(),
                    "Mean_SD_dB": s.mean(),
                }
            )
            min_valid_links = int(cfg["min_valid_links"])
            valid = m.loc[:, geom.use].count(axis=1)
            gaps = valid[valid >= min_valid_links].index.to_series().diff().dt.total_seconds()
            gap_df = gaps[gaps > int(cfg["step_seconds"])].rename("Gap_s").to_frame()

            artifacts = {
                "mean_waterfall": _waterfall_fig(m, "Mean RSSI (dBm)", "viridis", "windows_mean.png"),
                "sd_waterfall": _waterfall_fig(s, "Within-window SD (dB)", "viridis", "windows_sd.png"),
                "count_waterfall": _waterfall_fig(c, "Readings per window", "viridis", "windows_count.png"),
            }
            metrics = {
                "total_windows": int(len(m)),
                "below_min_valid_links": int((valid < min_valid_links).sum()),
                "mean_valid_links": round(float(valid.mean()), 2) if len(valid) else 0.0,
                "gap_count": int(len(gap_df)),
            }
            payload = {
                "summary": metrics,
                "link_summary": df_to_records(summary),
                "gaps": df_to_records(gap_df),
                "valid_series": [{"t": t.isoformat(), "valid": int(v)} for t, v in valid.items()],
                "mean_matrix": matrix_df_to_payload(m),
                "count_matrix": matrix_df_to_payload(c),
            }
            return summary, metrics, payload, artifacts

        def st_reference_analysis() -> Tuple[Any, Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
            m, s, c = get_windows()
            clean_data = self.cache["clean_data"]
            parts: Dict[str, Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]] = {}
            for p, (a, b, _) in periods.items():
                sel = tuple(period_rows(tab, periods, p, delta) for tab in (m, s, c))
                expected_idx = pd.date_range(a, b - delta, freq=step)
                parts[p] = sel if sel[0].index.equals(expected_idx) else window_table(
                    clean_data, a, b, delta, step, geom, min_readings, alpha
                )
            g = phase_df(clean_data, periods, "REF").groupby(KEY).RSSI_dBm
            ref_vec = g.mean().where(g.count() >= min_readings).reindex(geom.cols)
            noise = parts["REF"][0].std(ddof=1)
            fallback = noise.reindex(geom.use).median() if noise.reindex(geom.use).notna().any() else np.nan
            if not np.isfinite(fallback) or not ref_vec.loc[geom.use].notna().any():
                raise Unavailable("لا يوجد مرجع وضوضاء كافيان. افحص اليوم والتوقيت وكثافة القراءات")
            sig_vec = noise.fillna(fallback).clip(lower=sigma_floor)
            ref_matrix = grid_df(ref_vec, geom.rx, geom.tx)
            sigma_matrix = grid_df(sig_vec, geom.rx, geom.tx)

            self.cache["parts"] = parts
            self.cache["ref_vec"] = ref_vec
            self.cache["sig_vec"] = sig_vec
            self.cache["ref_matrix"] = ref_matrix
            self.cache["sigma_matrix"] = sigma_matrix
            self.cache["empty_windows"] = [(t, grid_df(v, geom.rx, geom.tx)) for t, v in parts["EMPTY"][0].iterrows()]
            self.cache["person_windows"] = [(t, grid_df(v, geom.rx, geom.tx)) for t, v in parts["PERSON"][0].iterrows()]

            metrics = {
                "colocated_excluded": [f"{r}-{t}" for r, t in geom.all_pairs if (r, t) not in geom.links],
                "noise_imputed_count": int(noise.loc[geom.use].isna().sum()),
                "noise_median_fallback_dB": round(float(fallback), 4),
                "valid_reference_links": int(ref_vec.loc[geom.use].count()),
                "empty_windows": int(len(self.cache["empty_windows"])),
                "person_windows": int(len(self.cache["person_windows"])),
            }
            payload = {
                "summary": metrics,
                "ref_matrix": matrix_df_to_payload(ref_matrix),
                "sigma_matrix": matrix_df_to_payload(sigma_matrix),
                "ok_mask_matrix": matrix_df_to_payload(geom.ok_mask.astype(float)),
                "rx_mean_sigma": {str(k): json_safe(v) for k, v in sigma_matrix.where(geom.ok_mask).mean(axis=1).items()},
            }
            return (ref_vec, sig_vec, parts), metrics, payload, {}

        def st_detection_analysis() -> Tuple[Any, Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
            ref_mat = self.cache["ref_matrix"]
            sig_mat = self.cache["sigma_matrix"]
            parts = self.cache["parts"]
            ref_vec = self.cache["ref_vec"]
            sig_vec = self.cache["sig_vec"]
            z_thr = float(cfg["z_threshold"])
            z_fl = float(cfg["z_floor"])
            att = bool(cfg["attenuation_only"])
            min_hits = int(cfg["min_hits"])
            min_valid = int(cfg["min_valid_links"])

            def summarize(period: str, win_list: List[Tuple[pd.Timestamp, pd.DataFrame]]) -> pd.DataFrame:
                rows = []
                for t, m in win_list:
                    z = link_z(m, ref_mat, sig_mat, geom.ok_mask)
                    valid_n = int(z.notna().sum().sum())
                    hits_n = int(hit_mask(z, z_thr, att).sum().sum())
                    rows.append(
                        {
                            "Start": t,
                            "Period": period,
                            "Valid": valid_n,
                            "Hits": hits_n,
                            "Detected": bool(valid_n >= min_valid and hits_n >= min_hits),
                            "Evidence": float(evidence(z, z_fl, att).sum().sum()),
                        }
                    )
                return pd.DataFrame(rows)

            result = pd.concat(
                [summarize("EMPTY", self.cache["empty_windows"]), summarize("PERSON", self.cache["person_windows"])],
                ignore_index=True,
            )
            result["Eligible"] = result.Valid >= min_valid
            result["Conditional"] = result.Detected.where(result.Eligible).astype(float)
            summary = result.groupby("Period").agg(
                Windows=("Start", "size"),
                Eligible=("Eligible", "sum"),
                Detected=("Detected", "sum"),
                Rate=("Detected", "mean"),
                Conditional=("Conditional", "mean"),
                MeanHits=("Hits", "mean"),
                MeanValid=("Valid", "mean"),
                MeanEvidence=("Evidence", "mean"),
            )
            z_means = {p: ((parts[p][0] - ref_vec) / sig_vec).loc[:, geom.use].mean() for p in ["EMPTY", "PERSON"]}
            links_df = pd.DataFrame(z_means)
            links_df["Shift"] = links_df.PERSON - links_df.EMPTY

            fig, axs = plt.subplots(1, 3, figsize=(15, 4), layout="constrained")
            for ax, key, limit in zip(axs, ["Hits", "Evidence", "Valid"], [min_hits, None, min_valid]):
                for p, g in result.groupby("Period"):
                    ax.plot(g.Start, g[key], ".-", ms=3, label=p, color=periods[p][2])
                if limit is not None:
                    ax.axhline(limit, ls="--", color="k")
                ax.legend()
                ax.set_title(key)
                self._local_axis(ax, tz)
            p_det = self._save_fig(fig, "detection_curves.png")

            self.cache["detection_result"] = (result, summary, links_df)
            metrics = {
                "empty_false_alarm_rate": json_safe(summary.loc["EMPTY", "Rate"]) if "EMPTY" in summary.index else None,
                "person_detection_rate": json_safe(summary.loc["PERSON", "Rate"]) if "PERSON" in summary.index else None,
                "empty_mean_evidence": json_safe(summary.loc["EMPTY", "MeanEvidence"]) if "EMPTY" in summary.index else None,
                "person_mean_evidence": json_safe(summary.loc["PERSON", "MeanEvidence"]) if "PERSON" in summary.index else None,
            }
            payload = {
                "summary": metrics,
                "period_summary": df_to_records(summary),
                "windows": df_to_records(result),
                "links_shift": df_to_records(links_df.sort_values("Shift")),
                "empty_z_matrix": matrix_df_to_payload(grid_df(z_means["EMPTY"], geom.rx, geom.tx)),
                "person_z_matrix": matrix_df_to_payload(grid_df(z_means["PERSON"], geom.rx, geom.tx)),
            }
            return (result, summary, links_df), metrics, payload, {"detection_png": p_det}

        def st_diagnostics() -> Tuple[Any, Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
            if not run_cfg.get("signal_analysis", True):
                raise Unavailable("تحليلات الإشارة معطّلة")
            m, s, _ = get_windows()
            ref_vec = self.cache["ref_vec"]
            sig_vec = self.cache["sig_vec"]
            parts = self.cache["parts"]
            z = (m - ref_vec) / sig_vec
            jitter = s / parts["REF"][1].median().clip(lower=0.5)

            artifacts = {
                "shift_waterfall": _waterfall_fig(z.loc[:, geom.use], "Mean shift (sigma units)", "RdBu_r", "diag_shift.png", -4, 4),
                "jitter_waterfall": _waterfall_fig(jitter.loc[:, geom.use], "Jitter ratio", "magma", "diag_jitter.png", 0, 4),
            }
            report = pd.DataFrame(index=geom.use)
            for name, table in [("Shift", z.abs()), ("Jitter", jitter)]:
                threshold = period_rows(table, periods, "REF", delta).quantile(0.99)
                for p in ("EMPTY", "PERSON"):
                    g = period_rows(table, periods, p, delta)
                    report[name + "_" + p] = g.gt(threshold).where(g.notna() & threshold.notna()).mean()
                report[name + " Score"] = report[name + "_PERSON"] - report[name + "_EMPTY"]
            for p in periods:
                report[p + "_mean"] = parts[p][0].mean()
                report[p + "_SD"] = parts[p][1].mean()
            report["Delta_dB"] = report.PERSON_mean - report.EMPTY_mean
            score_cols = ["Shift Score", "Jitter Score"]
            report["Best"] = report[score_cols].max(axis=1)
            ranked = report.sort_values("Best", ascending=False)

            corr = period_rows(z, periods, "PERSON", delta).corr(min_periods=3)
            fig_c, ax_c = plt.subplots(figsize=(10, 9), layout="constrained")
            labels_c = ["-".join(k) for k in geom.all_pairs]
            fig_c.colorbar(ax_c.imshow(corr, cmap="RdBu_r", vmin=-1, vmax=1), ax=ax_c, shrink=0.7)
            ax_c.set_xticks(range(len(labels_c)), labels_c, rotation=90, fontsize=7)
            ax_c.set_yticks(range(len(labels_c)), labels_c, fontsize=7)
            ax_c.set_title("PERSON · correlation of window shifts")
            artifacts["corr_png"] = self._save_fig(fig_c, "diag_correlation.png")

            W = geom.original_weights()
            coverage = (W >= float(cfg["support_weight"])).sum(axis=0)
            fig_s, axs_s = plt.subplots(1, 4, figsize=(20, 6), layout="constrained")
            fig_s.colorbar(self._draw_room(axs_s[0], geom, coverage, "Geometric coverage"), ax=axs_s[0], shrink=0.65)
            self._draw_room(axs_s[1], geom, coverage * 0, "Link response")
            for k, v in report.Best.dropna().clip(lower=0).items():
                axs_s[1].plot(*np.array([geom.devices[j] for j in k]).T, color=plt.cm.autumn_r(v), lw=0.5 + 5 * v, alpha=0.25 + 0.75 * v)
            den = W.sum(axis=0)
            den_reg = float(cfg["den_reg"])
            heat_maps = {}
            for ax_i, name in zip(axs_s[2:], score_cols):
                val = report[name].clip(lower=0).fillna(0).to_numpy(dtype=float)
                heat = np.einsum("i,ijk->jk", val, W) / (den + den_reg * den.max())
                heat_maps[name] = heat.tolist()
                fig_s.colorbar(self._draw_room(ax_i, geom, heat, name), ax=ax_i, shrink=0.65)
            artifacts["spatial_diag_png"] = self._save_fig(fig_s, "diag_spatial.png")

            reciprocal = {}
            for a, b in combinations(range(1, 5), 2):
                keys = [(f"RX{a}", f"TX{b}"), (f"RX{b}", f"TX{a}")]
                if all(k in parts["PERSON"][0].columns for k in keys):
                    reciprocal[f"{a}-{b}"] = json_safe(parts["PERSON"][0][keys].corr(min_periods=3).iat[0, 1])

            metrics = {
                "blind_pct": round(float((coverage == 0).mean()), 4),
                "single_link_pct": round(float((coverage == 1).mean()), 4),
                "top_diagnostic_link": "-".join(ranked.index[0]) if len(ranked) else None,
                "reciprocal_correlations": reciprocal,
            }
            payload = {
                "summary": metrics,
                "ranked_links": df_to_records(ranked),
                "correlation_matrix": matrix_df_to_payload(corr),
                "coverage_grid": {"xs": geom.xs.tolist(), "ys": geom.ys.tolist(), "values": coverage.tolist()},
                "response_heatmaps": heat_maps,
                "room": {"length": geom.room_length, "width": geom.room_width, "devices": geom.devices},
            }
            return dict(report=report, corr=corr, coverage=coverage, jitter=jitter, shift=z), metrics, payload, artifacts

        def _components(method: str) -> Tuple[Any, Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
            from sklearn.decomposition import NMF, PCA

            parts = self.cache["parts"]
            z = ((parts["PERSON"][0] - self.cache["ref_vec"]) / self.cache["sig_vec"]).loc[:, geom.use]
            usable = z.loc[:, (z.notna().mean() >= 0.7) & (z.std() > 0)].dropna()
            k = min(int(imp["components"]), len(usable) - 1, usable.shape[1])
            if k < 1:
                raise Unavailable("لا تكفي المشاهدات المشتركة")
            if method == "PCA":
                model = PCA(k, svd_solver="full")
                scores = model.fit_transform(usable.to_numpy())
                extra_m = {"explained_variance_ratio": [round(float(v), 5) for v in model.explained_variance_ratio_]}
            else:
                model = NMF(k, init="nndsvda", max_iter=int(imp["nmf_iterations"]), random_state=42)
                scores = model.fit_transform(usable.abs().to_numpy())
                if model.n_iter_ >= model.max_iter:
                    raise Unavailable("بلغ NMF حد التكرار. لا تعتمد المكونات قبل التحقق من التقارب")
                extra_m = {"reconstruction_err": round(float(model.reconstruction_err_), 4), "n_iter": int(model.n_iter_)}

            fig, axs = plt.subplots(2, 1, figsize=(14, 6.5), layout="constrained")
            axs[0].plot(usable.index, scores)
            axs[0].legend([f"C{i+1}" for i in range(k)], ncol=k)
            axs[0].set_title(f"{method} · temporal scores")
            self._local_axis(axs[0], tz)
            fig.colorbar(axs[1].imshow(model.components_, aspect="auto", cmap="RdBu_r" if method == "PCA" else "viridis"), ax=axs[1])
            axs[1].set_xticks(range(usable.shape[1]), ["-".join(j) for j in usable], rotation=70)
            axs[1].set_yticks(range(k), [f"C{i+1}" for i in range(k)])
            p_png = self._save_fig(fig, f"{method.lower()}_components.png")

            scores_df = pd.DataFrame(scores, index=usable.index, columns=[f"C{i+1}" for i in range(k)])
            comp_df = pd.DataFrame(model.components_, columns=["-".join(c) for c in usable.columns], index=[f"C{i+1}" for i in range(k)])
            metrics = {
                "components": int(k),
                "excluded_links": int(z.shape[1] - usable.shape[1]),
                "excluded_windows": int(len(z) - len(usable)),
                **extra_m,
            }
            payload = {
                "summary": metrics,
                "scores": df_to_records(scores_df),
                "components_matrix": matrix_df_to_payload(comp_df),
            }
            return (scores_df, comp_df), metrics, payload, {f"{method.lower()}_png": p_png}

        def st_original_loc() -> Tuple[Any, Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
            streams = get_inputs()
            t0 = perf_counter()
            W = geom.original_weights()
            den_reg = float(cfg["den_reg"])
            min_peak_floor = float(cfg["min_peak_floor"])
            peak_margin = float(cfg["peak_margin"])

            peaks, cands, rows = [], [], []
            for p, t, z, ev, va in streams:
                if p != "EMPTY":
                    continue
                heat = heat_from(ev, va, W, geom.XX.shape, den_reg)
                peaks.append(float(heat.max()))
                if peaks[-1] >= min_peak_floor:
                    cands.append((t, z, heat))
            threshold = max(float(np.percentile(peaks, 99)) * peak_margin, min_peak_floor)
            for t, z, h in cands:
                for rank, s in enumerate(find_sources_original(z, threshold, geom, W, cfg, h), 1):
                    rows.append(dict(Start=t, Period="EMPTY", Rank=rank, **s))
            for p, t, z, ev, va in streams:
                if p == "PERSON":
                    h = heat_from(ev, va, W, geom.XX.shape, den_reg)
                    peaks.append(float(h.max()))
                    for rank, s in enumerate(find_sources_original(z, threshold, geom, W, cfg, h), 1):
                        rows.append(dict(Start=t, Period=p, Rank=rank, **s))
            res = package_result("Original", rows, threshold, t0, peaks)
            self._save_localization_npz("Original", res)
            m_stats = measures(res)
            payload = _serialize_localization_payload(res, m_stats)
            return res, m_stats, payload, {}

        def _run_improved_variant(model: str, width: float, strategy: str) -> Dict[str, Any]:
            streams = get_inputs()
            t0 = perf_counter()
            rel, corr = get_reliability()
            W = geom.weights(model, width, imp.get("frequency_ghz"))
            den_reg = float(cfg["den_reg"])
            min_valid = int(cfg["min_valid_links"])
            min_peak_floor = float(cfg["min_peak_floor"])
            peak_margin = float(cfg["peak_margin"])

            rows, peaks, calibration = [], [], []
            audit = {
                t: dict.fromkeys(
                    ["Insufficient data", "Below threshold", "Local peaks", "Low prominence", "Too close", "Weak support", "Shared geometry"],
                    0,
                )
                for _, t, *_ in streams
            }
            threshold: Optional[float] = None
            for p, t, z, e, v in streams:
                h = proposed_heat(W, e, v, rel[t], geom.XX.shape, den_reg)
                peaks.append(float(h.max()))
                if p == "EMPTY":
                    if v.sum() >= min_valid:
                        calibration.append(peaks[-1])
                    continue
                if threshold is None:
                    if not calibration:
                        raise Unavailable("لا نافذة فارغة مؤهلة لمعايرة المقترح")
                    threshold = max(float(np.percentile(calibration, 99)) * peak_margin, min_peak_floor)
                for j, s in enumerate(extract_improved(W, e, v, rel[t], corr[t], h, threshold, strategy, audit[t], geom, cfg), 1):
                    rows.append(dict(Start=t, Period=p, Rank=j, **s))
            for (p, t, z, e, v), peak in zip(streams, peaks):
                if p == "EMPTY" and v.sum() < min_valid:
                    audit[t]["Insufficient data"] = 1
                elif p == "EMPTY" and peak < threshold:
                    audit[t]["Below threshold"] = 1
                elif p == "EMPTY":
                    h = proposed_heat(W, e, v, rel[t], geom.XX.shape, den_reg)
                    for j, s in enumerate(extract_improved(W, e, v, rel[t], corr[t], h, threshold, strategy, audit[t], geom, cfg), 1):
                        rows.append(dict(Start=t, Period=p, Rank=j, **s))
            rows.sort(key=lambda row: row["Start"])
            return package_result(
                "Improved",
                rows,
                threshold if threshold is not None else min_peak_floor,
                t0,
                peaks,
                model=model,
                width=width,
                strategy=strategy,
                audit=pd.DataFrame.from_dict(audit, orient="index"),
            )

        def st_improved_loc() -> Tuple[Any, Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
            res = _run_improved_variant(str(imp["model"]), float(imp["sigma"]), str(imp["strategy"]))
            self._save_localization_npz("Improved", res)
            m_stats = measures(res)
            rel_table = pd.DataFrame(self.cache["reliability"][0], index=geom.names).T
            rel_agg = rel_table.agg(["min", "mean", "max"]).T
            audit_by_period = res["audit"].groupby(res["counts"].Period).sum()
            payload = _serialize_localization_payload(res, m_stats)
            payload["reliability_summary"] = df_to_records(rel_agg)
            payload["audit_by_period"] = df_to_records(audit_by_period)
            return res, m_stats, payload, {}

        def _serialize_localization_payload(res: Dict[str, Any], m_stats: Dict[str, Any]) -> Dict[str, Any]:
            src = res["sources"].copy()
            if not src.empty:
                src["LinkNames"] = src["Links"].map(lambda ids: [geom.names[i] for i in ids])
            return {
                "method": res["name"],
                "threshold": res["threshold"],
                "runtime_s": res["runtime"],
                "metrics": m_stats,
                "counts": df_to_records(res["counts"]),
                "sources": df_to_records(src),
                "grid": {"xs": geom.xs.tolist(), "ys": geom.ys.tolist()},
                "room": {"length": geom.room_length, "width": geom.room_width, "cell_size": geom.cell_size, "devices": geom.devices},
                "link_names": geom.names,
            }

        def st_comparison() -> Tuple[Any, Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
            orig = self.state["original_localization"]
            impr = self.state["improved_localization"]
            table = pd.DataFrame({"Original": measures(orig), "Improved": measures(impr)})
            fig, axs = plt.subplots(1, 2, figsize=(13, 4), layout="constrained")
            for k, r in [("Original", orig), ("Improved", impr)]:
                c = r["counts"]
                v = c.loc[c.Period.eq("PERSON"), "Sources"]
                axs[0].step(v.index, v, where="post", label=k)
                axs[1].plot(v.value_counts().sort_index(), "o-", label=k)
            self._local_axis(axs[0], tz)
            axs[0].set_ylabel("Simultaneous peaks")
            axs[1].set(xlabel="Peaks per PERSON window", ylabel="Windows")
            for ax in axs:
                ax.legend()
            p_cmp = self._save_fig(fig, "localization_comparison.png")
            metrics = {
                "original_sources": int(table.loc["Number of Sources", "Original"]),
                "improved_sources": int(table.loc["Number of Sources", "Improved"]),
                "has_ground_truth": load_truth_optional() is not None,
            }
            payload = {"summary": metrics, "comparison_table": df_to_records(table)}
            return table, metrics, payload, {"comparison_png": p_cmp}

        def st_parameter_sweep() -> Tuple[Any, Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
            impr = self.state["improved_localization"]
            sigma_vals = [float(x) for x in imp["sigma_values"]]
            variants = [("excess", w, imp["strategy"]) for w in sigma_vals]
            variants += [("excess", float(imp["sigma"]), s) for s in ("local", "nms", "soft")]
            if imp.get("frequency_ghz"):
                variants.append(("fresnel", 1.0, imp["strategy"]))
            person_streams = [v for v in get_inputs() if v[0] == "PERSON"]
            if not person_streams:
                raise Unavailable("لا نوافذ PERSON لمسح المعاملات")
            sample_t = max(person_streams, key=lambda a: a[3].sum())[1]
            records = []
            for model, width, strategy in dict.fromkeys(variants):
                self._check_cancel()
                if (model, width, strategy) == (impr["model"], impr["width"], impr["strategy"]):
                    res = impr
                else:
                    res = _run_improved_variant(model, width, strategy)
                h = map_at(res, sample_t)
                half_area = float((h >= h.max() / 2).sum() * geom.pixel ** 2) if h.max() > 0 else np.nan
                records.append(
                    dict(Model=model, Width=width, Strategy=strategy, Threshold=res["threshold"], HalfPeak_m2=half_area, **measures(res))
                )
            table = pd.DataFrame(records)
            metrics = {"variants_tested": int(len(table)), "sample_window": sample_t.isoformat(), "fresnel_skipped": not bool(imp.get("frequency_ghz"))}
            payload = {"summary": metrics, "table": df_to_records(table)}
            return table, metrics, payload, {}

        def st_spatial_analysis() -> Tuple[Any, Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
            angles, cross = geom.crossings()
            parts = self.cache["parts"]
            history = ((parts["PERSON"][0] - self.cache["ref_vec"]) / self.cache["sig_vec"]).loc[:, geom.use]
            results: Dict[str, Any] = {}
            serialized: Dict[str, Any] = {}
            artifacts: Dict[str, Any] = {}

            for name, res in methods().items():
                src = res["sources"].loc[res["sources"].Period.eq("PERSON")].copy()
                tables = {
                    m: clustering(src, m, geom, float(cfg["cluster_radius"]), int(cfg["min_cluster_windows"]))
                    for m in ["original", "complete"]
                }
                groups_rows, pairs_rows = [], []
                for t, g in src.groupby("Start"):
                    corr = history.loc[history.index < t].corr(min_periods=6).to_numpy()
                    for s in g.itertuples():
                        ids = s.Links
                        combo = list(combinations(ids, 2))
                        selected = independent_links(ids, s.X, s.Y, corr, geom, imp)
                        corrs = [abs(corr[i, j]) for i, j in combo if np.isfinite(corr[i, j])]
                        groups_rows.append(
                            dict(
                                Start=t,
                                Rank=s.Rank,
                                Support=len(ids),
                                Independent=len(selected),
                                Directions=" | ".join(geom.names[i] for i in selected),
                                MaxAngle_deg=max((angles[i, j] for i, j in combo), default=np.nan),
                                NearbyCrossings=sum(np.linalg.norm(cross[i, j] - np.array([s.X, s.Y])) <= float(imp["cross_m"]) for i, j in combo),
                                MaxAbsCorr=max(corrs, default=np.nan),
                            )
                        )
                    for a, b in combinations(g.itertuples(), 2):
                        x_set, y_set = set(a.Links), set(b.Links)
                        pairs_rows.append(
                            dict(
                                Start=t,
                                A=a.Rank,
                                B=b.Rank,
                                Distance_m=np.hypot(a.X - b.X, a.Y - b.Y),
                                Jaccard=len(x_set & y_set) / len(x_set | y_set),
                                Shared=" | ".join(geom.names[i] for i in sorted(x_set & y_set)),
                            )
                        )
                support_df = pd.DataFrame(groups_rows)
                pairs_df = pd.DataFrame(pairs_rows)

                counts = res["counts"]
                density = {
                    p: density_map(res["sources"].loc[lambda d: d.Period == p], geom) / max(1, int((counts.Period == p).sum()))
                    for p in ["EMPTY", "PERSON"]
                }
                scale = max(1e-8, *[float(v.max()) for v in density.values()])
                fig, axs = plt.subplots(1, 3, figsize=(16, 5.5), layout="constrained")
                for ax, p in zip(axs, density):
                    im = self._draw_room(ax, geom, density[p], f"{name} · {p} density", scale)
                fig.colorbar(im, ax=axs[:2], shrink=0.7, label="Score per window")
                self._draw_room(axs[2], geom, np.zeros_like(geom.XX), "Detection time")
                for r in tables["original"][0].itertuples():
                    axs[1].scatter(r.X, r.Y, c="lime", s=140, marker="*", zorder=10)
                    axs[1].text(r.X, r.Y, r.Name, color="white", zorder=11)
                if len(src):
                    pts = axs[2].scatter(src.X, src.Y, c=(src.Start - person_start).dt.total_seconds(), cmap="winter", s=25)
                    fig.colorbar(pts, ax=axs[2], shrink=0.7, label="Seconds since PERSON")
                artifacts[f"spatial_{name}_png"] = self._save_fig(fig, f"spatial_{name}.png")

                results[name] = dict(tables=tables, support=support_df, pairs=pairs_df)
                serialized[name] = {
                    "original_clusters": df_to_records(tables["original"][0]),
                    "original_separation": matrix_df_to_payload(tables["original"][1]),
                    "complete_clusters": df_to_records(tables["complete"][0]),
                    "complete_separation": matrix_df_to_payload(tables["complete"][1]),
                    "tagged_points": df_to_records(tables["complete"][2]),
                    "support_audit": df_to_records(support_df),
                    "simultaneous_pairs": df_to_records(pairs_df),
                    "density_person": density["PERSON"].tolist(),
                    "density_empty": density["EMPTY"].tolist(),
                }

            metrics = {
                m_name: {
                    "original_clusters": int(len(r["tables"]["original"][0])),
                    "complete_clusters": int(len(r["tables"]["complete"][0])),
                    "simultaneous_pairs": int(len(r["pairs"])),
                }
                for m_name, r in results.items()
            }
            payload = {"summary": metrics, "methods": serialized, "grid": {"xs": geom.xs.tolist(), "ys": geom.ys.tolist()}, "room": {"length": geom.room_length, "width": geom.room_width, "devices": geom.devices}}
            return results, metrics, payload, artifacts

        def st_export_windows() -> Tuple[Any, Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
            page_size = int(cfg["page_size"])
            export_info: Dict[str, Any] = {}
            for name, res in methods().items():
                times = sorted(res["sources"].Start.unique())
                pages = (len(times) + page_size - 1) // page_size
                export_info[name] = {"windows_with_sources": len(times), "pages": pages, "timestamps": [t.isoformat() for t in times]}
            return True, {"methods": export_info}, {"methods": export_info}, {}

        def st_offline_tracking() -> Tuple[Any, Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
            outputs: Dict[str, pd.DataFrame] = {}
            serialized: Dict[str, Any] = {}
            artifacts: Dict[str, Any] = {}
            for name, res in methods().items():
                c = res["counts"]
                src = res["sources"].loc[res["sources"].Period.eq("PERSON")].copy()
                tracks = build_tracks(
                    src,
                    c.index[c.Period.eq("PERSON")],
                    max_step=float(cfg["max_step"]),
                    max_gap=int(cfg["max_gap"]),
                    min_track_len=int(cfg["min_track_len"]),
                    window_seconds=float(cfg["window_seconds"]),
                    smooth_window=int(cfg["smooth_window"]),
                    person_start=person_start,
                )
                group = tracks.groupby("TrackId")
                dx, dy = group.Xs.diff().astype(float), group.Ys.diff().astype(float)
                dt = group.Time.diff().dt.total_seconds() if len(tracks) else pd.Series(dtype=float)
                tracks["Velocity"] = np.hypot(dx, dy) / dt
                tracks["Direction"] = (np.degrees(np.arctan2(dy, dx)) % 360).where(tracks.Velocity > 0)
                tracks["Confidence"] = tracks.Score / (tracks.Score + res["threshold"])
                outputs[name] = tracks

                tmetrics = track_metrics(tracks, float(cfg["move_threshold"])) if not tracks.empty else pd.DataFrame()
                if not tracks.empty:
                    fig, axs = plt.subplots(1, 2, figsize=(14, 5.5), layout="constrained")
                    self._draw_room(axs[0], geom, density_map(src, geom), f"{name} · start ○ / end □")
                    for j, (key, g) in enumerate(tracks.groupby("Track")):
                        color = plt.cm.tab10(j % 10)
                        a, b = g.Xs.to_numpy(), g.Ys.to_numpy()
                        axs[0].plot(a, b, lw=2, color=color)
                        for i_pt, mark in [(0, "o"), (-1, "s")]:
                            axs[0].scatter(a[i_pt], b[i_pt], marker=mark, color=color, edgecolor="white", s=85, zorder=10)
                        axs[1].plot(g.Time, a, color=color, label=key)
                        axs[1].plot(g.Time, b, "--", color=color)
                    axs[1].set(title="Position · X solid / Y dashed", ylabel="m")
                    axs[1].legend(ncol=2)
                    self._local_axis(axs[1], tz)
                    artifacts[f"offline_{name}_png"] = self._save_fig(fig, f"offline_{name}.png")

                serialized[name] = {
                    "track_count": int(tracks.TrackId.nunique()) if not tracks.empty else 0,
                    "metrics": df_to_records(tmetrics),
                    "points": df_to_records(tracks),
                }
            metrics = {k: {"tracks": v["track_count"]} for k, v in serialized.items()}
            return outputs, metrics, {"summary": metrics, "methods": serialized, "room": {"length": geom.room_length, "width": geom.room_width, "devices": geom.devices}}, artifacts

        def st_live_tracking() -> Tuple[Any, Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
            output: Dict[str, pd.DataFrame] = {}
            serialized: Dict[str, Any] = {}
            artifacts: Dict[str, Any] = {}
            for name, res in methods().items():
                c = res["counts"]
                times = c.index[c.Period.eq("PERSON")]
                tracker = OnlineTracker(
                    room_length=geom.room_length,
                    room_width=geom.room_width,
                    track_dt=float(cfg.get("track_dt", cfg["step_seconds"])),
                    meas_std=float(cfg["meas_std"]),
                    accel_std=float(cfg["accel_std"]),
                    vel_decay=float(cfg["vel_decay"]),
                    gate=float(cfg.get("gate", cfg["max_step"])),
                    confirm_hits=int(cfg["confirm_hits"]),
                    miss_limit=int(cfg.get("miss_limit", cfg["max_gap"])),
                )
                src = res["sources"].loc[res["sources"].Period.eq("PERSON")].copy()
                rows = []
                for t in times:
                    dets = src.loc[src.Start == t]
                    snap = tracker.step([(float(s.X), float(s.Y)) for s in dets.itertuples()])
                    for s in snap:
                        rows.append(dict(s, Start=t, Time=t + delta))
                log = pd.DataFrame(rows, columns=["Start", "Time", "Id", "X", "Y", "VX", "VY", "Confirmed", "Measured"])
                log["Speed"] = np.hypot(log.VX.astype(float), log.VY.astype(float))
                log["Direction"] = (np.degrees(np.arctan2(log.VY.astype(float), log.VX.astype(float))) % 360).where(log.Speed > 0)
                output[name] = log
                confirmed = log.loc[log.Confirmed.eq(True)]

                summary_rows = []
                if not log.empty and not confirmed.empty:
                    fig, axs = plt.subplots(1, 3, figsize=(15, 4.8), layout="constrained")
                    for tid, g in confirmed.groupby("Id"):
                        length = float(np.hypot(g.X.diff(), g.Y.diff()).sum())
                        dur = (g.Time.max() - g.Time.min()).total_seconds()
                        summary_rows.append(
                            dict(
                                ID=int(tid),
                                First=g.Time.min(),
                                Last=g.Time.max(),
                                Path_m=length,
                                Delay_s=(g.Time.min() - log.loc[log.Id == tid, "Time"].min()).total_seconds(),
                                Speed_mps=length / dur if dur else np.nan,
                                Missed=int((~g.Measured).sum()),
                            )
                        )
                        color = plt.cm.tab10((int(tid) - 1) % 10)
                        axs[0].plot(g.Time, g.X, color=color, label=f"T{tid}")
                        axs[0].plot(g.Time, g.Y, "--", color=color)
                        axs[1].plot(g.Time, g.Speed, color=color)
                        axs[2].plot(g.X, g.Y, ".-", color=color)
                    axs[0].set_ylabel("X solid / Y dashed (m)")
                    axs[0].legend()
                    axs[1].set_ylabel("Speed (m/s)")
                    for ax in axs[:2]:
                        self._local_axis(ax, tz)
                    axs[2].set(xlabel="X (m)", ylabel="Y (m)", xlim=(0, geom.room_length), ylim=(0, geom.room_width), aspect="equal")
                    fig.suptitle(f"{name} · confirmed trajectories")
                    artifacts[f"online_{name}_png"] = self._save_fig(fig, f"online_{name}.png")

                csv_path = self.output_dir / f"{name}_live.csv"
                log.to_csv(csv_path, index=False)
                serialized[name] = {
                    "candidate_tracks": int(log.Id.nunique()) if not log.empty else 0,
                    "confirmed_tracks": int(confirmed.Id.nunique()) if not confirmed.empty else 0,
                    "summary": df_to_records(pd.DataFrame(summary_rows)),
                    "log": df_to_records(log),
                    "times": [t.isoformat() for t in times],
                }
            metrics = {k: {"candidates": v["candidate_tracks"], "confirmed": v["confirmed_tracks"]} for k, v in serialized.items()}
            return output, metrics, {"summary": metrics, "methods": serialized, "room": {"length": geom.room_length, "width": geom.room_width, "devices": geom.devices}}, artifacts

        def st_sonar() -> Tuple[Any, Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
            origin = tuple(float(v) for v in cfg.get("sonar_origin", [geom.room_length / 2, geom.room_width / 2]))
            corners = [(0, 0), (geom.room_length, 0), (0, geom.room_width), (geom.room_length, geom.room_width)]
            r_max = max(float(np.hypot(cx - origin[0], cy - origin[1])) for cx, cy in corners)
            sonar_lead = int(cfg["sonar_lead"])
            sonar_trail = int(cfg["sonar_trail"])
            sonar_sweep_deg = float(cfg["sonar_sweep_deg"])

            output: Dict[str, pd.DataFrame] = {}
            serialized: Dict[str, Any] = {}
            artifacts: Dict[str, Any] = {}
            dev_polar = {
                name: {
                    "theta_deg": float(np.degrees(to_polar(x, y, origin)[0]) % 360),
                    "r_m": float(to_polar(x, y, origin)[1]),
                    "type": "TX" if name.startswith("TX") else "RX",
                }
                for name, (x, y) in geom.devices.items()
            }

            for name, res in methods().items():
                c = res["counts"]
                src = res["sources"]
                times = list(c.index[c.Period.eq("EMPTY")][-sonar_lead:]) + list(c.index[c.Period.eq("PERSON")])
                if src.empty or not src.Start.isin(times).any():
                    serialized[name] = {"frames": [], "table": df_to_records(pd.DataFrame())}
                    continue
                table = src.copy()
                th, r = to_polar(src.X, src.Y, origin)
                table["Azimuth_deg"], table["Range_m"] = np.degrees(th) % 360, r
                output[name] = table

                frames_payload = []
                for k, t_k in enumerate(times):
                    pts = table.loc[table.Start == t_k]
                    frames_payload.append(
                        {
                            "k": k,
                            "time": t_k.isoformat(),
                            "time_label": t_k.strftime("%H:%M:%S"),
                            "period": "PERSON" if t_k >= person_start else "EMPTY",
                            "sweep_deg": (k * sonar_sweep_deg) % 360,
                            "points": [
                                {
                                    "x": float(p.X),
                                    "y": float(p.Y),
                                    "theta_deg": float(p.Azimuth_deg),
                                    "r_m": float(p.Range_m),
                                    "score": float(p.Score),
                                    "rank": int(p.Rank),
                                }
                                for p in pts.itertuples()
                            ],
                        }
                    )
                serialized[name] = {"frames": frames_payload, "table": df_to_records(table)}

                # Peak snapshot figure
                peak_k = int(c.loc[times, "Sources"].argmax())
                fig, ax = plt.subplots(figsize=(5.5, 5.5), subplot_kw={"projection": "polar"}, facecolor="black")
                ax.set_facecolor("black")
                ax.set_theta_zero_location("N")
                ax.set_theta_direction(-1)
                ax.set_ylim(0, r_max)
                ax.grid(color="#1f6f3f", lw=0.8)
                ax.tick_params(colors="#3ddc84", labelsize=8)
                ax.spines["polar"].set_color("#3ddc84")
                for d_name, (dx, dy) in geom.devices.items():
                    dth, dr = to_polar(dx, dy, origin)
                    ax.scatter(dth, dr, marker="^" if d_name.startswith("TX") else "s", s=26, c="#2a8f55", alpha=0.7)
                for age in range(sonar_trail + 1):
                    j = peak_k - age
                    if j < 0 or times[peak_k] - times[j] > age * step:
                        continue
                    pts = src[src["Start"] == times[j]]
                    if pts.empty:
                        continue
                    pth, pr = to_polar(pts["X"].to_numpy(), pts["Y"].to_numpy(), origin)
                    fade = 1 - age / (sonar_trail + 1)
                    ax.scatter(pth, pr, s=40 + 40 * pts["Score"].to_numpy(dtype=float), c="#baffd0", alpha=0.9 * fade, edgecolors="#3ddc84")
                ax.set_title(f"{name} · radius in m (geometric)", color="white")
                artifacts[f"sonar_{name}_png"] = self._save_fig(fig, f"sonar_{name}.png")

            payload = {
                "origin": list(origin),
                "r_max_m": round(r_max, 3),
                "sonar_trail": sonar_trail,
                "devices_polar": dev_polar,
                "methods": serialized,
                "note": "نصف القطر بالمتر هو البعد الهندسي عن مركز السونار المحسوب، وليس قياساً لمسافة انتشار لاسلكية أو زمن طيران.",
            }
            return output, {"r_max_m": round(r_max, 3), "methods": list(serialized.keys())}, payload, artifacts

        def st_final_report() -> Tuple[Any, Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
            facts: Dict[str, Any] = {}
            per_window: Dict[str, Any] = {}
            assessment: Dict[str, Any] = {}
            warnings_list: List[str] = []

            if "raw" in self.cache:
                facts["الصفوف الخام"] = int(len(self.cache["raw"]))
            if "clean_data" in self.cache:
                facts["بعد التنظيف"] = int(len(self.cache["clean_data"]))
            if "reference_analysis" in self.state:
                facts["روابط بمرجع وضوضاء صالحين"] = int(
                    (self.cache["ref_matrix"].notna() & self.cache["sigma_matrix"].notna() & geom.ok_mask).sum().sum()
                )
            if "raw_analysis" in self.state and self.state["raw_analysis"]:
                q = self.state["raw_analysis"]["links"]
                facts["نسبة التكرار في الخام"] = float(q.Repeats.sum() / q.Pairs.sum()) if q.Pairs.sum() else np.nan
            if "detection_analysis" in self.state and self.state["detection_analysis"]:
                det_res = self.state["detection_analysis"]
                for p, key in [("EMPTY", "إنذار كاذب"), ("PERSON", "كشف تغيّر")]:
                    if p in det_res[1].index:
                        row = det_res[1].loc[p]
                        facts[key + " · المعدل الأصلي"] = float(row.Rate)
                        facts[key + " · النوافذ المؤهلة"] = int(row.Eligible)
                bias = grid_df(det_res[2].EMPTY, geom.rx, geom.tx).median(axis=1)
                if bias.abs().ge(0.5).any():
                    warnings_list.append("انحياز في EMPTY عند " + str(bias[bias.abs() >= 0.5].index.tolist()))
                det_res[0].to_csv(self.output_dir / "window_results.csv", index=False)

            spatial_res = self.state.get("spatial_analysis")
            offline_res = self.state.get("offline_tracking")
            online_res = self.state.get("live_tracking")
            truth_df = load_truth_optional()

            for name, res in methods().items():
                c = res["counts"]
                per_window[name] = c.Sources
                assessment[name] = measures(res)
                if not assessment[name].get("Multi-peak windows"):
                    warnings_list.append(f"{name} · لا دليل على قمم منفصلة متزامنة في PERSON")
                if spatial_res and name in spatial_res:
                    for k, (tab, _, _) in spatial_res[name]["tables"].items():
                        assessment[name][k + " clusters"] = int(len(tab))
                        assessment[name][k + " median spread (m)"] = float(tab.Median_m.median()) if len(tab) else np.nan
                if offline_res and name in offline_res:
                    tr = offline_res[name]
                    assessment[name]["Offline tracks"] = int(tr.TrackId.nunique()) if not tr.empty else 0
                    if truth_df is not None and not tr.empty:
                        pred = tr[["Start", "TrackId", "Xs", "Ys"]].rename(columns={"Xs": "X", "Ys": "Y"})
                        assessment[name].update({"Offline " + k: v for k, v in evaluate_gt(pred, truth_df, float(imp["gt_gate_m"]), "TrackId").items()})
                if online_res and name in online_res:
                    tr = online_res[name].loc[lambda v: v.Confirmed.eq(True)]
                    assessment[name]["Confirmed online tracks"] = int(tr.Id.nunique()) if not tr.empty else 0
                    if truth_df is not None and not tr.empty:
                        assessment[name].update({"Online " + k: v for k, v in evaluate_gt(tr, truth_df, float(imp["gt_gate_m"]), "Id").items()})

            counts_df = pd.DataFrame(per_window)
            if len(counts_df):
                counts_df.insert(0, "Period", next(iter(methods().values()))["counts"].Period)
                counts_df.to_csv(self.output_dir / "source_counts.csv")
                pd.DataFrame(assessment).to_csv(self.output_dir / "assessment.csv")
                for name, res in methods().items():
                    out = res["sources"].copy()
                    out["Links"] = out.Links.map(lambda ids: " | ".join(geom.names[i] for i in ids))
                    out.to_csv(self.output_dir / f"{name}_sources.csv", index=False)
                    if "audit" in res:
                        res["audit"].to_csv(self.output_dir / "Improved_peak_audit.csv")
                    if offline_res and name in offline_res:
                        offline_res[name].to_csv(self.output_dir / f"{name}_offline.csv", index=False)
                    if spatial_res and name in spatial_res:
                        for k, (tab, _, _) in spatial_res[name]["tables"].items():
                            tab.to_csv(self.output_dir / f"{name}_{k}_clusters.csv", index=False)

            limitations = [
                "تُعرض فقط المقاييس التي أمكن حسابها فعلياً؛ القيمة الفارغة في الفصل تعني عدم وجود زوج متزامن قابل للقياس.",
                "التقاطع والارتباط الهندسي لا يثبتان هوية أشخاص مستقلين دون تجربة تحقق بمرجع خارجي (Ground Truth).",
            ]
            if truth_df is None:
                limitations.append("لا تتوفر مواقع مرجعية مطابقة (Ground Truth). لا يمكن إثبات دقة التوطين الفعلية أو هوية الأشخاص.")

            exec_df = pd.DataFrame(self.execution, columns=["Stage", "Status", "Reason", "Seconds"])
            exec_df.to_csv(self.output_dir / "execution.csv", index=False)

            payload = {
                "facts": facts,
                "assessment": df_to_records(pd.DataFrame(assessment)) if assessment else {"columns": [], "rows": [], "total_rows": 0},
                "counts": df_to_records(counts_df) if len(counts_df) else {"columns": [], "rows": [], "total_rows": 0},
                "execution": df_to_records(exec_df),
                "warnings": warnings_list,
                "limitations": limitations,
            }
            return {"summary": facts, "counts": counts_df, "assessment": assessment}, facts, payload, {}

        # Map stage IDs to handlers and dynamic conditions
        handlers: Dict[str, Tuple[Callable[[], Tuple[Any, Dict[str, Any], Dict[str, Any], Dict[str, Any]]], List[str], Callable[[], str]]] = {
            "load_data": (st_load_data, [], lambda: ""),
            "raw_analysis": (st_raw_analysis, ["load_data"], lambda: ""),
            "signal_analysis": (st_signal_analysis, ["load_data"], lambda: ""),
            "link_quality_analysis": (st_link_quality, ["load_data"], lambda: ""),
            "preprocessing": (st_preprocessing, ["load_data"], lambda: ""),
            "window_analysis": (st_window_analysis, ["preprocessing"], lambda: ""),
            "reference_analysis": (st_reference_analysis, ["preprocessing"], lambda: ""),
            "detection_analysis": (st_detection_analysis, ["reference_analysis"], lambda: ""),
            "diagnostics": (st_diagnostics, ["reference_analysis"], lambda: "" if run_cfg.get("signal_analysis", True) else "تحليلات الإشارة معطّلة"),
            "pca": (lambda: _components("PCA"), ["reference_analysis"], lambda: ""),
            "nmf": (lambda: _components("NMF"), ["reference_analysis"], lambda: ""),
            "original_localization": (st_original_loc, ["reference_analysis"], lambda: ""),
            "improved_localization": (st_improved_loc, ["reference_analysis"], lambda: ""),
            "localization_comparison": (st_comparison, ["original_localization", "improved_localization"], lambda: ""),
            "parameter_sweep": (st_parameter_sweep, ["improved_localization"], lambda: ""),
            "spatial_analysis": (st_spatial_analysis, ["reference_analysis"], no_methods),
            "export_windows": (st_export_windows, ["reference_analysis"], no_methods),
            "offline_tracking": (st_offline_tracking, [], no_methods),
            "live_tracking": (st_live_tracking, [], no_methods),
            "sonar_visualization": (st_sonar, [], no_methods),
            "final_report": (st_final_report, [], lambda: ""),
        }

        for stage_meta in PIPELINE_B_STAGES:
            self._check_cancel()
            sid = stage_meta["id"]
            order = stage_meta["order"]
            sname = stage_meta["name"]
            fn, needs, reason_fn = handlers[sid]

            started_at = datetime.now(timezone.utc)
            t0 = time.perf_counter()
            missing = [k for k in needs if k not in self.state]
            dyn_reason = reason_fn()

            if not run_cfg.get(sid, True) and sid != "final_report":
                dur = time.perf_counter() - t0
                self.execution.append({"Stage": sid, "Status": "Skipped", "Reason": "معطّل في الإعدادات", "Seconds": dur})
                self._emit(order, sid, sname, "Skipped", reason="معطّل في الإعدادات", started_at=started_at, finished_at=datetime.now(timezone.utc), duration=dur)
                self.state.pop(sid, None)
                continue

            if missing or dyn_reason:
                why = dyn_reason or ("غير متاح: " + ", ".join(missing))
                dur = time.perf_counter() - t0
                self.execution.append({"Stage": sid, "Status": "Skipped", "Reason": why, "Seconds": dur})
                self._emit(order, sid, sname, "Skipped", reason=why, started_at=started_at, finished_at=datetime.now(timezone.utc), duration=dur)
                self.state.pop(sid, None)
                continue

            self._emit(order, sid, sname, "Running", started_at=started_at)
            try:
                res_obj, metrics, payload, artifacts = fn()
                dur = time.perf_counter() - t0
                self.state[sid] = res_obj
                save_stage_json(self.output_dir, sid, payload)
                self.execution.append({"Stage": sid, "Status": "Completed", "Reason": "", "Seconds": dur})
                self._emit(
                    order, sid, sname, "Completed",
                    started_at=started_at, finished_at=datetime.now(timezone.utc),
                    duration=dur, metrics=metrics, artifacts=artifacts,
                )
            except Unavailable as exc:
                dur = time.perf_counter() - t0
                self.state.pop(sid, None)
                self.execution.append({"Stage": sid, "Status": "Skipped", "Reason": str(exc), "Seconds": dur})
                self._emit(
                    order, sid, sname, "Skipped",
                    reason=str(exc), started_at=started_at, finished_at=datetime.now(timezone.utc), duration=dur,
                )
            except InterruptedError:
                dur = time.perf_counter() - t0
                self._emit(
                    order, sid, sname, "Cancelled",
                    reason="تم الإلغاء", started_at=started_at, finished_at=datetime.now(timezone.utc), duration=dur,
                )
                raise
            except Exception as exc:
                dur = time.perf_counter() - t0
                self.execution.append({"Stage": sid, "Status": "Failed", "Reason": str(exc), "Seconds": dur})
                self._emit(
                    order, sid, sname, "Failed",
                    reason=str(exc), started_at=started_at, finished_at=datetime.now(timezone.utc), duration=dur,
                )
                raise

        final_res = self.state.get("final_report", {})
        return json_safe(
            {
                "pipeline_id": "pipeline_b_comprehensive",
                "summary": final_res.get("summary", {}),
                "assessment": final_res.get("assessment", {}),
                "execution": self.execution,
            }
        )

    def _save_localization_npz(self, method_name: str, res: Dict[str, Any]) -> None:
        streams = self.cache["inputs"]
        ev_mat = np.stack([e for _, _, _, e, _ in streams])
        va_mat = np.stack([v for _, _, _, _, v in streams])
        times_iso = np.array([t.isoformat() for _, t, *_ in streams])
        periods_arr = np.array([p for p, *_ in streams])
        if method_name == "Original":
            W = self.cache["geom_w_orig"] if "geom_w_orig" in self.cache else None
            # Retrieve via GeometryContext
            from app.processing.pipeline_b.math_core import GeometryContext
            geom = GeometryContext(
                self.config["devices"],
                float(self.config["room_length"]),
                float(self.config["room_width"]),
                float(self.config["cell_size"]),
                float(self.config["pixel"]),
                float(self.config["spatial_sigma"]),
            )
            W = geom.original_weights()
            np.savez_compressed(
                self.output_dir / "heatmap_Original.npz",
                W=W,
                ev=ev_mat,
                va=va_mat,
                times=times_iso,
                periods=periods_arr,
                xs=geom.xs,
                ys=geom.ys,
                den_reg=np.array([float(self.config["den_reg"])]),
            )
        else:
            from app.processing.pipeline_b.math_core import GeometryContext
            geom = GeometryContext(
                self.config["devices"],
                float(self.config["room_length"]),
                float(self.config["room_width"]),
                float(self.config["cell_size"]),
                float(self.config["pixel"]),
                float(self.config["spatial_sigma"]),
            )
            W = geom.weights(res["model"], res["width"], self.config["improved"].get("frequency_ghz"))
            rel_dict, _ = self.cache["reliability"]
            rel_mat = np.stack([rel_dict[t] for _, t, *_ in streams])
            np.savez_compressed(
                self.output_dir / "heatmap_Improved.npz",
                W=W,
                ev=ev_mat,
                va=va_mat,
                rel=rel_mat,
                times=times_iso,
                periods=periods_arr,
                xs=geom.xs,
                ys=geom.ys,
                den_reg=np.array([float(self.config["den_reg"])]),
            )
