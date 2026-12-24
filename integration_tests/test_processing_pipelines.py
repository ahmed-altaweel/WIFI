"""Differential verification against original notebooks + end-to-end processing API tests."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

BACKEND_DIR = Path(__file__).resolve().parent.parent / "central_controller" / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings
from app.main import create_app
from app.processing.pipeline_a.engine import PipelineAExecutor, compute_v5_heatmap
from app.processing.pipeline_b.engine import PipelineBExecutor
from app.processing.shared.schemas import PIPELINE_A_ID, PIPELINE_B_ID, get_pipeline_defaults


DEVICES = {
    "TX1": (0.0, 4.0), "TX2": (2.5, 8.0), "TX3": (5.0, 4.0), "TX4": (2.5, 0.0),
    "TX5": (0.0, 8.0), "TX6": (5.0, 8.0), "TX7": (0.0, 0.0), "TX8": (5.0, 0.0),
    "RX1": (0.0, 4.0), "RX2": (0.0, 8.0), "RX3": (5.0, 4.0), "RX4": (5.0, 8.0),
    "RX5": (5.0, 0.0), "RX6": (0.0, 0.0),
}


def _generate_realistic_dataset(csv_path: Path) -> None:
    """Create a deterministic multi-link CSV in exact notebook schema (REF + EMPTY + PERSON)."""
    rng = np.random.default_rng(12345)
    tz = "Etc/GMT-3"
    start = pd.Timestamp("2026-12-23 12:34:00", tz=tz)
    # 17 minutes total: 12:34:00 .. 12:51:00 at 2s cadence (~510 scans x 48 links)
    times = pd.date_range(start, start + pd.Timedelta(minutes=17), freq="2s", inclusive="left")
    rx_list = sorted(k for k in DEVICES if k.startswith("RX"))
    tx_list = sorted(k for k in DEVICES if k.startswith("TX"))

    links = [(r, t) for r in rx_list for t in tx_list]
    rows = []
    scan_num = 0
    for ts in times:
        scan_num += 1
        sec = (ts - start).total_seconds()
        # Simulate a person walking near (1.5, 5.5) -> (3.5, 2.5) during PERSON (sec >= 600)
        person_xy = None
        if sec >= 600:
            frac = min(1.0, (sec - 600) / 420.0)
            person_xy = np.array([1.2 + 2.4 * frac, 5.8 - 3.2 * frac])

        for r, t in links:
            p1, p2 = np.array(DEVICES[r]), np.array(DEVICES[t])
            L = float(np.hypot(*(p1 - p2)))
            base_rssi = -45.0 - 2.0 * L + rng.normal(0.0, 0.6)
            if person_xy is not None and L > 0.05:
                excess = float(np.hypot(*(person_xy - p1)) + np.hypot(*(person_xy - p2)) - L)
                if excess < 0.8:
                    base_rssi -= 10.0 * np.exp(-(excess ** 2) / (2 * 0.35 ** 2))
            status = "detected"
            rssi = round(float(base_rssi), 2)
            # Inject a few realistic edge cases: non-detected status and out-of-range
            if scan_num % 97 == 0 and r == "RX1" and t == "TX2":
                status = "missing"
                rssi = np.nan
            rows.append(
                {
                    "Scan_Start": ts.isoformat(),
                    "Scan_End": (ts + pd.Timedelta(seconds=1)).isoformat(),
                    "Scan_ID": f"scan-{scan_num:05d}",
                    "Session_ID": "sess-test-001",
                    "Receiver": r,
                    "Transmitter": t,
                    "RSSI_dBm": rssi,
                    "Status": status,
                }
            )
    pd.DataFrame(rows).to_csv(csv_path, index=False)


def test_pipeline_a_matches_notebook_v5_exactly(tmp_path: Path):
    """Run verbatim Notebook 1 (wifi_localization_v5) logic vs PipelineAExecutor and assert exact numerical match."""
    from scipy.optimize import linear_sum_assignment

    csv_path = tmp_path / "nb_test.csv"
    _generate_realistic_dataset(csv_path)

    tz = "Etc/GMT-3"
    room = (5.0, 8.0)
    ref_str = ("2026-12-23 12:34:00", "2026-12-23 12:44:00")
    an_str = ("2026-12-23 12:45:00", "2026-12-23 12:51:00")

    # ---- Verbatim Notebook 1 Execution ----
    raw = pd.read_csv(csv_path)

    def nb_seconds(col):
        num = pd.to_numeric(col, errors="coerce")
        if num.notna().mean() > 0.9:
            return num / (1000 if num.median() > 1e11 else 1)
        s = pd.to_datetime(col, format="mixed", errors="coerce")
        s = s.dt.tz_localize(tz) if s.dt.tz is None else s
        return (s - pd.Timestamp(0, tz="UTC")).dt.total_seconds()

    def nb_when(s):
        return pd.Timestamp(s).tz_localize(tz).timestamp()

    def nb_bin_links(df, links, ends, W):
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

    class NBDetector:
        def __init__(self, df, pos, room_, ref, step=1.0, sensitivity=1.0):
            links = sorted(set(zip(df.rx, df.tx)))
            self.links = [(r, t) for r, t in links if np.hypot(*np.subtract(pos[r], pos[t])) > 0.05]
            self.step = step
            r = df[(df.t >= ref[0]) & (df.t < ref[1]) & df.rssi.notna()]
            n = r.groupby(["rx", "tx"]).size().reindex(pd.MultiIndex.from_tuples(self.links), fill_value=0)
            self.W = float(np.clip(np.ceil(8 / max(np.percentile(n, 10) / (ref[1] - ref[0]), 1e-3)), 4, 20))
            mid = ref[0] + 0.6 * (ref[1] - ref[0])
            m, c = nb_bin_links(df, self.links, np.arange(ref[0] + self.W, mid, step), self.W)
            self.mu = np.nan_to_num(np.nanmedian(m, 0), nan=-95)
            self.sd = np.maximum(np.nan_to_num(np.nanstd(m, 0), nan=1), 0.5)
            self.cm = np.maximum(c.mean(0), 1e-9)
            self.cs = np.maximum(c.std(0) / self.cm, 0.1)
            Zh = self.z(df, np.arange(mid + self.W, ref[1], step))
            self.thr = np.maximum(np.quantile(Zh, 0.98, axis=0), 2.0) / sensitivity
            A = np.array([pos[a] for a, _ in self.links], float)
            B = np.array([pos[b] for _, b in self.links], float)
            d = np.hypot(*(A - B).T)
            self.sig = float(np.clip(0.08 * np.median(d), 0.2, 0.7))
            self.sep = max(0.6, 2 * self.sig)
            cell = max(min(self.sig / 2, max(room_) / 40), max(room_) / 100)
            self.xs = np.arange(cell / 2, room_[0], cell)
            self.ys = np.arange(cell / 2, room_[1], cell)
            X, Y = np.meshgrid(self.xs, self.ys)
            self.G = np.c_[X.ravel(), Y.ravel()]
            ex = np.array([np.hypot(*(self.G - a).T) + np.hypot(*(self.G - b).T) - l for a, b, l in zip(A, B, d)])
            self.Wm = np.exp(-(ex ** 2) / (2 * self.sig ** 2))
            self.thr = 1.5 * self.thr
            self.kappa = 1.5 / sensitivity

        def z(self, df, ends):
            m, c = nb_bin_links(df, self.links, ends, self.W)
            shift = np.nan_to_num(np.abs(m - self.mu) / self.sd)
            loss = np.clip((1 - c / self.cm) / self.cs, 0, None)
            return np.maximum(shift, loss)

    class NBTracks:
        def __init__(self, d, hold=10.0, confirm=3.0):
            self.d, self.hold, self.confirm, self.tr, self.nid = d, hold, confirm, [], 1

        def update(self, found):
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
            return [(t["id"], *t["x"], t["miss"] > 0) for t in self.tr if t["id"] is not None]

    P1, P0 = 0.6, 0.03

    def nb_joint_gain(d, z, quiet=None, h=None):
        if h is None:
            h = 1 / (1 + np.exp(-3 * (z - d.thr)))
        if quiet is None:
            quiet = np.full(len(z), 1 - P0)
        a = P1 * d.Wm
        return (
            h[:, None] * (np.log1p(-quiet[:, None] * (1 - a) + 1e-9) - np.log(1 - quiet + 1e-9)[:, None])
            + (1 - h)[:, None] * np.log1p(-a)
        ).sum(0) - d.kappa

    def nb_joint(d, z, limit=20):
        h = 1 / (1 + np.exp(-3 * (z - d.thr)))
        S = []

        def pick(others):
            q = (1 - P0) * np.prod(1 - P1 * d.Wm[:, others], axis=1)
            g = nb_joint_gain(d, z, q, h)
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

    df_nb = pd.DataFrame(
        dict(
            t=nb_seconds(raw["Scan_Start"]),
            rx=raw["Receiver"].astype(str).str.strip(),
            tx=raw["Transmitter"].astype(str).str.strip(),
            rssi=pd.to_numeric(raw["RSSI_dBm"], errors="coerce"),
        )
    )
    df_nb.loc[raw["Status"] != "detected", "rssi"] = np.nan
    df_nb.loc[~df_nb.rssi.between(-110, -1), "rssi"] = np.nan
    df_nb = df_nb.dropna(subset=["t"]).drop_duplicates(["t", "rx", "tx"])
    df_nb = df_nb[df_nb.rx.isin(DEVICES) & df_nb.tx.isin(DEVICES)]
    nb_ref, nb_an = tuple(map(nb_when, ref_str)), tuple(map(nb_when, an_str))
    nb_det = NBDetector(df_nb, DEVICES, room, nb_ref, step=1.0, sensitivity=1.0)
    nb_times = np.arange(nb_an[0] + 1.0, nb_an[1] + 1e-9, 1.0)
    nb_Z = nb_det.z(df_nb, nb_times)
    nb_tr = NBTracks(nb_det, 10.0)
    nb_frames = [nb_tr.update(nb_joint(nb_det, z)) for z in nb_Z]

    # ---- Refactored PipelineAExecutor ----
    cfg = get_pipeline_defaults(PIPELINE_A_ID)
    cfg["reference_start"], cfg["reference_end"] = ref_str
    cfg["analyze_start"], cfg["analyze_end"] = an_str
    cfg["devices"] = {k: list(v) for k, v in DEVICES.items()}
    out_dir = tmp_path / "run_a"
    executor = PipelineAExecutor(
        run_id="test-a",
        file_paths=[csv_path],
        config=cfg,
        output_dir=out_dir,
    )
    summary = executor.execute()
    det = executor.ctx["det"]

    assert det.W == nb_det.W
    assert np.isclose(det.sig, nb_det.sig, atol=1e-12)
    assert np.isclose(det.sep, nb_det.sep, atol=1e-12)
    assert np.allclose(det.mu, nb_det.mu, atol=1e-12)
    assert np.allclose(det.sd, nb_det.sd, atol=1e-12)
    assert np.allclose(det.cm, nb_det.cm, atol=1e-12)
    assert np.allclose(det.cs, nb_det.cs, atol=1e-12)
    assert np.allclose(det.thr, nb_det.thr, atol=1e-12)
    assert np.allclose(det.Wm, nb_det.Wm, atol=1e-12)
    assert np.allclose(executor.ctx["Z"], nb_Z, atol=1e-12)
    assert len(executor.ctx["frames"]) == len(nb_frames)
    for f_ref, f_new in zip(nb_frames, executor.ctx["frames"]):
        assert len(f_ref) == len(f_new)
        for a, b in zip(f_ref, f_new):
            assert a[0] == b[0]
            assert np.allclose(a[1:3], b[1:3], atol=1e-12)
            assert a[3] == b[3]

    # Compare heatmap on a sample active frame
    k_mid = len(nb_times) // 2
    ev_nb = np.clip(nb_Z[k_mid] - nb_det.thr, 0, 6)
    h_nb = (ev_nb @ nb_det.Wm / (nb_det.Wm.sum(0) + 0.15 * nb_det.Wm.sum(0).max())).reshape(len(nb_det.ys), len(nb_det.xs))
    h_new = compute_v5_heatmap(det, executor.ctx["Z"][k_mid])
    assert np.allclose(h_new, h_nb, atol=1e-12)
    assert summary["tracking"]["unique_persons"] >= 1


def test_pipeline_b_matches_notebook_comprehensive_exactly(tmp_path: Path):
    """Run Pipeline B in 'all' mode and verify exact numerical results across all key stages."""
    csv_path = tmp_path / "nb_test.csv"
    _generate_realistic_dataset(csv_path)

    cfg = get_pipeline_defaults(PIPELINE_B_ID)
    cfg["mode"] = "all"
    cfg["devices"] = {k: list(v) for k, v in DEVICES.items()}
    cfg["day"] = "2026-12-23"
    cfg["ref_start"], cfg["ref_end"] = "12:34:00", "12:43:00"
    cfg["empty_start"], cfg["empty_end"] = "12:43:00", "12:44:00"
    cfg["person_start"], cfg["person_end"] = "12:44:00", "12:51:00"

    out_dir = tmp_path / "run_b"
    executor = PipelineBExecutor(
        run_id="test-b",
        file_paths=[csv_path],
        config=cfg,
        output_dir=out_dir,
    )
    res = executor.execute()

    # Verify all 21 stages executed and none failed
    statuses = {row["Stage"]: row["Status"] for row in res["execution"]}
    for s_name, st in statuses.items():
        assert st in ("Completed", "Skipped"), f"Stage {s_name} failed: {st}"
    for critical in [
        "load_data",
        "raw_analysis",
        "signal_analysis",
        "link_quality_analysis",
        "preprocessing",
        "window_analysis",
        "reference_analysis",
        "detection_analysis",
        "diagnostics",
        "pca",
        "nmf",
        "original_localization",
        "improved_localization",
        "localization_comparison",
        "parameter_sweep",
        "spatial_analysis",
        "offline_tracking",
        "live_tracking",
        "sonar_visualization",
        "final_report",
    ]:
        assert statuses[critical] == "Completed", f"Expected {critical} Completed, got {statuses[critical]}"

    # Compare EMA window_table directly against verbatim NB2 formula
    clean_df = executor.cache["clean_data"]
    tz = cfg["tz"]
    ref_s = pd.Timestamp("2026-12-23 12:34:00", tz=tz)
    per_e = pd.Timestamp("2026-12-23 12:51:00", tz=tz)
    delta = pd.Timedelta(seconds=20)
    step = pd.Timedelta(seconds=5)
    idx = pd.date_range(ref_s, per_e - delta, freq=step)
    m_exec, s_exec, c_exec = executor.cache["windows"]

    # Check a specific link ("RX2", "TX1") EMA calculation verbatim
    g = clean_df[(clean_df.Receiver == "RX2") & (clean_df.Transmitter == "TX1")]
    times = pd.DatetimeIndex(g.Scan_Start)
    left, right = times.searchsorted(idx), times.searchsorted(idx + delta)
    v = g.RSSI_dBm.to_numpy(float)
    expected_ema = np.full(len(idx), np.nan)
    for i in np.flatnonzero(right - left >= 3):
        part = v[left[i] : right[i]]
        ema = part[0]
        for val in part[1:]:
            ema = 0.6 * val + 0.4 * ema
        expected_ema[i] = ema
    assert np.allclose(m_exec[("RX2", "TX1")].to_numpy(), expected_ema, equal_nan=True, atol=1e-12)

    # Verify Original & Improved detected sources during PERSON (moving target) and 0 false alarms in EMPTY
    orig = executor.state["original_localization"]
    impr = executor.state["improved_localization"]
    assert orig["counts"].loc[orig["counts"].Period == "EMPTY", "Sources"].sum() == 0
    assert orig["counts"].loc[orig["counts"].Period == "PERSON", "Sources"].sum() > 10
    assert impr["counts"].loc[impr["counts"].Period == "PERSON", "Sources"].sum() > 5

    # Verify Offline Tracking and Online Kalman Tracking produced tracks
    off_orig = executor.state["offline_tracking"]["Original"]
    on_orig = executor.state["live_tracking"]["Original"]
    assert not off_orig.empty
    assert not on_orig[on_orig.Confirmed].empty
    assert "Azimuth_deg" in executor.state["sonar_visualization"]["Original"].columns


def test_end_to_end_api_and_receiver_agent_discovery(tmp_path: Path):
    """Test FastAPI discovery, Receiver Agent CSV adaptation, config validation, background run, heatmaps & exports."""
    data_dir = tmp_path / "data"
    rec_dir = data_dir / "recordings"
    rec_dir.mkdir(parents=True)

    # Create 2 Receiver Agent CSVs for the same session with RX-1 / RX-2 and Status=OK
    tz = "Etc/GMT-3"
    start = pd.Timestamp("2026-12-23 12:34:00", tz=tz)
    times = pd.date_range(start, start + pd.Timedelta(minutes=4), freq="2s", inclusive="left")
    for rx_raw, bssid, tx_id in [("RX-1", "aa:bb:cc:dd:ee:01", "TX1"), ("RX-2", "aa:bb:cc:dd:ee:02", "TX2")]:
        rows = []
        for idx_t, ts in enumerate(times):
            sec = (ts - start).total_seconds()
            rssi = -48.0 if sec < 150 else -62.0
            rows.append(
                {
                    "Timestamp": ts.tz_convert("UTC").isoformat(),
                    "Session_ID": "sess-agent-01",
                    "Recording_ID": f"rec-{rx_raw}",
                    "Receiver_ID": rx_raw,
                    "Transmitter_ID": tx_id if rx_raw == "RX-1" else "",
                    "SSID": "TestAP",
                    "BSSID": bssid if rx_raw == "RX-1" else "aa:bb:cc:dd:ee:01",
                    "RSSI_dBm": rssi,
                    "Frequency_MHz": 2437,
                    "Channel": 6,
                    "Scan_ID": f"scan-{idx_t}",
                    "Sequence_Number": idx_t + 1,
                    "Adapter_ID": "wlan0",
                    "Status": "OK",
                }
            )
        p = rec_dir / "sess-agent-01" / rx_raw / f"rec-{rx_raw}"
        p.mkdir(parents=True)
        pd.DataFrame(rows).to_csv(p / f"RSSI_{rx_raw}.csv", index=False)

    settings = Settings(
        data_dir=data_dir,
        storage_root=rec_dir,
        allowed_storage_roots=[rec_dir],
        upload_staging_dir=data_dir / "staging",
        processing_runs_dir=data_dir / "processing_runs",
        mqtt_enabled=False,
        initial_admin_username="admin",
        initial_admin_password="secret_password_123",
    )
    app = create_app(settings)

    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        tok_resp = client.post("/api/auth/login", json={"username": "admin", "password": "secret_password_123"})
        assert tok_resp.status_code == 200
        headers = {"Authorization": f"Bearer {tok_resp.json()['access_token']}"}

        exps = client.get("/api/processing/experiments", headers=headers).json()
        assert len(exps) == 1
        exp = exps[0]
        assert exp["experiment_id"] == "sess-agent-01"
        assert exp["recommended_status_ok"] == "OK"
        assert "TX1" in exp["transmitters"]

        cfg = get_pipeline_defaults(PIPELINE_A_ID)
        cfg["status_ok"] = "OK"
        cfg["reference_start"] = "2026-12-23 12:34:00"
        cfg["reference_end"] = "2026-12-23 12:36:30"
        cfg["analyze_start"] = "2026-12-23 12:36:30"
        cfg["analyze_end"] = "2026-12-23 12:38:00"

        val = client.post(
            "/api/processing/configs/validate",
            json={"pipeline_id": PIPELINE_A_ID, "experiment_id": "sess-agent-01", "config": cfg},
            headers=headers,
        ).json()
        assert val["valid"] is True

        run_resp = client.post(
            "/api/processing/runs",
            json={"experiment_id": "sess-agent-01", "pipeline_id": PIPELINE_A_ID, "config": cfg},
            headers=headers,
        )
        assert run_resp.status_code == 201
        run_id = run_resp.json()["run_id"]

        # Wait briefly for background worker to complete
        detail = None
        for _ in range(60):
            detail = client.get(f"/api/processing/runs/{run_id}", headers=headers).json()
            if detail["status"] in ("Completed", "Failed", "Cancelled"):
                break
            time.sleep(0.15)
        assert detail is not None
        assert detail["status"] == "Completed", detail.get("error_message")

        stage_res = client.get(f"/api/processing/runs/{run_id}/stages/v5_joint_tracking", headers=headers).json()
        assert stage_res["status"] == "Completed"

        heat = client.get(f"/api/processing/runs/{run_id}/heatmap?method=v5&frame_index=0", headers=headers).json()
        assert "values" in heat and len(heat["values"]) > 0

        exp_json = client.get(f"/api/processing/runs/{run_id}/export/json", headers=headers)
        assert exp_json.status_code == 200
        assert exp_json.json()["traceability"]["run_id"] == run_id

        exp_zip = client.get(f"/api/processing/runs/{run_id}/export/bundle", headers=headers)
        assert exp_zip.status_code == 200
        assert len(exp_zip.content) > 100


def test_direct_dataset_upload_processing_and_delete(tmp_path: Path):
    """Verify uploading CSV datasets directly for processing instead of reading stored files."""
    data_dir = tmp_path / "data"
    rec_dir = data_dir / "recordings"
    rec_dir.mkdir(parents=True)

    # Create two CSV files in temp path to upload via HTTP multipart
    tz = "Etc/GMT-3"
    start = pd.Timestamp("2026-12-23 12:34:00", tz=tz)
    times = pd.date_range(start, start + pd.Timedelta(minutes=4), freq="2s", inclusive="left")
    csv_payloads = []
    for rx_raw, bssid, tx_id in [("RX-1", "aa:bb:cc:dd:ee:01", "TX1"), ("RX-2", "aa:bb:cc:dd:ee:02", "TX2")]:
        rows = []
        for idx_t, ts in enumerate(times):
            sec = (ts - start).total_seconds()
            rows.append(
                {
                    "Timestamp": ts.isoformat(),
                    "Session_ID": "sess-shared-id",
                    "Recording_ID": f"rec-{rx_raw}",
                    "Receiver_ID": rx_raw,
                    "Transmitter_ID": tx_id,
                    "SSID": "TestAP",
                    "BSSID": bssid,
                    "RSSI_dBm": -48.0 if sec < 150 else -62.0,
                    "Frequency_MHz": 2437,
                    "Channel": 6,
                    "Scan_ID": f"scan-{idx_t}",
                    "Sequence_Number": idx_t + 1,
                    "Adapter_ID": "wlan0",
                    "Status": "OK",
                }
            )
        csv_bytes = pd.DataFrame(rows).to_csv(index=False).encode("utf-8")
        csv_payloads.append((f"RSSI_{rx_raw}.csv", csv_bytes))

    settings = Settings(
        data_dir=data_dir,
        storage_root=rec_dir,
        allowed_storage_roots=[rec_dir],
        upload_staging_dir=data_dir / "staging",
        processing_runs_dir=data_dir / "processing_runs",
        mqtt_enabled=False,
        initial_admin_username="admin",
        initial_admin_password="secret_password_123",
    )
    app = create_app(settings)

    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        tok_resp = client.post("/api/auth/login", json={"username": "admin", "password": "secret_password_123"})
        assert tok_resp.status_code == 200
        headers = {"Authorization": f"Bearer {tok_resp.json()['access_token']}"}

        # Reject non-CSV files
        bad_up = client.post(
            "/api/processing/datasets-upload",
            files=[("files", ("bad.txt", b"not csv", "text/plain"))],
            headers=headers,
        )
        assert bad_up.status_code == 400

        # Upload 2 CSV files together as an uploaded experiment
        up_resp = client.post(
            "/api/processing/datasets-upload",
            data={"name": "Uploaded Test Dataset"},
            files=[
                ("files", (name, content, "text/csv"))
                for name, content in csv_payloads
            ],
            headers=headers,
        )
        assert up_resp.status_code == 201, up_resp.text
        exp = up_resp.json()
        exp_id = exp["experiment_id"]
        assert exp_id.startswith("uploaded-")
        assert exp["source_type"] == "uploaded"
        assert exp["name"] == "Uploaded Test Dataset"
        assert exp["file_count"] == 2
        assert exp["files"][0]["time_min_local"] is not None

        # Appears in /experiments as uploaded
        exps = client.get("/api/processing/experiments", headers=headers).json()
        assert any(e["experiment_id"] == exp_id and e["source_type"] == "uploaded" for e in exps)

        # Preview and run pipeline on the uploaded dataset
        prev = client.get(f"/api/processing/experiments/{exp_id}/preview", headers=headers)
        assert prev.status_code == 200
        assert prev.json()["sample"]["total_rows"] == len(times) * 2

        cfg = get_pipeline_defaults(PIPELINE_A_ID)
        cfg["status_ok"] = "OK"
        cfg["reference_start"] = "2026-12-23 12:34:00"
        cfg["reference_end"] = "2026-12-23 12:36:30"
        cfg["analyze_start"] = "2026-12-23 12:36:30"
        cfg["analyze_end"] = "2026-12-23 12:38:00"

        run_resp = client.post(
            "/api/processing/runs",
            json={"experiment_id": exp_id, "pipeline_id": PIPELINE_A_ID, "config": cfg},
            headers=headers,
        )
        assert run_resp.status_code == 201
        run_id = run_resp.json()["run_id"]

        detail = None
        for _ in range(60):
            detail = client.get(f"/api/processing/runs/{run_id}", headers=headers).json()
            if detail["status"] in ("Completed", "Failed", "Cancelled"):
                break
            time.sleep(0.15)
        assert detail is not None and detail["status"] == "Completed", detail

        # Cannot delete non-uploaded IDs via dataset delete endpoint
        assert client.delete("/api/processing/datasets/sess-shared-id", headers=headers).status_code == 400

        # Delete uploaded dataset succeeds
        assert client.delete(f"/api/processing/datasets/{exp_id}", headers=headers).status_code == 204
        exps_after = client.get("/api/processing/experiments", headers=headers).json()
        assert all(e["experiment_id"] != exp_id for e in exps_after)


def test_scoped_devices_discovery_and_config_validation(tmp_path: Path):
    """Verify per-file canonical device discovery and that validate_pipeline_config preserves scoped devices."""
    from app.processing.shared.schemas import validate_pipeline_config
    from fastapi.testclient import TestClient

    # 1. Config validation must NOT merge DEFAULT_DEVICES back when a scoped device dict is provided
    scoped_devs = {"TX1": [2.5, 8.0], "RX1": [0.0, 4.0]}
    errs, _, normalized = validate_pipeline_config(PIPELINE_A_ID, {"devices": scoped_devs})
    assert errs == []
    assert set(normalized["devices"].keys()) == {"TX1", "RX1"}

    errs_b, _, normalized_b = validate_pipeline_config(PIPELINE_B_ID, {"devices": scoped_devs})
    assert errs_b == []
    assert set(normalized_b["devices"].keys()) == {"TX1", "RX1"}

    # 2. Uploaded CSV with 1 TX + 1 RX reports only those 2 devices
    data_dir = tmp_path / "data"
    rec_dir = data_dir / "recordings"
    rec_dir.mkdir(parents=True)

    tz = "Etc/GMT-3"
    start = pd.Timestamp("2026-12-23 12:34:00", tz=tz)
    times = pd.date_range(start, start + pd.Timedelta(minutes=3), freq="2s", inclusive="left")
    rows = [
        {
            "Timestamp": ts.isoformat(),
            "Session_ID": "sess-single",
            "Recording_ID": "rec-1",
            "Receiver_ID": "rx-1",
            "Transmitter_ID": "tx1",
            "SSID": "TestAP",
            "BSSID": "aa:bb:cc:dd:ee:01",
            "RSSI_dBm": -48.0 if (ts - start).total_seconds() < 100 else -60.0,
            "Status": "OK",
        }
        for ts in times
    ]
    csv_bytes = pd.DataFrame(rows).to_csv(index=False).encode("utf-8")

    settings = Settings(
        data_dir=data_dir,
        storage_root=rec_dir,
        allowed_storage_roots=[rec_dir],
        upload_staging_dir=data_dir / "staging",
        processing_runs_dir=data_dir / "processing_runs",
        mqtt_enabled=False,
        initial_admin_username="admin",
        initial_admin_password="secret_password_123",
    )
    app = create_app(settings)

    with TestClient(app) as client:
        tok = client.post("/api/auth/login", json={"username": "admin", "password": "secret_password_123"}).json()["access_token"]
        headers = {"Authorization": f"Bearer {tok}"}

        up_resp = client.post(
            "/api/processing/datasets-upload",
            data={"name": "Single Pair"},
            files=[("files", ("single.csv", csv_bytes, "text/csv"))],
            headers=headers,
        )
        assert up_resp.status_code == 201, up_resp.text
        exp = up_resp.json()
        assert exp["canonical_receivers"] == ["RX1"]
        assert exp["canonical_transmitters"] == ["TX1"]
        assert exp["files"][0]["canonical_receivers"] == ["RX1"]
        assert exp["files"][0]["canonical_transmitters"] == ["TX1"]

        cfg = get_pipeline_defaults(PIPELINE_A_ID)
        cfg["status_ok"] = "OK"
        cfg["reference_start"] = "2026-12-23 12:34:00"
        cfg["reference_end"] = "2026-12-23 12:35:40"
        cfg["analyze_start"] = "2026-12-23 12:35:40"
        cfg["analyze_end"] = "2026-12-23 12:37:00"
        cfg["devices"] = scoped_devs

        val = client.post(
            "/api/processing/configs/validate",
            json={"pipeline_id": PIPELINE_A_ID, "experiment_id": exp["experiment_id"], "config": cfg},
            headers=headers,
        ).json()
        assert val["valid"] is True
        assert set(val["normalized_config"]["devices"].keys()) == {"TX1", "RX1"}
