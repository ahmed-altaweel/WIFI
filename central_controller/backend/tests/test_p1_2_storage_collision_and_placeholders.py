"""P1-2 regression tests: prevent silent storage overwrites and validate filename_pattern placeholders."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings  # noqa: E402
from app.database.models_orm import RecordingORM  # noqa: E402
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


def _login_and_provision(client: TestClient, device_id: str):
    login = client.post("/api/auth/login", json={"username": "admin", "password": "AdminPassword123!"})
    login.raise_for_status()
    admin_hdrs = {"Authorization": f"Bearer {login.json()['access_token']}"}

    prov = client.post("/api/devices/provision", headers=admin_hdrs, json={"device_id": device_id})
    prov.raise_for_status()
    dev_hdrs = {"X-Device-ID": device_id, "X-Device-Token": prov.json()["device_token"]}
    return admin_hdrs, dev_hdrs


def _upload_file(client: TestClient, dev_hdrs: dict, session_id: str, recording_id: str, payload: bytes) -> dict:
    sha = hashlib.sha256(payload).hexdigest()
    init = client.post(
        "/api/uploads/init",
        headers=dev_hdrs,
        json={
            "recording_id": recording_id,
            "session_id": session_id,
            "filename": "RSSI.csv",
            "format": "CSV",
            "expected_checksum": sha,
            "total_bytes": len(payload),
        },
    )
    init.raise_for_status()
    uid = init.json()["upload_id"]
    client.put(
        f"/api/uploads/{uid}/chunk",
        params={"offset": 0},
        headers={**dev_hdrs, "Content-Type": "application/octet-stream"},
        content=payload,
    ).raise_for_status()
    comp = client.post(f"/api/uploads/{uid}/complete", headers=dev_hdrs)
    comp.raise_for_status()
    return comp.json()


def test_p1_2_unknown_filename_pattern_placeholder_rejected_on_save(tmp_path: Path):
    app, _ = _make_app(tmp_path)
    with TestClient(app) as client:
        admin_hdrs, _ = _login_and_provision(client, "rx-p1-2-val")

        for bad_pattern in ("RSSI_{bad}", "RSSI_{unclosed", "RSSI_{0}", "RSSI_{}", "RSSI_{session_id.upper}"):
            resp = client.post(
                "/api/sessions",
                headers=admin_hdrs,
                json={
                    "name": "Bad Pattern Session",
                    "selected_receivers": ["rx-p1-2-val"],
                    "schema_id": "vtw-default-rssi-v1",
                    "output_formats": ["CSV"],
                    "storage_config": {
                        "directory_template": "template_c",
                        "filename_pattern": bad_pattern,
                    },
                },
            )
            assert resp.status_code == 400, f"Expected 400 for pattern {bad_pattern!r}, got {resp.status_code}"

        # Valid session created with supported placeholders
        good = client.post(
            "/api/sessions",
            headers=admin_hdrs,
            json={
                "name": "Good Pattern Session",
                "selected_receivers": ["rx-p1-2-val"],
                "schema_id": "vtw-default-rssi-v1",
                "output_formats": ["CSV"],
                "storage_config": {
                    "directory_template": "template_c",
                    "filename_pattern": "RSSI_{session_id}_{receiver_id}_{date}_{format}",
                },
            },
        )
        assert good.status_code == 201
        sid = good.json()["session_id"]

        # Updating with {bad} is also rejected with 400
        upd = client.put(
            f"/api/sessions/{sid}",
            headers=admin_hdrs,
            json={
                "storage_config": {
                    "directory_template": "template_c",
                    "filename_pattern": "RSSI_{bad}",
                }
            },
        )
        assert upd.status_code == 400


def test_p1_2_template_c_same_day_without_recording_id_never_overwrites(tmp_path: Path):
    app, _ = _make_app(tmp_path)
    payload_1 = b"Timestamp,SSID,BSSID\n2026-01-01T00:00:00Z,AP1,11:22:33:44:55:66\n"
    payload_2 = b"Timestamp,SSID,BSSID\n2026-01-01T00:01:00Z,AP2,11:22:33:44:55:66\n"

    with TestClient(app) as client:
        admin_hdrs, dev_hdrs = _login_and_provision(client, "rx-p1-2")

        sess = client.post(
            "/api/sessions",
            headers=admin_hdrs,
            json={
                "name": "Template C Collision Test",
                "selected_receivers": ["rx-p1-2"],
                "network_selections": {"rx-p1-2": [{"bssid": "11:22:33:44:55:66", "ssid": "AP"}]},
                "schema_id": "vtw-default-rssi-v1",
                "output_formats": ["CSV"],
                "storage_config": {
                    "directory_template": "template_c",
                    "filename_pattern": "RSSI_{receiver_id}",
                },
            },
        )
        sess.raise_for_status()
        session_id = sess.json()["session_id"]

        with app.state.container.db_manager.session() as db:
            db.add(
                RecordingORM(
                    recording_id="rec-c-1",
                    session_id=session_id,
                    device_id="rx-p1-2",
                    status="Stopped",
                    schema_version=1,
                )
            )
            db.add(
                RecordingORM(
                    recording_id="rec-c-2",
                    session_id=session_id,
                    device_id="rx-p1-2",
                    status="Stopped",
                    schema_version=1,
                )
            )
            db.flush()

        res1 = _upload_file(client, dev_hdrs, session_id, "rec-c-1", payload_1)
        res2 = _upload_file(client, dev_hdrs, session_id, "rec-c-2", payload_2)

        path1 = Path(res1["destination_path"])
        path2 = Path(res2["destination_path"])

        # Existing non-colliding path for first upload is unchanged
        assert path1.name == "RSSI_rx-p1-2.csv"
        # Second upload must not overwrite first; recording_id suffix is added
        assert path2 != path1
        assert "rec-c-2" in path2.stem
        assert path1.exists() and path2.exists()
        assert path1.read_bytes() == payload_1
        assert path2.read_bytes() == payload_2
