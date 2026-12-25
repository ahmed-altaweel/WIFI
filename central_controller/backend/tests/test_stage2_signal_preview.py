"""Targeted tests for Stage 2 read-only downsampled RSSI signal preview endpoint."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


def _make_app(tmp_path: Path):
    data_dir = tmp_path / "data"
    storage_root = tmp_path / "recordings"
    staging_dir = tmp_path / "staging"
    settings = Settings(
        host="127.0.0.1",
        port=0,
        data_dir=data_dir,
        database_url=f"sqlite:///{(data_dir / 'test.db').as_posix()}",
        storage_root=storage_root,
        allowed_storage_roots=[storage_root],
        upload_staging_dir=staging_dir,
        processing_runs_dir=data_dir / "runs",
        initial_admin_username="admin",
        initial_admin_password="AdminPassword123!",
        mqtt_enabled=False,
        mqtt_credentials_file=data_dir / "mqtt_creds.json",
    )
    return create_app(settings), settings


def _auth_headers(client: TestClient) -> dict[str, str]:
    res = client.post("/api/auth/login", json={"username": "admin", "password": "AdminPassword123!"})
    res.raise_for_status()
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_signal_preview_downsamples_and_preserves_csv_bytes(tmp_path: Path):
    app, settings = _make_app(tmp_path)
    ds_dir = settings.data_dir / "datasets" / "uploaded-test01"
    ds_dir.mkdir(parents=True, exist_ok=True)

    rows_rx1 = ["Timestamp,Receiver_ID,Transmitter_ID,RSSI_dBm,Status,ExtraCol"]
    rows_rx2 = ["Timestamp,Receiver_ID,Transmitter_ID,RSSI_dBm,Status,ExtraCol"]
    for sec in range(120):
        mm = sec // 60
        ss = sec % 60
        ts = f"2026-12-23T09:{34 + mm:02d}:{ss:02d}+00:00"
        rssi1 = "" if sec % 15 == 0 else str(-50.0 - (sec % 10))
        rssi2 = str(-62.0 - (sec % 5))
        rows_rx1.append(f"{ts},rx-1,tx1,{rssi1},OK,unused")
        rows_rx2.append(f"{ts},rx-2,tx1,{rssi2},OK,unused")

    p1 = ds_dir / "rx1.csv"
    p2 = ds_dir / "rx2.csv"
    p1.write_text("\n".join(rows_rx1) + "\n", encoding="utf-8")
    p2.write_text("\n".join(rows_rx2) + "\n", encoding="utf-8")
    (ds_dir / "dataset_manifest.json").write_text(
        json.dumps({"experiment_id": "uploaded-test01", "name": "Test DS", "source_type": "uploaded"}),
        encoding="utf-8",
    )

    sha1_before = hashlib.sha256(p1.read_bytes()).hexdigest()
    sha2_before = hashlib.sha256(p2.read_bytes()).hexdigest()

    with TestClient(app) as client:
        headers = _auth_headers(client)
        resp = client.get(
            "/api/processing/experiments/uploaded-test01/signal-preview",
            params={"tz": "Etc/GMT-3", "max_points": 30},
            headers=headers,
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["experiment_id"] == "uploaded-test01"
        assert body["total_rows"] == 240
        assert body["valid_rssi_rows"] == 232
        assert body["bucket_seconds"] >= 4
        assert 1 <= len(body["points"]) <= 31
        assert body["time_min_local"] == "2026-12-23 12:34:00"
        assert body["time_max_local"] == "2026-12-23 12:35:59"
        for pt in body["points"]:
            assert pt["count"] > 0
            assert pt["mean_rssi"] is None or (-100 <= pt["mean_rssi"] <= 0)

        # File-scoped preview restricts rows cleanly to selected file
        resp_one = client.get(
            "/api/processing/experiments/uploaded-test01/signal-preview",
            params=[("tz", "Etc/GMT-3"), ("max_points", "30"), ("file_path", str(p2))],
            headers=headers,
        )
        assert resp_one.status_code == 200, resp_one.text
        body_one = resp_one.json()
        assert body_one["total_rows"] == 120
        assert body_one["valid_rssi_rows"] == 120

    assert hashlib.sha256(p1.read_bytes()).hexdigest() == sha1_before
    assert hashlib.sha256(p2.read_bytes()).hexdigest() == sha2_before


def test_signal_preview_validates_paths_ids_and_missing_experiments(tmp_path: Path):
    app, settings = _make_app(tmp_path)
    ds_dir = settings.data_dir / "datasets" / "uploaded-safe01"
    ds_dir.mkdir(parents=True, exist_ok=True)
    p1 = ds_dir / "rx1.csv"
    p1.write_text("Scan_Start,Receiver,Transmitter,RSSI_dBm,Status\n2026-12-23 12:34:00,RX1,TX1,-52.0,detected\n", encoding="utf-8")
    (ds_dir / "dataset_manifest.json").write_text(
        json.dumps({"experiment_id": "uploaded-safe01", "name": "Safe DS", "source_type": "uploaded"}),
        encoding="utf-8",
    )

    outside = tmp_path / "secret.csv"
    outside.write_text("Scan_Start,RSSI_dBm\n2026-12-23 12:34:00,-40\n", encoding="utf-8")

    with TestClient(app) as client:
        headers = _auth_headers(client)

        # Missing experiment -> 404
        r404 = client.get("/api/processing/experiments/does-not-exist/signal-preview", headers=headers)
        assert r404.status_code == 404

        # Invalid experiment_id containing '..' -> 400
        r400 = client.get("/api/processing/experiments/..secret/signal-preview", headers=headers)
        assert r400.status_code == 400

        # Invalid timezone -> 400
        r_tz = client.get(
            "/api/processing/experiments/uploaded-safe01/signal-preview",
            params={"tz": "Invalid/Zone_XYZ"},
            headers=headers,
        )
        assert r_tz.status_code == 400

        # Outside file_path injection -> 403
        r_forb = client.get(
            "/api/processing/experiments/uploaded-safe01/signal-preview",
            params={"file_path": str(outside)},
            headers=headers,
        )
        assert r_forb.status_code == 403


def test_signal_preview_uses_to_thread_and_usecols_projection(tmp_path: Path, monkeypatch):
    import app.api.processing as processing_api
    import app.services.signal_preview as sp_mod

    app, settings = _make_app(tmp_path)
    ds_dir = settings.data_dir / "datasets" / "uploaded-perf01"
    ds_dir.mkdir(parents=True, exist_ok=True)
    p1 = ds_dir / "agent.csv"
    p1.write_text(
        "Timestamp,Session_ID,Recording_ID,Receiver_ID,Transmitter_ID,SSID,BSSID,RSSI_dBm,Frequency_MHz,Channel,Scan_ID,Sequence_Number,Adapter_ID,Status\n"
        "2026-12-23T09:34:00+00:00,s1,r1,rx-1,tx1,Net,aa:bb:cc:dd:ee:01,-51.5,2437,6,sc1,1,wlan0,OK\n"
        "2026-12-23T09:34:10+00:00,s1,r1,rx-1,tx1,Net,aa:bb:cc:dd:ee:01,-55.5,2437,6,sc2,2,wlan0,OK\n",
        encoding="utf-8",
    )
    (ds_dir / "dataset_manifest.json").write_text(
        json.dumps({"experiment_id": "uploaded-perf01", "name": "Perf DS", "source_type": "uploaded"}),
        encoding="utf-8",
    )

    to_thread_calls = []
    orig_to_thread = processing_api.asyncio.to_thread

    async def spy_to_thread(fn, *args, **kwargs):
        to_thread_calls.append(getattr(fn, "__name__", str(fn)))
        return await orig_to_thread(fn, *args, **kwargs)

    monkeypatch.setattr(processing_api.asyncio, "to_thread", spy_to_thread)

    usecols_seen = []
    orig_read_csv = sp_mod.pd.read_csv

    def spy_read_csv(path, *args, **kwargs):
        if "usecols" in kwargs and kwargs["usecols"] is not None:
            usecols_seen.append(list(kwargs["usecols"]))
        return orig_read_csv(path, *args, **kwargs)

    monkeypatch.setattr(sp_mod.pd, "read_csv", spy_read_csv)

    with TestClient(app) as client:
        headers = _auth_headers(client)
        resp = client.get(
            "/api/processing/experiments/uploaded-perf01/signal-preview",
            headers=headers,
        )
        assert resp.status_code == 200, resp.text

    assert "get_experiment_signal_preview" in to_thread_calls
    assert usecols_seen == [["Timestamp", "RSSI_dBm"]]

