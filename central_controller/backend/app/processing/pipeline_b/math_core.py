"""Exact mathematical functions and classes extracted from wifi_localization_analysis_and_tracking.ipynb."""

from __future__ import annotations

from itertools import combinations, product
from time import perf_counter
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from scipy.cluster.hierarchy import fcluster, linkage
from scipy.ndimage import find_objects, label, maximum_filter
from scipy.optimize import linear_sum_assignment
from scipy.spatial.distance import cdist, pdist

KEY = ["Receiver", "Transmitter"]
REQUIRED_COLS = ["Scan_Start", "Scan_End", "Scan_ID", "Session_ID", "Receiver", "Transmitter", "RSSI_dBm", "Status"]
SOURCE_FIELDS = ["Start", "Period", "Rank", "X", "Y", "Score", "Support", "Links", "Independent", "Prominence"]


class Unavailable(Exception):
    """Known missing prerequisite, keeping code bugs visible."""


def subset_df(d: pd.DataFrame, a: pd.Timestamp, b: pd.Timestamp) -> pd.DataFrame:
    return d.loc[d.Scan_Start.ge(a) & d.Scan_Start.lt(b)]


def phase_df(d: pd.DataFrame, periods: Dict[str, Tuple[pd.Timestamp, pd.Timestamp, str]], p: str) -> pd.DataFrame:
    return subset_df(d, periods[p][0], periods[p][1])


def stats(s: pd.Series) -> Dict[str, Any]:
    a = s.describe(percentiles=[0.05, 0.25, 0.50, 0.75, 0.95]).to_dict()
    return dict(a, Unique=int(s.nunique()), Median=s.median())


