"""Exact server-side implementation of Pipeline A (wifi_localization_v5.ipynb)."""

from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from scipy.optimize import linear_sum_assignment

from app.processing.shared.data_loader import load_experiment_raw_dataframe, parse_nb1_seconds
from app.processing.shared.persistence import df_to_records, json_safe, save_stage_json
from app.processing.shared.schemas import parse_nb1_timestamp

P1_DEFAULT = 0.6
P0_DEFAULT = 0.03


def bin_links(df: pd.DataFrame, links: List[Tuple[str, str]], ends: np.ndarray, W: float) -> Tuple[np.ndarray, np.ndarray]:
    mean = np.full((len(ends), len(links)), np.nan)
    cnt = np.zeros((len(ends), len(links)))
    groups = {k: (g.t.to_numpy(), g.rssi.to_numpy()) for k, g in df.sort_values("t").groupby(["rx", "tx"])}
    for j, l in enumerate(links):
        t, v = groups[l]
        ok = ~np.isnan(v)
        t, v = t[ok], v[ok]
        a, b = np.searchsorted(t, ends - W), np.searchsorted(t, ends)
        c = np.r_[0, np.cumsum(v)]
        cnt[:, j] = b - a
        mean[:, j] = np.where(b - a >= 2, (c[b] - c[a]) / np.maximum(b - a, 1), np.nan)
    return mean, cnt


class Detector:
    def __init__(
        self,
        df: pd.DataFrame,
        pos: Dict[str, Tuple[float, float]],
        room: Tuple[float, float],
        ref: Tuple[float, float],
        step: float = 1.0,
        sensitivity: float = 1.0,
    ):
        links = sorted(set(zip(df.rx, df.tx)))
        self.links = [(r, t) for r, t in links if np.hypot(*np.subtract(pos[r], pos[t])) > 0.05]
        if not self.links:
            raise ValueError("لا توجد روابط صالحة بمسافة > 0.05 م بين الأجهزة المعرّفة.")
        self.step = float(step)
        r = df[(df.t >= ref[0]) & (df.t < ref[1]) & df.rssi.notna()]
        n = r.groupby(["rx", "tx"]).size().reindex(pd.MultiIndex.from_tuples(self.links), fill_value=0)
        self.W = float(np.clip(np.ceil(8 / max(np.percentile(n, 10) / (ref[1] - ref[0]), 1e-3)), 4, 20))
        mid = ref[0] + 0.6 * (ref[1] - ref[0])
        base_ends = np.arange(ref[0] + self.W, mid, self.step)
        cal_ends = np.arange(mid + self.W, ref[1], self.step)
        if len(base_ends) == 0 or len(cal_ends) == 0:
            raise ValueError(
                f"فترة المرجع قصيرة جداً مقارنة بطول النافذة الديناميكي المحسوب W={self.W:.0f} ث؛ "
                f"يلزم على الأقل {self.W / 0.4:.0f} ثانية لتغطية تقسيم 60%/40%."
            )
        m, c = bin_links(df, self.links, base_ends, self.W)
        self.mu = np.nan_to_num(np.nanmedian(m, 0), nan=-95)
        self.sd = np.maximum(np.nan_to_num(np.nanstd(m, 0), nan=1), 0.5)
        self.cm = np.maximum(c.mean(0), 1e-9)
        self.cs = np.maximum(c.std(0) / self.cm, 0.1)
        Zh = self.z(df, cal_ends)
        self.thr = np.maximum(np.quantile(Zh, 0.98, axis=0), 2.0) / sensitivity
        A = np.array([pos[a] for a, _ in self.links], float)
        B = np.array([pos[b] for _, b in self.links], float)
        d = np.hypot(*(A - B).T)
        self.sig = float(np.clip(0.08 * np.median(d), 0.2, 0.7))
        self.sep = max(0.6, 2 * self.sig)
        self.cell = max(min(self.sig / 2, max(room) / 40), max(room) / 100)
        self.xs = np.arange(self.cell / 2, room[0], self.cell)
        self.ys = np.arange(self.cell / 2, room[1], self.cell)
        X, Y = np.meshgrid(self.xs, self.ys)
        self.G = np.c_[X.ravel(), Y.ravel()]
        ex = np.array([np.hypot(*(self.G - a).T) + np.hypot(*(self.G - b).T) - l for a, b, l in zip(A, B, d)])
        self.Wm = np.exp(-(ex ** 2) / (2 * self.sig ** 2))
        self.thr = 1.5 * self.thr
        self.kappa = 1.5 / sensitivity

    def z(self, df: pd.DataFrame, ends: np.ndarray) -> np.ndarray:
        m, c = bin_links(df, self.links, ends, self.W)
        shift = np.nan_to_num(np.abs(m - self.mu) / self.sd)
        loss = np.clip((1 - c / self.cm) / self.cs, 0, None)
        return np.maximum(shift, loss)

    def ev(self, z: np.ndarray) -> np.ndarray:
        return np.clip(z - self.thr, 0, 6)


