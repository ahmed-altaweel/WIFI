"""Stage 4A tests: Live Ground Truth export compatibility with Pipeline A & B and P1-6 path-traversal hardening."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.processing.pipeline_a.engine import PipelineAExecutor  # noqa: E402
from app.processing.pipeline_b.engine import PipelineBExecutor  # noqa: E402
from app.processing.shared.schemas import PIPELINE_A_ID, PIPELINE_B_ID, get_pipeline_defaults  # noqa: E402


def _make_settings(tmp_path: Path) -> Settings:
    data_dir = tmp_path / "data"
    storage_root = tmp_path / "recordings"
    return Settings(
        host="127.0.0.1",
        port=0,
        data_dir=data_dir,
        database_url=f"sqlite:///{(data_dir / 'controller.db').as_posix()}",
        storage_root=storage_root,
        allowed_storage_roots=[storage_root],
        upload_staging_dir=tmp_path / "staging",
        processing_runs_dir=data_dir / "runs",
        initial_admin_username="admin",
        initial_admin_password="AdminPassword123!",
        mqtt_enabled=False,
        mqtt_credentials_file=data_dir / "mqtt_creds.json",
    )


def _auth_headers(client: TestClient) -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"username": "admin", "password": "AdminPassword123!"})
    resp.raise_for_status()
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _create_measurement_csv_for_session(csv_path: Path, session_id: str) -> None:
    devices = {
        "TX1": (0.0, 4.0), "TX2": (2.5, 8.0), "TX3": (5.0, 4.0), "TX4": (2.5, 0.0),
        "TX5": (0.0, 8.0), "TX6": (5.0, 8.0), "TX7": (0.0, 0.0), "TX8": (5.0, 0.0),
        "RX1": (0.0, 4.0), "RX2": (0.0, 8.0), "RX3": (5.0, 4.0), "RX4": (5.0, 8.0),
        "RX5": (5.0, 0.0), "RX6": (0.0, 0.0),
    }
    rng = np.random.default_rng(99)
    # 2026-12-23 12:34:00+03:00 .. 12:48:00+03:00 (09:34:00Z .. 09:48:00Z)
    start = pd.Timestamp("2026-12-23T09:34:00Z")
    times = pd.date_range(start, start + pd.Timedelta(minutes=14), freq="2s", inclusive="left")
    rx_list = sorted(k for k in devices if k.startswith("RX"))
    tx_list = sorted(k for k in devices if k.startswith("TX"))
    rows = []
    for k, ts in enumerate(times):
        sec = k * 2
        person_xy = np.array([2.5, 4.0]) if sec >= 480 else None
        for r in rx_list:
            for t in tx_list:
                p1, p2 = np.array(devices[r]), np.array(devices[t])
                L = float(np.hypot(*(p1 - p2)))
                rssi = -45.0 - 2.0 * L + rng.normal(0.0, 0.5)
                if person_xy is not None and L > 0.05:
                    ex = float(np.hypot(*(person_xy - p1)) + np.hypot(*(person_xy - p2)) - L)
                    if ex < 0.8:
                        rssi -= 10.0 * np.exp(-(ex ** 2) / (2 * 0.35 ** 2))
                rows.append(
                    {
                        "Scan_Start": ts.isoformat(),
                        "Scan_End": (ts + pd.Timedelta(seconds=1)).isoformat(),
                        "Scan_ID": f"scan-{k:04d}",
                        "Session_ID": session_id,
                        "Receiver": r,
                        "Transmitter": t,
                        "RSSI_dBm": round(float(rssi), 2),
                        "Status": "detected",
                    }
                )
    pd.DataFrame(rows).to_csv(csv_path, index=False)


def test_save_ground_truth_p1_6_path_traversal_and_validation(tmp_path: Path):
    settings = _make_settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        headers = _auth_headers(client)

        client.post("/api/devices/provision", json={"device_id": "rx-gt"}, headers=headers).raise_for_status()
        sess = client.post(
            "/api/sessions",
            json={
                "name": "GT Security Session",
                "selected_receivers": ["rx-gt"],
                "schema_id": "vtw-default-rssi-v1",
                "output_formats": ["CSV"],
            },
            headers=headers,
        ).json()
        sid = sess["session_id"]

        valid_csv = b"time,person,x,y\n2026-12-23T09:45:00+00:00,1,2.5,4.0\n"

        # 1. Path traversal in experiment_id must be rejected with 4xx and write nothing outside ground_truth
        for bad_exp in ("../secrets", "../../etc", "..", ".", "a/b", "a\\b"):
            resp = client.post(
                "/api/processing/truth-upload",
                params={"experiment_id": bad_exp},
                files={"file": ("truth.csv", valid_csv, "text/csv")},
                headers=headers,
            )
            assert resp.status_code in (400, 403), f"Traversal experiment_id {bad_exp!r} returned {resp.status_code}"
            assert client.get("/api/processing/truth-files", params={"experiment_id": bad_exp}, headers=headers).status_code in (400, 403)

        assert not (settings.data_dir / "secrets").exists()

        # 2. Path traversal in filename must be rejected with 4xx
        for bad_fname in ("../../escape.csv", "../escape.csv", "dir/sub.csv", "bad.txt"):
            resp = client.post(
                "/api/processing/truth-upload",
                params={"experiment_id": sid},
                files={"file": (bad_fname, valid_csv, "text/csv")},
                headers=headers,
            )
            assert resp.status_code in (400, 403), f"Bad filename {bad_fname!r} returned {resp.status_code}"

        # 3. Nonexistent experiment_id must return 404
        resp_missing = client.post(
            "/api/processing/truth-upload",
            params={"experiment_id": "exp-does-not-exist"},
            files={"file": ("truth.csv", valid_csv, "text/csv")},
            headers=headers,
        )
        assert resp_missing.status_code == 404

        # 4. Valid session upload stays strictly inside data_dir/ground_truth/{sid}
        resp_ok = client.post(
            "/api/processing/truth-upload",
            params={"experiment_id": sid},
            files={"file": ("truth.csv", valid_csv, "text/csv")},
            headers=headers,
        )
        assert resp_ok.status_code == 200, resp_ok.text
        saved_path = Path(resp_ok.json()["ground_truth_path"]).resolve()
        gt_dir = (settings.data_dir / "ground_truth" / sid).resolve()
        assert saved_path.is_relative_to(gt_dir)
        assert saved_path.is_file()


def test_live_ground_truth_export_compatible_with_pipeline_a_and_b(tmp_path: Path):
    settings = _make_settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        headers = _auth_headers(client)

        # Verify /api/time returns authoritative UTC timestamp
        t_resp = client.get("/api/time")
        assert t_resp.status_code == 200
        assert "utc_iso" in t_resp.json() and "epoch_seconds" in t_resp.json()

        client.post("/api/devices/provision", json={"device_id": "rx-gt2"}, headers=headers).raise_for_status()
        sess = client.post(
            "/api/sessions",
            json={
                "name": "Dual GT Session",
                "selected_receivers": ["rx-gt2"],
                "schema_id": "vtw-default-rssi-v1",
                "output_formats": ["CSV"],
            },
            headers=headers,
        ).json()
        sid = sess["session_id"]

        # Out-of-bounds marker rejected with 400
        bad_marker = client.post(
            f"/api/sessions/{sid}/ground-truth",
            json={
                "markers": [{"timestamp_utc": "2026-12-23T09:44:00Z", "person": "1", "x": 5.5, "y": 4.0}],
                "room_length": 5.0,
                "room_width": 8.0,
                "format": "both",
            },
            headers=headers,
        )
        assert bad_marker.status_code == 400

        # Build markers spanning 2026-12-23 12:44:00 .. 12:47:00 (+03:00 -> 09:44:00Z .. 09:47:00Z)
        # Include two clicks inside the same 5s bucket for person "1" to verify last-wins deduplication
        # AND a second person "2" at the same timestamp!
        markers = [
            {"timestamp_utc": "2026-12-23T09:44:00.120Z", "person": "1", "x": 2.4, "y": 3.9},
            {"timestamp_utc": "2026-12-23T09:44:00.850Z", "person": "1", "x": 2.5, "y": 4.0},
            {"timestamp_utc": "2026-12-23T09:44:00.300Z", "person": "2", "x": 1.0, "y": 2.0},
        ]
        for sec in range(5, 185, 5):
            ts = (pd.Timestamp("2026-12-23T09:44:00Z") + pd.Timedelta(seconds=sec)).isoformat()
            markers.append({"timestamp_utc": ts, "person": "1", "x": 2.5, "y": 4.0})

        exp_resp = client.post(
            f"/api/sessions/{sid}/ground-truth",
            json={
                "markers": markers,
                "room_length": 5.0,
                "room_width": 8.0,
                "format": "both",
                "align_step_seconds": 5,
                "filename": "live_gt.csv",
                "save_to_server": True,
            },
            headers=headers,
        )
        assert exp_resp.status_code == 200, exp_resp.text
        payload = exp_resp.json()
        assert set(payload["compatible_pipelines"]) == {PIPELINE_A_ID, PIPELINE_B_ID}
        assert payload["columns"] == ["time", "person", "x", "y", "Start", "ID", "X", "Y"]
        gt_path = Path(payload["ground_truth_path"])
        assert gt_path.is_file()

        # Verify listed in /api/processing/truth-files
        listed = client.get("/api/processing/truth-files", params={"experiment_id": sid}, headers=headers).json()
        assert len(listed) == 1 and listed[0]["ground_truth_path"] == str(gt_path)

        # Verify CSV guarantees directly: zero NaNs, zero duplicate (Start, ID), monotonic time per person
        gt_df = pd.read_csv(gt_path, dtype={"ID": str, "person": str})
        assert not gt_df.isna().any().any()
        assert not gt_df.duplicated(["Start", "ID"]).any()
        # Same-second clicks for person "1" kept the last-wins coordinate (2.5, 4.0)
        first_p1 = gt_df[(gt_df["ID"] == "1") & (gt_df["Start"] == "2026-12-23T09:44:00+00:00")].iloc[0]
        assert float(first_p1["x"]) == 2.5 and float(first_p1["y"]) == 4.0
        for _, grp in gt_df.groupby("person"):
            ts_parsed = pd.to_datetime(grp["time"], utc=True)
            assert ts_parsed.is_monotonic_increasing

        # Run actual PipelineAExecutor & PipelineBExecutor against this exact saved GT CSV!
        meas_csv = tmp_path / "meas.csv"
        _create_measurement_csv_for_session(meas_csv, sid)

        cfg_a = get_pipeline_defaults(PIPELINE_A_ID)
        cfg_a["reference_start"] = "2026-12-23 12:34:00"
        cfg_a["reference_end"] = "2026-12-23 12:42:00"
        cfg_a["analyze_start"] = "2026-12-23 12:44:00"
        cfg_a["analyze_end"] = "2026-12-23 12:47:00"
        exec_a = PipelineAExecutor(
            run_id="gt-test-a",
            file_paths=[meas_csv],
            config=cfg_a,
            output_dir=tmp_path / "out_a",
            ground_truth_path=gt_path,
        )
        summary_a = exec_a.execute()
        assert summary_a["export"]["has_ground_truth"] is True
        assert summary_a["export"]["ground_truth"] is not None
        assert summary_a["export"]["ground_truth"]["n_true"] > 0

        cfg_b = get_pipeline_defaults(PIPELINE_B_ID)
        cfg_b["mode"] = "original"
        cfg_b["day"] = "2026-12-23"
        cfg_b["ref_start"], cfg_b["ref_end"] = "12:34:00", "12:41:00"
        cfg_b["empty_start"], cfg_b["empty_end"] = "12:41:00", "12:42:00"
        cfg_b["person_start"], cfg_b["person_end"] = "12:44:00", "12:47:00"
        exec_b = PipelineBExecutor(
            run_id="gt-test-b",
            file_paths=[meas_csv],
            config=cfg_b,
            output_dir=tmp_path / "out_b",
            ground_truth_path=gt_path,
        )
        res_b = exec_b.execute()
        gt_df_loaded = exec_b.cache.get("truth")
        assert gt_df_loaded is not None and len(gt_df_loaded) > 0
        orig_metrics = res_b["execution"]
        assert any(r["Stage"] == "original_localization" and r["Status"] == "Completed" for r in orig_metrics)


def test_ground_truth_phase_alignment_matches_non_zero_person_start(tmp_path: Path):
    from app.services.ground_truth_service import build_ground_truth_csv

    settings = _make_settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        headers = _auth_headers(client)
        client.post("/api/devices/provision", json={"device_id": "rx-gt3"}, headers=headers).raise_for_status()
        sess = client.post(
            "/api/sessions",
            json={
                "name": "Phase Alignment GT Session",
                "selected_receivers": ["rx-gt3"],
                "schema_id": "vtw-default-rssi-v1",
                "output_formats": ["CSV"],
            },
            headers=headers,
        ).json()
        sid = sess["session_id"]

        # Conflict between align_offset_seconds and align_reference_utc rejected with 400
        r_conflict = client.post(
            f"/api/sessions/{sid}/ground-truth",
            json={
                "markers": [{"timestamp_utc": "2026-12-23T09:44:02.4Z", "person": "1", "x": 2.5, "y": 4.0}],
                "room_length": 5.0,
                "room_width": 8.0,
                "format": "both",
                "align_step_seconds": 5,
                "align_offset_seconds": 2,
                "align_reference_utc": "2026-12-23T09:44:02Z",
            },
            headers=headers,
        )
        assert r_conflict.status_code == 400

        # Clicks around :02, :07, :12 ... (with person_start=12:44:02+03:00 == 09:44:02Z)
        markers = []
        for sec in range(2, 182, 5):
            ts = (pd.Timestamp("2026-12-23T09:44:00Z") + pd.Timedelta(seconds=sec, milliseconds=400)).isoformat()
            markers.append({"timestamp_utc": ts, "person": "1", "x": 2.5, "y": 4.0})

        resp = client.post(
            f"/api/sessions/{sid}/ground-truth",
            json={
                "markers": markers,
                "room_length": 5.0,
                "room_width": 8.0,
                "format": "both",
                "align_step_seconds": 5,
                "align_offset_seconds": 2,
                "filename": "phase_gt.csv",
                "save_to_server": True,
            },
            headers=headers,
        )
        assert resp.status_code == 200, resp.text
        gt_path = Path(resp.json()["ground_truth_path"])
        gt_df = pd.read_csv(gt_path)
        assert gt_df["Start"].iloc[0] == "2026-12-23T09:44:02+00:00"
        assert gt_df["Start"].iloc[1] == "2026-12-23T09:44:07+00:00"

        # Confirm align_reference_utc produces identical bytes
        ref_bytes, _ = build_ground_truth_csv(
            markers,
            room_length=5.0,
            room_width=8.0,
            export_format="both",
            align_step_seconds=5,
            align_reference_utc="2026-12-23T09:44:02Z",
        )
        assert ref_bytes == gt_path.read_bytes()

        # Verify PipelineBExecutor with person_start="12:44:02" retains all aligned GT rows!
        meas_csv = tmp_path / "meas_phase.csv"
        _create_measurement_csv_for_session(meas_csv, sid)
        cfg_b = get_pipeline_defaults(PIPELINE_B_ID)
        cfg_b["mode"] = "original"
        cfg_b["day"] = "2026-12-23"
        cfg_b["ref_start"], cfg_b["ref_end"] = "12:34:00", "12:41:00"
        cfg_b["empty_start"], cfg_b["empty_end"] = "12:41:00", "12:42:00"
        cfg_b["person_start"], cfg_b["person_end"] = "12:44:02", "12:47:02"
        exec_b = PipelineBExecutor(
            run_id="gt-phase-b",
            file_paths=[meas_csv],
            config=cfg_b,
            output_dir=tmp_path / "out_phase_b",
            ground_truth_path=gt_path,
        )
        exec_b.execute()
        assert exec_b.cache.get("truth") is not None
        assert len(exec_b.cache["truth"]) > 10