def link_stats(d: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (r, t), g in d.groupby(KEY, dropna=False):
        values = g.RSSI_dBm.dropna()
        s = g.dropna(subset=["Scan_Start", "RSSI_dBm"]).sort_values("Scan_Start", kind="stable")
        gap = s.Scan_Start.diff().dt.total_seconds()
        diff = s.RSSI_dBm.diff().dropna()
        duration = gap.sum()
        spans = s.Scan_Start.groupby(s.RSSI_dBm.diff().ne(0).cumsum()).agg(["min", "max"])
        change = int(diff.ne(0).sum())
        rows.append(
            dict(
                Receiver=r,
                Transmitter=t,
                Rows=len(g),
                Timed=len(s),
                Pairs=len(diff),
                Repeats=int(diff.eq(0).sum()),
                Repeated=diff.eq(0).mean() if len(diff) else np.nan,
                Changes=change,
                AbsChange_dB=diff.abs().mean() if len(diff) else np.nan,
                Fixed_s=(spans["max"] - spans["min"]).dt.total_seconds().max() if len(s) else np.nan,
                MeanGap_s=gap.mean() if len(gap.dropna()) else np.nan,
                MaxGap_s=gap.max() if len(gap.dropna()) else np.nan,
                Update_Hz=change / duration if duration else np.nan,
                Read_Hz=len(diff) / duration if duration else np.nan,
                **stats(values),
            )
        )
    if not rows:
        return pd.DataFrame(columns=KEY + ["Rows", "Timed", "Pairs", "Repeats", "Repeated"]).set_index(KEY)
    return pd.DataFrame(rows).set_index(KEY).sort_values("Repeated", ascending=False)


def base_quality(q: pd.DataFrame, target_hz: float, sigma_floor: float) -> pd.Series:
    rate = (q.Update_Hz / target_hz).clip(0, 1)
    return np.cbrt(q.Timed / q.Rows * rate * (1 - q.Repeated)) / (1 + q.REF_SD / sigma_floor)


def grid_df(v: pd.Series, rx: List[str], tx: List[str]) -> pd.DataFrame:
    return v.unstack().reindex(index=rx, columns=tx)


class GeometryContext:
    """Holds room grid, device coordinates, link sets, spatial weights, and crossings."""

    def __init__(
        self,
        devices: Dict[str, Tuple[float, float]],
        room_length: float,
        room_width: float,
        cell_size: float,
        pixel: float,
        spatial_sigma: float,
    ):
        self.devices = {k: (float(v[0]), float(v[1])) for k, v in devices.items()}
        self.room_length = float(room_length)
        self.room_width = float(room_width)
        self.cell_size = float(cell_size)
        self.pixel = float(pixel)
        self.spatial_sigma = float(spatial_sigma)

        self.rx = sorted(k for k in self.devices if k.startswith("RX"))
        self.tx = sorted(k for k in self.devices if k.startswith("TX"))
        self.all_pairs = list(product(self.rx, self.tx))
        self.links = [(r, t) for r, t in self.all_pairs if self.devices[r] != self.devices[t]]
        self.cols = pd.MultiIndex.from_tuples(self.all_pairs, names=KEY)
        self.use = pd.MultiIndex.from_tuples(self.links, names=KEY)
        self.names = ["-".join(k) for k in self.links]
        self.ok_mask = pd.DataFrame(
            [[self.devices[r] != self.devices[t] for t in self.tx] for r in self.rx],
            index=self.rx,
            columns=self.tx,
        )

        self.xs = np.arange(self.pixel / 2, self.room_length, self.pixel)
        self.ys = np.arange(self.pixel / 2, self.room_width, self.pixel)
        self.XX, self.YY = np.meshgrid(self.xs, self.ys)

        self._geom_cache: Optional[Tuple[np.ndarray, np.ndarray, np.ndarray]] = None
        self._weights_cache: Dict[Tuple[str, float, Optional[float]], np.ndarray] = {}
        self._crossings_cache: Optional[Tuple[np.ndarray, np.ndarray]] = None

    def link_weight(self, rx_id: str, tx_id: str) -> np.ndarray:
        (x1, y1), (x2, y2) = self.devices[rx_id], self.devices[tx_id]
        d1 = np.hypot(self.XX - x1, self.YY - y1)
        d2 = np.hypot(self.XX - x2, self.YY - y2)
        excess = d1 + d2 - np.hypot(x1 - x2, y1 - y2)
        return np.exp(-(excess ** 2) / (2 * self.spatial_sigma ** 2))

    def geometry(self) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        if self._geom_cache is None:
            a = np.array([self.devices[r] for r, _ in self.links], dtype=float)
            b = np.array([self.devices[t] for _, t in self.links], dtype=float)
            length = np.linalg.norm(a - b, axis=1)
            self._geom_cache = (a, b, length)
        return self._geom_cache

    def weights(self, model: str, width: float, freq: Optional[float] = None) -> np.ndarray:
        key = (model, float(width), float(freq) if freq is not None else None)
        if key in self._weights_cache:
            return self._weights_cache[key]
        if model == "original":
            res = np.stack([self.link_weight(r, t) for r, t in self.links])
            self._weights_cache[key] = res
            return res
        if width <= 0 or model not in ("excess", "fresnel"):
            raise ValueError("راجع النموذج وعرضه")
        if model == "fresnel" and (freq is None or freq <= 0):
            raise Unavailable("أدخل frequency_ghz الفعلي لاختبار فرينل")
        mats = []
        for a, b, L in zip(*self.geometry()):
            d1 = np.hypot(self.XX - a[0], self.YY - a[1])
            d2 = np.hypot(self.XX - b[0], self.YY - b[1])
            if model == "excess":
                distance = d1 + d2 - L
            else:
                u = (b - a) / L
                h = (self.XX - a[0]) * u[0] + (self.YY - a[1]) * u[1]
                perp = np.abs((self.XX - a[0]) * u[1] - (self.YY - a[1]) * u[0])
                radius = np.sqrt(np.maximum(0, 0.299792458 / freq * h * (L - h) / L))
                distance = np.divide(perp, radius, out=np.full_like(h, np.inf), where=radius > 0)
            mats.append(np.exp(-0.5 * (distance / width) ** 2))
        res = np.stack(mats)
        self._weights_cache[key] = res
        return res

    def original_weights(self) -> np.ndarray:
        return self.weights("original", self.spatial_sigma)

    def crossings(self) -> Tuple[np.ndarray, np.ndarray]:
        if self._crossings_cache is not None:
            return self._crossings_cache
        a, b, length = self.geometry()
        u = b - a
        angles = np.degrees(np.arccos(np.clip(np.abs((u / length[:, None]) @ (u / length[:, None]).T), 0, 1)))
        xy = np.full((len(a), len(a), 2), np.nan)
        for i, j in combinations(range(len(a)), 2):
            mat = np.column_stack([u[i], -u[j]])
            if abs(np.linalg.det(mat)) < 1e-9:
                continue
            h = np.linalg.solve(mat, a[j] - a[i])
            if np.all((h >= 0) & (h <= 1)):
                xy[i, j] = xy[j, i] = a[i] + h[0] * u[i]
        self._crossings_cache = (angles, xy)
        return self._crossings_cache

    def find_cell(self, x: float, y: float) -> str:
        col = min(int(x // self.cell_size), int(np.ceil(self.room_length / self.cell_size)) - 1)
        row = min(int(y // self.cell_size), int(np.ceil(self.room_width / self.cell_size)) - 1)
        return f"C_{row}_{col}"


def window_table(
    clean_data: pd.DataFrame,
    start: pd.Timestamp,
    end: pd.Timestamp,
    delta: pd.Timedelta,
    step: pd.Timedelta,
    geom: GeometryContext,
    min_readings: int,
    alpha: float,
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    idx = pd.date_range(start, end - delta, freq=step)
    count = np.zeros((len(idx), len(geom.all_pairs)), int)
    mean = np.full(count.shape, np.nan)
    std = np.full(count.shape, np.nan)
    for k, g in clean_data.groupby(KEY):
        if k not in geom.cols:
            continue
        j = geom.cols.get_loc(k)
        times = pd.DatetimeIndex(g.Scan_Start)
        left, right = times.searchsorted(idx), times.searchsorted(idx + delta)
        v = g.RSSI_dBm.to_numpy(float)
        count[:, j] = right - left
        for i in np.flatnonzero(right - left >= min_readings):
            part = v[left[i] : right[i]]
            ema = part[0]
            for value in part[1:]:
                ema = alpha * value + (1 - alpha) * ema
            mean[i, j] = ema
            std[i, j] = part.std(ddof=1) if len(part) > 1 else np.nan
    return tuple(pd.DataFrame(x, index=idx, columns=geom.cols) for x in (mean, std, count))


def period_rows(table: pd.DataFrame, periods: Dict[str, Tuple[pd.Timestamp, pd.Timestamp, str]], p: str, delta: pd.Timedelta) -> pd.DataFrame:
    a, b, _ = periods[p]
    return table.loc[(table.index >= a) & (table.index + delta <= b)]


def link_z(m: pd.DataFrame, ref_matrix: pd.DataFrame, sigma_matrix: pd.DataFrame, ok_mask: pd.DataFrame) -> pd.DataFrame:
    return ((m - ref_matrix) / sigma_matrix).where(ok_mask)


def hit_mask(z: pd.DataFrame, z_threshold: float, attenuation_only: bool) -> pd.DataFrame:
    return (z < -z_threshold) if attenuation_only else (z.abs() > z_threshold)


def evidence(z: pd.DataFrame, z_floor: float, attenuation_only: bool) -> pd.DataFrame:
    e = (-z if attenuation_only else z.abs()) - z_floor
    return e.clip(lower=0).fillna(0)


def vectors(z: pd.DataFrame, geom: GeometryContext, z_floor: float, attenuation_only: bool) -> Tuple[np.ndarray, np.ndarray]:
    e = evidence(z, z_floor, attenuation_only)
    ev = np.array([e.loc[r, t] for r, t in geom.links], dtype=float)
    va = np.array([0.0 if np.isnan(z.loc[r, t]) else 1.0 for r, t in geom.links], dtype=float)
    return ev, va


def heat_from(ev: np.ndarray, va: np.ndarray, W_stack: np.ndarray, XX_shape: Tuple[int, int], den_reg: float) -> np.ndarray:
    den = np.tensordot(va, W_stack, axes=1)
    if den.max() == 0:
        return np.zeros(XX_shape)
    num = np.tensordot(ev, W_stack, axes=1)
    return num / (den + den_reg * den.max())


def refine(heat: np.ndarray, iy: int, ix: int, geom: GeometryContext, local_radius: float, peak_level: float) -> Tuple[float, float]:
    peak = heat[iy, ix]
    near = np.hypot(geom.XX - geom.XX[iy, ix], geom.YY - geom.YY[iy, ix]) <= local_radius
    mask = near & (heat >= peak_level * peak)
    w = heat[mask]
    return float((geom.XX[mask] * w).sum() / w.sum()), float((geom.YY[mask] * w).sum() / w.sum())


def find_sources_original(
    z: pd.DataFrame,
    min_peak: float,
    geom: GeometryContext,
    W_stack: np.ndarray,
    cfg: Dict[str, Any],
    initial: Optional[np.ndarray] = None,
) -> List[Dict[str, Any]]:
    ev, va = vectors(z, geom, float(cfg["z_floor"]), bool(cfg["attenuation_only"]))
    ev = ev.copy()
    found: List[Dict[str, Any]] = []
    first_peak: Optional[float] = None
    max_sources = int(cfg["max_sources"])
    min_rel = float(cfg["min_relative_score"])
    den_reg = float(cfg["den_reg"])
    support_weight = float(cfg["support_weight"])
    min_support = int(cfg["min_support_links"])
    local_radius = float(cfg["local_radius"])
    peak_level = float(cfg["peak_level"])
    min_sep = float(cfg["min_separation"])
    suppress_gain = float(cfg["suppress_gain"])

    for _ in range(max_sources + 2):
        if len(found) >= max_sources:
            break
        heat = initial if first_peak is None and initial is not None else heat_from(ev, va, W_stack, geom.XX.shape, den_reg)
        peak = heat.max()
        if first_peak is None:
            first_peak = peak
        if peak < min_peak or peak < min_rel * first_peak:
            break
        iy, ix = np.unravel_index(heat.argmax(), heat.shape)
        w_here = W_stack[:, iy, ix]
        support = int(((w_here >= support_weight) & (ev > 0)).sum())
        if support >= min_support:
            x, y = refine(heat, iy, ix, geom, local_radius, peak_level)
            apart = all(np.hypot(x - f["X"], y - f["Y"]) >= min_sep for f in found)
            if apart:
                found.append(
                    {
                        "X": x,
                        "Y": y,
                        "Score": float(peak),
                        "Support": support,
                        "Links": tuple(int(k) for k in np.flatnonzero((w_here >= support_weight) & (ev > 0))),
                    }
                )
        ev = ev * (1 - np.minimum(1.0, suppress_gain * w_here))
    return found


def independent_links(
    ids: Tuple[int, ...],
    x: float,
    y: float,
    corr: np.ndarray,
    geom: GeometryContext,
    imp: Dict[str, Any],
) -> Tuple[int, ...]:
    angles, xy = geom.crossings()
    chosen: List[int] = []
    angle_deg = float(imp["angle_deg"])
    cross_m = float(imp["cross_m"])
    corr_limit = float(imp["corr_limit"])
    for i in ids:
        if all(
            angles[i, j] >= angle_deg
            and np.linalg.norm(xy[i, j] - np.array([x, y])) <= cross_m
            and not abs(corr[i, j]) >= corr_limit
            for j in chosen
        ):
            chosen.append(i)
    return tuple(chosen)


def proposed_heat(W: np.ndarray, ev: np.ndarray, va: np.ndarray, rel: np.ndarray, XX_shape: Tuple[int, int], den_reg: float) -> np.ndarray:
    den = np.einsum("i,ijk->jk", va * rel, W)
    if den.max() == 0:
        return np.zeros(XX_shape)
    return np.einsum("i,ijk->jk", ev * rel, W) / (den + den_reg * den.max())


def local_peaks(h: np.ndarray, minimum: float, audit: Dict[str, int], pixel: float, imp: Dict[str, Any]) -> List[Tuple[float, int, int, float]]:
    if h.max() < minimum:
        return []
    labels_arr, _ = label((h == maximum_filter(h, size=3)) & (h >= minimum), structure=np.ones((3, 3)))
    radius = max(1, int(round(float(imp["radius"]) / pixel)))
    prom_thr = float(imp["prominence"])
    candidates = []
    for k, (sy, sx) in enumerate(find_objects(labels_arr), 1):
        pts = np.argwhere(labels_arr[sy, sx] == k)
        y, x = pts[np.argmin(np.linalg.norm(pts - pts.mean(axis=0), axis=1))] + [sy.start, sx.start]
        yy, xx = slice(max(y - radius, 0), y + radius + 1), slice(max(x - radius, 0), x + radius + 1)
        edges = [h[j, xx].max() for j in (y - radius, y + radius) if 0 <= j < h.shape[0]]
        edges += [h[yy, j].max() for j in (x - radius, x + radius) if 0 <= j < h.shape[1]]
        prom = (h[y, x] - max(edges, default=0)) / max(h[y, x], 1e-12)
        audit["Local peaks"] += 1
        if prom < prom_thr:
            audit["Low prominence"] += 1
        if prom >= prom_thr:
            candidates.append((float(h[y, x]), int(y), int(x), float(prom)))
    return sorted(candidates, reverse=True)


def extract_improved(
    W: np.ndarray,
    ev: np.ndarray,
    va: np.ndarray,
    rel: np.ndarray,
    corr: np.ndarray,
    h: np.ndarray,
    threshold: float,
    strategy: str,
    audit: Dict[str, int],
    geom: GeometryContext,
    cfg: Dict[str, Any],
) -> List[Dict[str, Any]]:
    imp = cfg["improved"]
    if strategy not in {"local", "nms", "soft"}:
        raise ValueError("استراتيجية غير معرّفة")
    if va.sum() < int(cfg["min_valid_links"]):
        audit["Insufficient data"] = 1
        return []
    if h.max() < threshold:
        audit["Below threshold"] = 1
        return []
    found: List[Dict[str, Any]] = []
    minimum = max(threshold, float(cfg["min_relative_score"]) * h.max())
    max_sources = int(cfg["max_sources"])
    support_weight = float(cfg["support_weight"])
    den_reg = float(cfg["den_reg"])
    local_radius = float(cfg["local_radius"])
    peak_level = float(cfg["peak_level"])
    ev_cur = ev.copy()
    h_cur = h

    while len(found) < max_sources:
        before = len(found)
        w = None
        for score, iy, ix, prom in local_peaks(h_cur, minimum, audit, geom.pixel, imp):
            x, y = refine(h_cur, iy, ix, geom, local_radius, peak_level)
            if strategy != "local" and any(np.hypot(x - s["X"], y - s["Y"]) < float(imp["separation"]) for s in found):
                audit["Too close"] += 1
                continue
            w = W[:, iy, ix]
            support = np.flatnonzero((ev_cur * rel > 0) & (w >= support_weight))
            ids = tuple(int(i) for i in sorted(support, key=lambda i: -ev_cur[i] * rel[i] * w[i]))
            unique = independent_links(ids, x, y, corr, geom, imp)
            if len(ids) < int(imp["min_support"]):
                audit["Weak support"] += 1
                continue
            if len(unique) < int(imp["min_independent"]):
                audit["Shared geometry"] += 1
                continue
            found.append(
                dict(
                    X=x,
                    Y=y,
                    Score=score,
                    Support=len(ids),
                    Links=ids,
                    Independent=len(unique),
                    Prominence=prom,
                )
            )
            if strategy == "soft" or len(found) >= max_sources:
                break
        if strategy != "soft" or len(found) == before or len(found) >= max_sources:
            break
        ev_cur = ev_cur * (1 - np.clip(float(imp["gain"]) * w, 0.0, float(imp["soft_cap"])))
        h_cur = proposed_heat(W, ev_cur, va, rel, geom.XX.shape, den_reg)
    return found


def cluster_sources(src: pd.DataFrame, cluster_radius: float, min_cluster_windows: int, return_labels: bool = False):
    if src.empty and return_labels:
        return pd.Series(index=src.index, dtype=int)
    if src.empty:
        return pd.DataFrame(columns=["Cluster", "X", "Y", "Windows", "MeanScore", "First", "Last", "Name"])
    order = src.sort_values("Score", ascending=False)
    centers: List[Tuple[float, float]] = []
    labels: Dict[Any, int] = {}
    for idx, row in order.iterrows():
        best = None
        for c, (cx, cy) in enumerate(centers):
            if np.hypot(row["X"] - cx, row["Y"] - cy) <= cluster_radius:
                best = c
                break
        if best is None:
            centers.append((row["X"], row["Y"]))
            best = len(centers) - 1
        labels[idx] = best
    tagged = src.copy()
    tagged["Cluster"] = pd.Series(labels)
    if return_labels:
        return tagged.Cluster
    table = (
        tagged.groupby("Cluster")
        .agg(
            X=("X", "median"),
            Y=("Y", "median"),
            Windows=("Start", "nunique"),
            MeanScore=("Score", "mean"),
            First=("Start", "min"),
            Last=("Start", "max"),
        )
        .reset_index()
    )
    table = table[table["Windows"] >= min_cluster_windows]
    table = table.sort_values("Windows", ascending=False).reset_index(drop=True)
    table["Name"] = ["P%d" % (i + 1) for i in range(len(table))]
    return table


def density_map(src: pd.DataFrame, geom: GeometryContext) -> np.ndarray:
    d = np.zeros(geom.XX.shape)
    for r in src.itertuples():
        d += r.Score * np.exp(-((geom.XX - r.X) ** 2 + (geom.YY - r.Y) ** 2) / (2 * 0.3 ** 2))
    return d


def clustering(src: pd.DataFrame, mode: str, geom: GeometryContext, cluster_radius: float, min_cluster_windows: int):
    tagged = src.copy()
    if mode == "original":
        labels = cluster_sources(src, cluster_radius, min_cluster_windows, True)
        table = cluster_sources(src, cluster_radius, min_cluster_windows, False)
    else:
        labels = (
            fcluster(linkage(src[["X", "Y"]].to_numpy(float), method="complete"), t=cluster_radius, criterion="distance")
            if len(src) > 1
            else np.zeros(len(src), int)
        )
        tagged["Cluster"] = labels
        table = (
            tagged.groupby("Cluster")
            .agg(
                X=("X", "median"),
                Y=("Y", "median"),
                Windows=("Start", "nunique"),
                MeanScore=("Score", "mean"),
                First=("Start", "min"),
                Last=("Start", "max"),
            )
            .reset_index()
        )
        table = table.loc[table.Windows >= min_cluster_windows].sort_values("Windows", ascending=False).copy()
        table["Name"] = [f"C{i + 1}" for i in range(len(table))]
    tagged["Cluster"] = labels
    table = table.copy()
    table["Cell"] = [geom.find_cell(x, y) for x, y in zip(table.X, table.Y)]
    spread = []
    for r in table.itertuples():
        g = tagged.loc[tagged.Cluster == r.Cluster]
        spread.append(np.quantile(np.hypot(g.X - r.X, g.Y - r.Y), [0.5, 0.9]))
    table["Median_m"] = [s[0] for s in spread]
    table["P90_m"] = [s[1] for s in spread]
    xy = table[["X", "Y"]].to_numpy(float) if len(table) else np.empty((0, 2), dtype=float)
    separation = pd.DataFrame(cdist(xy, xy), columns=table.Name, index=table.Name) if len(table) else pd.DataFrame()
    return table, separation, tagged


def assign_gt(distances: np.ndarray, gate: float) -> List[Tuple[int, int]]:
    cost = np.where(distances <= gate, distances, 1e8)
    rows, cols = linear_sum_assignment(cost)
    return [(int(i), int(j)) for i, j in zip(rows, cols) if cost[i, j] < 1e8]


def evaluate_gt(pred: pd.DataFrame, truth: Optional[pd.DataFrame], gt_gate_m: float, identity: Optional[str] = None) -> Dict[str, Any]:
    if truth is None or truth.empty:
        return {}
    errors: List[float] = []
    last: Dict[str, Any] = {}
    switches = 0
    total = 0
    groups = {t: g for t, g in pred.groupby("Start")}
    for t, g in truth.groupby("Start", sort=True):
        estimated = groups.get(t)
        if estimated is None:
            continue
        total += len(estimated)
        distances = cdist(g[["X", "Y"]], estimated[["X", "Y"]].to_numpy(float))
        for i, j in assign_gt(distances, gt_gate_m):
            errors.append(float(distances[i, j]))
            if identity:
                key, tid = g.ID.iloc[i], estimated[identity].iloc[j]
                switches += int(key in last and last[key] != tid)
                last[key] = tid
    tp = len(errors)
    result: Dict[str, Any] = {
        "GT windows": int(truth.Start.nunique()),
        "Localization Error (m)": float(np.mean(errors)) if tp else np.nan,
        "TP": tp,
        "FP": total - tp,
        "FN": len(truth) - tp,
        "Precision": tp / total if total else np.nan,
        "Recall": tp / len(truth),
        "F1": 2 * tp / (total + len(truth)),
    }
    if identity:
        result.update({"ID Switches": switches, "MOTA": 1 - (len(truth) + total - 2 * tp + switches) / len(truth)})
    return result


def build_tracks(
    src: pd.DataFrame,
    windows_idx: pd.DatetimeIndex,
    *,
    max_step: float,
    max_gap: int,
    min_track_len: int,
    window_seconds: float,
    smooth_window: int,
    person_start: pd.Timestamp,
) -> pd.DataFrame:
    times = windows_idx
    active, finished = [], []
    next_id = 0
    for t in times:
        dets = src[src["Start"] == t][["X", "Y", "Score"]].to_numpy()
        matched_tracks, matched_dets = set(), set()
        if active and len(dets):
            cost = np.full((len(active), len(dets)), 1e6)
            for i, tr in enumerate(active):
                lx, ly = tr["pts"][-1][1], tr["pts"][-1][2]
                limit = max_step * (1 + 0.5 * tr["miss"])
                for j, d in enumerate(dets):
                    dist = np.hypot(d[0] - lx, d[1] - ly)
                    if dist <= limit:
                        cost[i, j] = dist
            rows_i, cols_j = linear_sum_assignment(cost)
            for i, j in zip(rows_i, cols_j):
                if cost[i, j] < 1e6:
                    active[i]["pts"].append((t, dets[j][0], dets[j][1], dets[j][2]))
                    active[i]["miss"] = 0
                    matched_tracks.add(i)
                    matched_dets.add(j)
        for i, tr in enumerate(active):
            if i not in matched_tracks:
                tr["miss"] += 1
        still = []
        for tr in active:
            if tr["miss"] > max_gap:
                finished.append(tr)
            else:
                still.append(tr)
        active = still
        for j, d in enumerate(dets):
            if j not in matched_dets:
                active.append({"id": next_id, "pts": [(t, d[0], d[1], d[2])], "miss": 0})
                next_id += 1
    finished.extend(active)

    rows = []
    for tr in finished:
        if len(tr["pts"]) < min_track_len:
            continue
        for t, x, y, s in tr["pts"]:
            rows.append({"TrackId": tr["id"], "Start": t, "X": x, "Y": y, "Score": s})
    out = pd.DataFrame(rows, columns=["TrackId", "Start", "X", "Y", "Score"])
    if out.empty:
        return out.reindex(columns=list(out) + ["Track", "Time", "Xs", "Ys", "T"])
    order = out.groupby("TrackId")["Start"].min().sort_values().index
    names = {tid: f"T{i + 1}" for i, tid in enumerate(order)}
    out["Track"] = out["TrackId"].map(names)
    out = out.sort_values(["Track", "Start"]).reset_index(drop=True)
    out["Time"] = out["Start"] + pd.Timedelta(seconds=window_seconds / 2)
    for col in ("X", "Y"):
        out[col + "s"] = out.groupby("Track")[col].transform(
            lambda s: s.rolling(smooth_window, center=True, min_periods=1).mean()
        )
    out["T"] = (out["Time"] - person_start).dt.total_seconds()
    return out


def track_metrics(tracks: pd.DataFrame, move_threshold: float) -> pd.DataFrame:
    rows = []
    for name, g in tracks.groupby("Track"):
        xs_, ys_ = g["Xs"].to_numpy(), g["Ys"].to_numpy()
        length = float(np.hypot(np.diff(xs_), np.diff(ys_)).sum())
        net = float(np.hypot(xs_[-1] - xs_[0], ys_[-1] - ys_[0]))
        duration = float((g["Time"].iloc[-1] - g["Time"].iloc[0]).total_seconds())
        rows.append(
            {
                "Track": name,
                "Points": int(len(g)),
                "From": g["Time"].iloc[0].strftime("%H:%M:%S"),
                "To": g["Time"].iloc[-1].strftime("%H:%M:%S"),
                "Duration_s": round(duration, 1),
                "Path_m": round(length, 2),
                "Net_m": round(net, 2),
                "Speed_mps": round(length / duration, 3) if duration > 0 else 0.0,
                "Start": f"({xs_[0]:.2f}, {ys_[0]:.2f})",
                "End": f"({xs_[-1]:.2f}, {ys_[-1]:.2f})",
                "Status": "متحرك" if net >= move_threshold else "شبه ثابت",
            }
        )
    return pd.DataFrame(rows)


class KalmanTrack:
    def __init__(self, tid: int, x: float, y: float, meas_std: float, confirm_hits: int):
        self.id = tid
        self.x = np.array([x, y, 0.0, 0.0], dtype=float)
        self.P = np.diag([meas_std ** 2, meas_std ** 2, 0.5 ** 2, 0.5 ** 2])
        self.hits = 1
        self.miss = 0
        self.confirmed = confirm_hits <= 1
        self.measured = True
        self.confirm_hits = confirm_hits
        self.H = np.array([[1.0, 0, 0, 0], [0, 1.0, 0, 0]])
        self.R = np.eye(2) * meas_std ** 2

    def predict(self, dt: float, vel_decay: float, accel_std: float) -> None:
        F = np.array([[1, 0, dt, 0], [0, 1, 0, dt], [0, 0, vel_decay, 0], [0, 0, 0, vel_decay]], dtype=float)
        q = accel_std ** 2
        Q = q * np.array(
            [
                [dt ** 4 / 4, 0, dt ** 3 / 2, 0],
                [0, dt ** 4 / 4, 0, dt ** 3 / 2],
                [dt ** 3 / 2, 0, dt ** 2, 0],
                [0, dt ** 3 / 2, 0, dt ** 2],
            ]
        )
        self.x = F @ self.x
        self.P = F @ self.P @ F.T + Q
        self.measured = False

    def update(self, z: Tuple[float, float]) -> None:
        S = self.H @ self.P @ self.H.T + self.R
        K = self.P @ self.H.T @ np.linalg.inv(S)
        self.x = self.x + K @ (np.asarray(z, dtype=float) - self.H @ self.x)
        self.P = (np.eye(4) - K @ self.H) @ self.P
        self.hits += 1
        self.miss = 0
        self.measured = True
        if self.hits >= self.confirm_hits:
            self.confirmed = True


class OnlineTracker:
    def __init__(
        self,
        *,
        room_length: float,
        room_width: float,
        track_dt: float,
        meas_std: float,
        accel_std: float,
        vel_decay: float,
        gate: float,
        confirm_hits: int,
        miss_limit: int,
    ):
        self.room_length = room_length
        self.room_width = room_width
        self.track_dt = track_dt
        self.meas_std = meas_std
        self.accel_std = accel_std
        self.vel_decay = vel_decay
        self.gate = gate
        self.confirm_hits = confirm_hits
        self.miss_limit = miss_limit
        self.tracks: List[KalmanTrack] = []
        self.next_id = 1

    def step(self, dets: List[Tuple[float, float]]) -> List[Dict[str, Any]]:
        for tr in self.tracks:
            tr.predict(self.track_dt, self.vel_decay, self.accel_std)
        matched_t, matched_d = set(), set()
        if self.tracks and len(dets):
            cost = np.full((len(self.tracks), len(dets)), 1e6)
            for i, tr in enumerate(self.tracks):
                limit = self.gate * (1 + 0.5 * tr.miss)
                for j, d in enumerate(dets):
                    dist = np.hypot(d[0] - tr.x[0], d[1] - tr.x[1])
                    if dist <= limit:
                        cost[i, j] = dist
            ri, cj = linear_sum_assignment(cost)
            for i, j in zip(ri, cj):
                if cost[i, j] < 1e6:
                    self.tracks[i].update(dets[j])
                    matched_t.add(i)
                    matched_d.add(j)
        for i, tr in enumerate(self.tracks):
            if i not in matched_t:
                tr.miss += 1
        self.tracks = [
            tr
            for tr in self.tracks
            if (tr.confirmed and tr.miss <= self.miss_limit) or (not tr.confirmed and tr.miss == 0)
        ]
        for j, d in enumerate(dets):
            if j not in matched_d:
                self.tracks.append(KalmanTrack(self.next_id, d[0], d[1], self.meas_std, self.confirm_hits))
                self.next_id += 1
        snap = []
        for tr in self.tracks:
            snap.append(
                {
                    "Id": tr.id,
                    "X": float(np.clip(tr.x[0], 0, self.room_length)),
                    "Y": float(np.clip(tr.x[1], 0, self.room_width)),
                    "VX": float(tr.x[2]),
                    "VY": float(tr.x[3]),
                    "Confirmed": bool(tr.confirmed),
                    "Measured": bool(tr.measured),
                }
            )
        return snap


def to_polar(x: Any, y: Any, origin: Tuple[float, float]) -> Tuple[np.ndarray, np.ndarray]:
    dx = np.asarray(x, dtype=float) - origin[0]
    dy = np.asarray(y, dtype=float) - origin[1]
    return np.arctan2(dx, dy), np.hypot(dx, dy)