class Tracks:
    def __init__(self, d: Detector, hold: float = 10.0, confirm: float = 3.0):
        self.d, self.hold, self.confirm, self.tr, self.nid = d, hold, confirm, [], 1

    def update(self, found: List[np.ndarray]) -> List[Tuple[int, float, float, bool]]:
        d = self.d
        C = np.array([[np.linalg.norm(f - t["x"]) for f in found] for t in self.tr]).reshape(len(self.tr), len(found))
        gate = max(d.sep, 1.2 * d.step + 2 * d.sig)
        pairs = {i: j for i, j in zip(*linear_sum_assignment(np.minimum(C, 1e3))) if C[i, j] <= gate}
        for i, t in enumerate(self.tr):
            if i in pairs:
                new = found[pairs[i]]
                if np.linalg.norm(new - t["x"]) > d.sig:
                    t["x"] = t["x"] + 0.5 * (new - t["x"])
                t["seen"] += d.step
                t["miss"] = 0.0
            else:
                t["miss"] += d.step
            if t["id"] is None and t["seen"] >= self.confirm:
                t["id"], self.nid = self.nid, self.nid + 1
        used = set(pairs.values())
        self.tr = [t for t in self.tr if t["miss"] <= (self.hold if t["id"] is not None else d.step)]
        for j, f in enumerate(found):
            if j not in used and all(np.linalg.norm(f - t["x"]) >= d.sep for t in self.tr):
                self.tr.append(dict(id=None, x=f, seen=d.step, miss=0.0))
        return [(t["id"], float(t["x"][0]), float(t["x"][1]), bool(t["miss"] > 0)) for t in self.tr if t["id"] is not None]


def joint_gain(
    d: Detector,
    z: np.ndarray,
    quiet: Optional[np.ndarray] = None,
    h: Optional[np.ndarray] = None,
    p0: float = P0_DEFAULT,
    p1: float = P1_DEFAULT,
) -> np.ndarray:
    if h is None:
        h = 1 / (1 + np.exp(-3 * (z - d.thr)))
    if quiet is None:
        quiet = np.full(len(z), 1 - p0)
    a = p1 * d.Wm
    return (
        h[:, None] * (np.log1p(-quiet[:, None] * (1 - a) + 1e-9) - np.log(1 - quiet + 1e-9)[:, None])
        + (1 - h)[:, None] * np.log1p(-a)
    ).sum(0) - d.kappa


def joint(
    d: Detector,
    z: np.ndarray,
    limit: int = 20,
    p0: float = P0_DEFAULT,
    p1: float = P1_DEFAULT,
) -> List[np.ndarray]:
    h = 1 / (1 + np.exp(-3 * (z - d.thr)))
    S: List[int] = []

    def pick(others: List[int]) -> Optional[int]:
        q = (1 - p0) * np.prod(1 - p1 * d.Wm[:, others], axis=1)
        g = joint_gain(d, z, q, h, p0=p0, p1=p1)
        for s in others:
            g[np.hypot(*(d.G - d.G[s]).T) < d.sep] = -1
        j = int(g.argmax())
        return j if g[j] > 0 else None

    while len(S) < limit:
        j = pick(S)
        if j is None:
            break
        S.append(j)
    for n in range(len(S) - 1, -1, -1):
        j = pick(S[:n] + S[n + 1 :])
        if j is None:
            S.pop(n)
        else:
            S[n] = j
    return [d.G[s] for s in S]


