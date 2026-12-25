"""Stage 4A tests: Read-only Post-Recording Quality Checker (good vs degraded vs insufficient-links datasets)."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings  # noqa: E402
from app.database.models_orm import RecordingORM, UploadORM  # noqa: E402
from app.main import create_app  # noqa: E402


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


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_synthetic_dataset(
    csv_path: Path,
    *,
    n_rx: int,
    n_tx: int,
    n_steps: int = 30,
    cadence_s: int = 2,
    missing_prob: float = 0.0,
    stuck_links: int = 0,
    weak_links: int = 0,
    seed: int = 42,
) -> None:
    rng = np.random.default_rng(seed)
    start = pd.Timestamp("2026-12-25T10:00:00Z")
    links = [(f"RX{r}", f"TX{t}") for r in range(1, n_rx + 1) for t in range(1, n_tx + 1)]
    rows = []
    for k in range(n_steps):
        ts = (start + pd.Timedelta(seconds=k * cadence_s)).isoformat()
        for idx_l, (rx, tx) in enumerate(links):
            if idx_l < stuck_links:
                rssi = -55.0
                status = "OK"
            elif rng.random() < missing_prob:
                rssi = np.nan
                status = "MISSING"
            elif idx_l < stuck_links + weak_links:
                rssi = round(float(-89.0 + rng.normal(0.0, 1.0)), 2)
                status = "OK"
            else:
                rssi = round(float(-52.0 - 0.5 * idx_l + rng.normal(0.0, 1.2)), 2)
                status = "OK"
            rows.append(
                {
                    "Timestamp": ts,
                    "Receiver_ID": rx,
                    "Transmitter_ID": tx,
                    "RSSI_dBm": rssi,
                    "Status": status,
                }
            )
    pd.DataFrame(rows).to_csv(csv_path, index=False)


def test_quality_checker_good_degraded_and_insufficient_links(tmp_path: Path):
    settings = _make_settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        checker = app.state.container.quality_checker

        # 1. Good dataset: 3 RX x 7 TX = 21 links (>= 18), 60s duration, low missing & repeat
        good_csv = tmp_path / "good.csv"
        _write_synthetic_dataset(good_csv, n_rx=3, n_tx=7, n_steps=30, cadence_s=2, missing_prob=0.02)
        sha_before = _sha256(good_csv)
        res_good = checker.analyze_csv_files([good_csv])
        assert _sha256(good_csv) == sha_before, "QualityChecker must never modify CSV files"
        assert res_good["recommendation_code"] == "proceed"
        assert res_good["recommendation_label"] == "تابع للمعالجة"
        assert res_good["metrics"]["valid_links_count"] == 21
        assert res_good["metrics"]["min_valid_links_threshold"] == 18
        assert res_good["metrics"]["pipeline_a_ready"] is True
        assert res_good["metrics"]["pipeline_b_ready"] is True

        # 2. Degraded dataset: high missing rate (45%) + stuck links -> "أعد التسجيل"
        bad_csv = tmp_path / "degraded.csv"
        _write_synthetic_dataset(
            bad_csv, n_rx=3, n_tx=7, n_steps=30, cadence_s=2, missing_prob=0.45, stuck_links=12
        )
        res_bad = checker.analyze_csv_files([bad_csv])
        assert res_bad["recommendation_code"] == "re_record"
        assert res_bad["recommendation_label"] == "أعد التسجيل"
        assert res_bad["badge_variant"] == "danger"
        assert any("المفقودة" in c for c in res_bad["causes"])
        assert any("المتكررة" in c or "عالقة" in c for c in res_bad["causes"])

        # 3. Borderline dataset: moderate missing rate (16%) with >= 22 valid links -> "تابع بحذر"
        caution_csv = tmp_path / "caution.csv"
        _write_synthetic_dataset(
            caution_csv, n_rx=4, n_tx=6, n_steps=30, cadence_s=2, missing_prob=0.16
        )
        res_caution = checker.analyze_csv_files([caution_csv])
        assert res_caution["recommendation_code"] == "proceed_with_caution"
        assert res_caution["recommendation_label"] == "تابع بحذر"
        assert res_caution["badge_variant"] == "warning"

        # 4. Insufficient links for Pipeline B (2 RX x 6 TX = 12 healthy links < 18)
        low_links_csv = tmp_path / "low_links.csv"
        _write_synthetic_dataset(low_links_csv, n_rx=2, n_tx=6, n_steps=30, cadence_s=2, missing_prob=0.0)
        res_auto = checker.analyze_csv_files([low_links_csv])
        assert res_auto["metrics"]["valid_links_count"] == 12
        assert res_auto["metrics"]["pipeline_a_ready"] is True
        assert res_auto["metrics"]["pipeline_b_ready"] is False
        assert res_auto["recommendation_code"] == "proceed_with_caution"
        assert res_auto["recommendation_label"] == "تابع بحذر"
        assert any("18" in c for c in res_auto["causes"])

        # Explicit Pipeline B check on 12 links -> "أعد التسجيل"
        res_pipe_b = checker.analyze_csv_files([low_links_csv], target_pipeline="pipeline_b_comprehensive")
        assert res_pipe_b["recommendation_code"] == "re_record"
        assert res_pipe_b["recommendation_label"] == "أعد التسجيل"
        assert any("min_valid_links = 18" in c for c in res_pipe_b["causes"])


def test_quality_checker_session_and_experiment_endpoints_readonly(tmp_path: Path):
    settings = _make_settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        headers = _auth_headers(client)

        # Provision 3 receivers and create a session with BSSID->TX mapping
        for rx_id in ("rx-1", "rx-2", "rx-3"):
            client.post("/api/devices/provision", json={"device_id": rx_id}, headers=headers).raise_for_status()

        bssids = [
            {"bssid": f"aa:bb:cc:dd:ee:0{i}", "ssid": f"AP{i}", "transmitter_id": f"TX{i}"}
            for i in range(1, 7)
        ]
        sess = client.post(
            "/api/sessions",
            json={
                "name": "Quality Session",
                "selected_receivers": ["rx-1", "rx-2", "rx-3"],
                "network_selections": {"rx-1": bssids, "rx-2": bssids, "rx-3": bssids},
                "schema_id": "vtw-default-rssi-v1",
                "output_formats": ["CSV"],
            },
            headers=headers,
        ).json()
        sid = sess["session_id"]

        # Write 3 Receiver Agent CSV files (empty Transmitter_ID, resolved via session BSSID mapping) -> 18 links
        rng = np.random.default_rng(7)
        start = pd.Timestamp("2026-12-25T11:00:00Z")
        saved_paths: list[Path] = []
        with app.state.container.db_manager.session() as db:
            for rx_id in ("rx-1", "rx-2", "rx-3"):
                rec_id = f"rec-{rx_id}"
                db.add(RecordingORM(recording_id=rec_id, session_id=sid, device_id=rx_id, status="Stopped", schema_version=1))
                dest_dir = settings.storage_root / sid / rx_id / rec_id
                dest_dir.mkdir(parents=True, exist_ok=True)
                csv_file = dest_dir / f"RSSI_{rx_id}.csv"
                rows = []
                for step_i in range(25):
                    ts = (start + pd.Timedelta(seconds=step_i * 2)).isoformat()
                    for b_item in bssids:
                        rows.append(
                            {
                                "Timestamp": ts,
                                "Session_ID": sid,
                                "Recording_ID": rec_id,
                                "Receiver_ID": rx_id,
                                "Transmitter_ID": "",
                                "BSSID": b_item["bssid"],
                                "RSSI_dBm": round(float(-55.0 + rng.normal(0.0, 1.0)), 2),
                                "Status": "OK",
                            }
                        )
                pd.DataFrame(rows).to_csv(csv_file, index=False)
                saved_paths.append(csv_file)
                sha = _sha256(csv_file)
                db.add(
                    UploadORM(
                        upload_id=f"upl-{rx_id}",
                        recording_id=rec_id,
                        session_id=sid,
                        device_id=rx_id,
                        filename=csv_file.name,
                        format="CSV",
                        expected_checksum=sha,
                        actual_checksum=sha,
                        total_bytes=csv_file.stat().st_size,
                        uploaded_bytes=csv_file.stat().st_size,
                        status="Completed",
                        destination_path=str(csv_file),
                    )
                )

        before_shas = {str(p): _sha256(p) for p in saved_paths}

        r_sess = client.get(f"/api/sessions/{sid}/quality-check", headers=headers)
        assert r_sess.status_code == 200, r_sess.text
        q_sess = r_sess.json()
        assert q_sess["metrics"]["valid_links_count"] == 18
        assert q_sess["metrics"]["pipeline_b_ready"] is True
        assert len(q_sess["links"]) == 18

        r_exp = client.get(f"/api/processing/experiments/{sid}/quality-check", headers=headers)
        assert r_exp.status_code == 200
        assert r_exp.json()["metrics"]["valid_links_count"] == 18

        assert client.get("/api/sessions/sess-nonexistent/quality-check", headers=headers).status_code == 404
        assert client.get("/api/processing/experiments/exp-nonexistent/quality-check", headers=headers).status_code == 404

        for p in saved_paths:
            assert _sha256(p) == before_shas[str(p)], "Quality endpoints must leave measurement CSVs untouched"