def run_v5(
    df: pd.DataFrame,
    pos: Dict[str, Tuple[float, float]],
    room: Tuple[float, float],
    ref: Tuple[float, float],
    analyze: Tuple[float, float],
    step: float = 1.0,
    sensitivity: float = 1.0,
    hold: float = 10.0,
    confirm: float = 3.0,
    p0: float = P0_DEFAULT,
    p1: float = P1_DEFAULT,
    limit: int = 20,
) -> Tuple[Detector, np.ndarray, np.ndarray, List[List[Tuple[int, float, float, bool]]]]:
    d = Detector(df, pos, room, ref, step, sensitivity)
    times = np.arange(analyze[0] + step, analyze[1] + 1e-9, step)
    Z = d.z(df, times)
    tr = Tracks(d, hold, confirm)
    frames = [tr.update(joint(d, z, limit=limit, p0=p0, p1=p1)) for z in Z]
    return d, times, Z, frames


def compute_v5_heatmap(det: Detector, z_row: np.ndarray) -> np.ndarray:
    ev = np.clip(z_row - det.thr, 0, 6)
    den = det.Wm.sum(0) + 0.15 * det.Wm.sum(0).max()
    h = ev @ det.Wm / den
    return h.reshape(len(det.ys), len(det.xs))


class PipelineAExecutor:
    """Executes Pipeline A (WiFi Localization V5) stage by stage with persistence and cancellation."""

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
        self.ctx: Dict[str, Any] = {}

    def _check_cancel(self) -> None:
        if self.cancel_event.is_set():
            raise InterruptedError("تم إلغاء المعالجة بناءً على طلب المستخدم.")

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

    def _run_stage(self, order: int, stage_id: str, stage_name: str, fn: Callable[[], Dict[str, Any]]) -> Any:
        self._check_cancel()
        started_at = datetime.now(timezone.utc)
        t0 = time.perf_counter()
        self._emit(order, stage_id, stage_name, "Running", started_at=started_at)
        try:
            res = fn()
            dur = time.perf_counter() - t0
            finished_at = datetime.now(timezone.utc)
            save_stage_json(self.output_dir, stage_id, res.get("payload", {}))
            self._emit(
                order,
                stage_id,
                stage_name,
                "Completed",
                started_at=started_at,
                finished_at=finished_at,
                duration=dur,
                metrics=res.get("metrics", {}),
                artifacts=res.get("artifacts", {}),
            )
            return res
        except InterruptedError:
            dur = time.perf_counter() - t0
            self._emit(
                order,
                stage_id,
                stage_name,
                "Cancelled",
                reason="تم الإلغاء",
                started_at=started_at,
                finished_at=datetime.now(timezone.utc),
                duration=dur,
            )
            raise
        except Exception as exc:
            dur = time.perf_counter() - t0
            self._emit(
                order,
                stage_id,
                stage_name,
                "Failed",
                reason=str(exc),
                started_at=started_at,
                finished_at=datetime.now(timezone.utc),
                duration=dur,
            )
            raise

    def execute(self) -> Dict[str, Any]:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        cfg = self.config
        tz = cfg["tz"]
        devices = {k: (float(v[0]), float(v[1])) for k, v in cfg["devices"].items()}
        room = (float(cfg["room_length"]), float(cfg["room_width"]))
        cols = cfg.get("cols") or {"time": "Scan_Start", "rx": "Receiver", "tx": "Transmitter", "rssi": "RSSI_dBm", "status": "Status"}

        # Stage 1: Load and Prepare
        def stage_load() -> Dict[str, Any]:
            raw, load_report = load_experiment_raw_dataframe(
                self.file_paths,
                known_devices=devices,
                bssid_tx_map=self.bssid_tx_map,
                auto_adapt_receiver_schema=bool(cfg.get("auto_adapt_receiver_schema", True)),
                normalize_device_ids=bool(cfg.get("normalize_device_ids", True)),
                resolve_bssid_from_session=bool(cfg.get("resolve_bssid_from_session", True)),
                cols_override=cols,
            )
            if raw.empty:
                raise ValueError("ملف/ملفات القياس فارغة بلا صفوف.")
            for req_key in ("time", "rx", "tx", "rssi"):
                col_name = cols[req_key]
                if col_name not in raw.columns:
                    raise ValueError(f"العمود المطلوب '{col_name}' غير موجود في البيانات.")

            df = pd.DataFrame(
                dict(
                    t=parse_nb1_seconds(raw[cols["time"]], tz),
                    rx=raw[cols["rx"]].astype(str).str.strip(),
                    tx=raw[cols["tx"]].astype(str).str.strip(),
                    rssi=pd.to_numeric(raw[cols["rssi"]], errors="coerce"),
                )
            )
            status_col = cols.get("status")
            status_ok = str(cfg.get("status_ok", "detected"))
            if status_col in raw.columns:
                df.loc[raw[status_col] != status_ok, "rssi"] = np.nan
            rssi_min = float(cfg.get("rssi_min", -110.0))
            rssi_max = float(cfg.get("rssi_max", -1.0))
            df.loc[~df.rssi.between(rssi_min, rssi_max), "rssi"] = np.nan
            before_drop = len(df)
            df = df.dropna(subset=["t"]).drop_duplicates(["t", "rx", "tx"])
            dropped_time_dup = before_drop - len(df)
            unknown = sorted((set(df.rx) | set(df.tx)) - set(devices))
            df = df[df.rx.isin(devices) & df.tx.isin(devices)].copy()

            ref = (
                parse_nb1_timestamp(cfg["reference_start"], tz).timestamp(),
                parse_nb1_timestamp(cfg["reference_end"], tz).timestamp(),
            )
            an = (
                parse_nb1_timestamp(cfg["analyze_start"], tz).timestamp(),
                parse_nb1_timestamp(cfg["analyze_end"], tz).timestamp(),
            )
            ref_count = int(((df.t >= ref[0]) & (df.t < ref[1])).sum())
            an_count = int(((df.t >= an[0]) & (df.t < an[1])).sum())
            if ref_count == 0:
                raise ValueError("لا بيانات في فترة المرجع المحددة (REFERENCE).")
            if an_count == 0:
                raise ValueError("لا بيانات في فترة التحليل المحددة (ANALYZE).")

            self.ctx.update({"raw": raw, "df": df, "ref": ref, "an": an, "unknown": unknown, "load_report": load_report})
            metrics = {
                "raw_rows": int(len(raw)),
                "prepared_rows": int(len(df)),
                "dropped_time_or_dup": int(dropped_time_dup),
                "unknown_devices": unknown,
                "reference_readings": ref_count,
                "analyze_readings": an_count,
                "valid_rssi_readings": int(df.rssi.notna().sum()),
            }
            payload = {
                "loading_report": load_report,
                "summary": metrics,
                "time_range_local": {
                    "min": pd.Timestamp(df.t.min(), unit="s", tz="UTC").tz_convert(tz).isoformat(),
                    "max": pd.Timestamp(df.t.max(), unit="s", tz="UTC").tz_convert(tz).isoformat(),
                },
            }
            return {"metrics": metrics, "payload": payload}

        # Stage 2: Detector Calibration & Spatial Geometry
        def stage_calibrate() -> Dict[str, Any]:
            det = Detector(
                self.ctx["df"],
                devices,
                room,
                self.ctx["ref"],
                step=float(cfg.get("step", 1.0)),
                sensitivity=float(cfg.get("sensitivity", 1.0)),
            )
            blind = float(((det.Wm > 0.5).sum(0) < 2).mean())
            coverage_grid = (det.Wm > 0.5).sum(0).reshape(len(det.ys), len(det.xs))
            self.ctx["det"] = det
            link_rows = []
            for idx, (r, t) in enumerate(det.links):
                p1_xy, p2_xy = devices[r], devices[t]
                link_rows.append(
                    {
                        "link": f"{r}-{t}",
                        "rx": r,
                        "tx": t,
                        "length_m": round(float(np.hypot(p1_xy[0] - p2_xy[0], p1_xy[1] - p2_xy[1])), 3),
                        "mu_dBm": round(float(det.mu[idx]), 3),
                        "sd_dB": round(float(det.sd[idx]), 3),
                        "cm_count": round(float(det.cm[idx]), 3),
                        "cs_rel": round(float(det.cs[idx]), 3),
                        "thr_z": round(float(det.thr[idx]), 3),
                    }
                )
            gate = max(det.sep, 1.2 * det.step + 2 * det.sig)
            metrics = {
                "link_count": len(det.links),
                "auto_W_s": det.W,
                "auto_sig_m": round(det.sig, 4),
                "auto_sep_m": round(det.sep, 4),
                "auto_cell_m": round(det.cell, 4),
                "auto_gate_m": round(gate, 4),
                "auto_kappa_nats": round(det.kappa, 4),
                "blind_area_fraction": round(blind, 4),
                "grid_shape": [len(det.ys), len(det.xs)],
            }
            payload = {
                "auto_parameters": metrics,
                "links": link_rows,
                "grid": {"xs": det.xs.tolist(), "ys": det.ys.tolist(), "coverage": coverage_grid.tolist()},
                "room": {"length": room[0], "width": room[1], "cell_size": float(cfg.get("cell_size", 1.0))},
                "devices": devices,
            }
            return {"metrics": metrics, "payload": payload}

        # Stage 3: Z-Scoring & Evidence
        def stage_z() -> Dict[str, Any]:
            det: Detector = self.ctx["det"]
            an = self.ctx["an"]
            step = float(cfg.get("step", 1.0))
            times = np.arange(an[0] + step, an[1] + 1e-9, step)
            if len(times) == 0:
                raise ValueError("فترة التحليل أقصر من الخطوة الزمنية step؛ لم يتم إنتاج أي إطارات.")
            Z = det.z(self.ctx["df"], times)
            EV = det.ev(Z)
            self.ctx["times"] = times
            self.ctx["Z"] = Z
            self.ctx["EV"] = EV
            stamps = [pd.Timestamp(t, unit="s", tz="UTC").tz_convert(tz).isoformat() for t in times]
            # Per-frame aggregate metrics for time series chart
            frame_series = []
            for k, t_iso in enumerate(stamps):
                active_links = int((Z[k] > det.thr).sum())
                frame_series.append(
                    {
                        "frame": k,
                        "timestamp": t_iso,
                        "time_label": pd.Timestamp(times[k], unit="s", tz="UTC").tz_convert(tz).strftime("%H:%M:%S"),
                        "max_z": float(Z[k].max()),
                        "mean_z": float(Z[k].mean()),
                        "total_evidence": float(EV[k].sum()),
                        "active_links": active_links,
                    }
                )
            metrics = {
                "frame_count": len(times),
                "max_z": round(float(Z.max()), 3),
                "mean_total_evidence": round(float(EV.sum(axis=1).mean()), 3),
                "frames_with_active_links": int(((Z > det.thr).any(axis=1)).sum()),
            }
            payload = {
                "summary": metrics,
                "link_names": [f"{r}-{t}" for r, t in det.links],
                "frame_series": frame_series,
                "z_matrix_sample": Z[:200].tolist(),
                "thresholds": det.thr.tolist(),
            }
            return {"metrics": metrics, "payload": payload}

        # Stage 4: Joint Multi-Source Localization & Tracking
        def stage_track() -> Dict[str, Any]:
            det: Detector = self.ctx["det"]
            times: np.ndarray = self.ctx["times"]
            Z: np.ndarray = self.ctx["Z"]
            hold = float(cfg.get("hold_s", 10.0))
            confirm = float(cfg.get("confirm_s", 3.0))
            p0 = float(cfg.get("p0", P0_DEFAULT))
            p1 = float(cfg.get("p1", P1_DEFAULT))
            limit = int(cfg.get("max_sources_limit", 20))

            tr = Tracks(det, hold=hold, confirm=confirm)
            frames: List[List[Tuple[int, float, float, bool]]] = []
            raw_detections: List[List[List[float]]] = []
            for k, z in enumerate(Z):
                self._check_cancel()
                found = joint(det, z, limit=limit, p0=p0, p1=p1)
                raw_detections.append([[float(p[0]), float(p[1])] for p in found])
                frames.append(tr.update(found))

            self.ctx["frames"] = frames
            # Save binary arrays for fast interactive heatmap retrieval
            np.savez_compressed(
                self.output_dir / "v5_arrays.npz",
                times=times,
                Z=Z,
                thr=det.thr,
                Wm=det.Wm,
                xs=det.xs,
                ys=det.ys,
            )

            counts = np.array([len(f) for f in frames])
            track_rows = []
            serialized_frames = []
            for k, (t, f) in enumerate(zip(times, frames)):
                ts_local = pd.Timestamp(t, unit="s", tz="UTC").tz_convert(tz)
                pts = []
                for pid, x, y, held in f:
                    pts.append({"person": int(pid), "x": float(x), "y": float(y), "held": bool(held)})
                    track_rows.append(
                        {
                            "frame": k,
                            "time": ts_local.isoformat(),
                            "person": int(pid),
                            "x": float(x),
                            "y": float(y),
                            "held": bool(held),
                        }
                    )
                serialized_frames.append(
                    {
                        "frame": k,
                        "time": ts_local.isoformat(),
                        "time_label": ts_local.strftime("%H:%M:%S"),
                        "people": pts,
                        "raw_candidates": raw_detections[k],
                    }
                )

            tracks_df = pd.DataFrame(
                [
                    (
                        pd.Timestamp(t, unit="s", tz="UTC").tz_convert(tz),
                        i,
                        x,
                        y,
                        held,
                    )
                    for t, f in zip(times, frames)
                    for i, x, y, held in f
                ],
                columns=["time", "person", "x", "y", "held"],
            )
            tracks_csv_path = self.output_dir / "tracks_v5.csv"
            tracks_df.to_csv(tracks_csv_path, index=False)

            # Per-person summary
            person_summaries = []
            if not tracks_df.empty:
                for pid, g in tracks_df.groupby("person"):
                    xs_, ys_ = g["x"].to_numpy(), g["y"].to_numpy()
                    dist = float(np.hypot(np.diff(xs_), np.diff(ys_)).sum()) if len(g) > 1 else 0.0
                    person_summaries.append(
                        {
                            "person": int(pid),
                            "label": f"P{int(pid)}",
                            "frames": int(len(g)),
                            "held_frames": int(g["held"].sum()),
                            "first_seen": g["time"].iloc[0].isoformat(),
                            "last_seen": g["time"].iloc[-1].isoformat(),
                            "path_length_m": round(dist, 2),
                            "start_xy": [round(float(xs_[0]), 3), round(float(ys_[0]), 3)],
                            "end_xy": [round(float(xs_[-1]), 3), round(float(ys_[-1]), 3)],
                        }
                    )

            metrics = {
                "total_frames": int(len(frames)),
                "unique_persons": int(tracks_df["person"].nunique()) if not tracks_df.empty else 0,
                "median_people": int(np.median(counts)) if len(counts) else 0,
                "p90_people": int(np.percentile(counts, 90)) if len(counts) else 0,
                "max_people": int(counts.max()) if len(counts) else 0,
                "total_track_points": int(len(tracks_df)),
            }
            payload = {
                "summary": metrics,
                "person_summaries": person_summaries,
                "frames": serialized_frames,
                "grid": {"xs": det.xs.tolist(), "ys": det.ys.tolist()},
                "room": {"length": room[0], "width": room[1]},
                "devices": devices,
                "tracks_table": df_to_records(tracks_df, max_rows=500),
            }
            return {"metrics": metrics, "payload": payload, "artifacts": {"tracks_csv": tracks_csv_path.name}}

        # Stage 5: Optional Animation & Ground Truth Evaluation & Final Export
        def stage_export() -> Dict[str, Any]:
            det: Detector = self.ctx["det"]
            times: np.ndarray = self.ctx["times"]
            Z: np.ndarray = self.ctx["Z"]
            frames = self.ctx["frames"]

            artifacts: Dict[str, Any] = {"tracks_csv": "tracks_v5.csv"}
            gt_metrics: Optional[Dict[str, Any]] = None

            if self.ground_truth_path and self.ground_truth_path.is_file():
                g = pd.read_csv(self.ground_truth_path)
                required_gt = {"time", "person", "x", "y"}
                if not required_gt.issubset(g.columns):
                    raise ValueError("ملف Ground Truth لـ V5 يجب أن يحتوي الأعمدة: time, person, x, y")
                g["t"] = g["time"].map(lambda s: parse_nb1_timestamp(s, tz).timestamp())
                err: List[float] = []
                n_true, n_est = 0, 0
                for t, f in zip(times, frames):
                    gt = [
                        (float(np.interp(t, p.t, p.x)), float(np.interp(t, p.t, p.y)))
                        for _, p in g.groupby("person")
                        if p.t.min() <= t <= p.t.max()
                    ]
                    if not gt:
                        continue
                    n_true += len(gt)
                    n_est += len(f)
                    if f:
                        cost = np.array([[np.hypot(x - a, y - b) for a, b in gt] for _, x, y, _ in f])
                        ri, cj = linear_sum_assignment(cost)
                        err += list(cost[ri, cj])
                ok = sum(e < 1.0 for e in err)
                gt_metrics = {
                    "n_true": int(n_true),
                    "n_est": int(n_est),
                    "matched": int(len(err)),
                    "within_1m_recall": round(ok / n_true, 4) if n_true else None,
                    "within_1m_precision": round(ok / max(n_est, 1), 4) if n_true else None,
                    "median_error_m": round(float(np.median(err)), 4) if err else None,
                }

            if cfg.get("generate_animation"):
                import matplotlib
                matplotlib.use("Agg")
                import matplotlib.pyplot as plt
                from matplotlib.animation import FuncAnimation, PillowWriter

                fig, ax = plt.subplots(figsize=(7, 7 * float(np.clip(room[1] / room[0], 0.6, 1.4))))
                heat = ax.imshow(
                    np.zeros((len(det.ys), len(det.xs))),
                    origin="lower",
                    extent=[0, room[0], 0, room[1]],
                    cmap="inferno",
                    vmin=0,
                    vmax=1.0,
                )
                for n, (x, y) in devices.items():
                    ax.plot(x, y, "w^" if n.startswith("TX") else "ws", mfc="none", ms=9)
                ax.set(xlim=(-0.2, room[0] + 0.2), ylim=(-0.2, room[1] + 0.2), aspect="equal")
                art: List[Any] = []
                history: Dict[int, List[Tuple[int, float, float]]] = {}
                for k, f in enumerate(frames):
                    for i, x, y, _ in f:
                        history.setdefault(i, []).append((k, x, y))

                def draw(k: int) -> None:
                    for a in art:
                        a.remove()
                    art.clear()
                    h = compute_v5_heatmap(det, Z[k])
                    heat.set_data(h)
                    heat.set_clim(0, max(float(h.max()), 1.0))
                    for i, x, y, held in frames[k]:
                        c = plt.cm.tab10((i - 1) % 10)
                        past = np.array([(px, py) for j, px, py in history.get(i, []) if k - 30 <= j <= k]).reshape(-1, 2)
                        if len(past):
                            art.extend(ax.plot(past[:, 0], past[:, 1], "-", color=c, lw=2))
                        art.extend(ax.plot(x, y, "o", ms=12, mec=c, mew=2.5, mfc="none" if held else c))
                        art.append(ax.text(x, y, f"  P{i}", color="white", weight="bold"))
                    stamp = pd.Timestamp(times[k], unit="s", tz="UTC").tz_convert(tz).strftime("%H:%M:%S")
                    ax.set_title(f"{stamp} | people: {len(frames[k])}")

                gif_path = self.output_dir / "tracking_v5.gif"
                anim = FuncAnimation(fig, draw, frames=len(times))
                anim.save(str(gif_path), writer=PillowWriter(fps=8), dpi=85)
                plt.close(fig)
                artifacts["tracking_gif"] = gif_path.name

            limitations = [
                "من يقف في نقطة لا يمر بها أي رابط لا يمكن قياسه.",
                "ثوابت P0 و P1 وعقوبة الإضافة مضبوطة من الأصل وتحتاج تحققاً ميدانياً على بيانات التجربة.",
                "إثبات الهوية الحقيقية يتطلب ملف Ground Truth خارجياً (TRUTH_CSV).",
            ]
            metrics = {
                "tracks_csv": "tracks_v5.csv",
                "has_ground_truth": gt_metrics is not None,
                "ground_truth": gt_metrics,
            }
            payload = {
                "ground_truth": gt_metrics,
                "limitations": limitations,
                "artifacts": artifacts,
            }
            return {"metrics": metrics, "payload": payload, "artifacts": artifacts}

        s1 = self._run_stage(1, "v5_load_prepare", "تحميل البيانات وتحضيرها وفحص الفترات", stage_load)
        s2 = self._run_stage(2, "v5_detector_calibration", "معايرة المرجع الديناميكية والهندسة المكانية", stage_calibrate)
        s3 = self._run_stage(3, "v5_z_scoring", "حساب الدرجات المعيارية وفقد الحزم والأدلة", stage_z)
        s4 = self._run_stage(4, "v5_joint_tracking", "التوطين المشترك متعدد المصادر وإدارة المسارات", stage_track)
        s5 = self._run_stage(5, "v5_results_export", "ملخص النتائج والتصدير والتحقق الاختياري", stage_export)

        return json_safe(
            {
                "pipeline_id": "pipeline_a_v5",
                "load": s1["metrics"],
                "calibration": s2["metrics"],
                "z_scoring": s3["metrics"],
                "tracking": s4["metrics"],
                "export": s5["metrics"],
            }
        )
