"""P1-1 regression tests: failed uploads persist Failed status, clean mismatched parts, and recover on retry."""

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


def _setup_session_and_recording(client: TestClient, app, device_id: str, recording_id: str):
    login = client.post("/api/auth/login", json={"username": "admin", "password": "AdminPassword123!"})
    login.raise_for_status()
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    prov = client.post("/api/devices/provision", headers=headers, json={"device_id": device_id})
    prov.raise_for_status()
    device_token = prov.json()["device_token"]

    sess = client.post(
        "/api/sessions",
        headers=headers,
        json={
            "name": "Upload Recovery Test",
            "selected_receivers": [device_id],
            "network_selections": {device_id: [{"bssid": "11:22:33:44:55:66", "ssid": "AP"}]},
            "schema_id": "vtw-default-rssi-v1",
            "output_formats": ["CSV"],
        },
    )
    sess.raise_for_status()
    session_id = sess.json()["session_id"]

    with app.state.container.db_manager.session() as db:
        db.add(
            RecordingORM(
                recording_id=recording_id,
                session_id=session_id,
                device_id=device_id,
                status="Stopped",
                schema_version=1,
            )
        )
        db.flush()

    return headers, {"X-Device-ID": device_id, "X-Device-Token": device_token}, session_id


def test_p1_1_corrupted_upload_commits_failed_and_recovers_on_retry(tmp_path: Path):
    app, settings = _make_app(tmp_path)
    valid_bytes = b"Timestamp,SSID,BSSID\n2026-01-01T00:00:00Z,AP,11:22:33:44:55:66\n"
    corrupt_bytes = b"Timestamp,SSID,BSSID\n2026-01-01T00:00:00Z,XX,11:22:33:44:55:66\n"
    assert len(valid_bytes) == len(corrupt_bytes)
    expected_sha = hashlib.sha256(valid_bytes).hexdigest()

    with TestClient(app) as client:
        admin_hdrs, dev_hdrs, session_id = _setup_session_and_recording(
            client, app, device_id="rx-p1-1", recording_id="rec-p1-1"
        )

        # Observe DB state at the exact moment ws_manager.broadcast("upload_updated", ...) fires
        observed_db_statuses_at_broadcast = []
        orig_broadcast = app.state.container.ws_manager.broadcast

        async def _spy_broadcast(event: str, data):
            if event == "upload_updated" and isinstance(data, dict) and data.get("status") == "Failed":
                with app.state.container.db_manager.session() as db:
                    row = app.state.container.upload_manager.repo.get(db, data["upload_id"])
                    observed_db_statuses_at_broadcast.append(row.status if row else None)
            return await orig_broadcast(event, data)

        app.state.container.ws_manager.broadcast = _spy_broadcast

        # 1. Agent initializes upload with the TRUE file checksum and size
        init1 = client.post(
            "/api/uploads/init",
            headers=dev_hdrs,
            json={
                "recording_id": "rec-p1-1",
                "session_id": session_id,
                "filename": "RSSI.csv",
                "format": "CSV",
                "expected_checksum": expected_sha,
                "total_bytes": len(valid_bytes),
            },
        )
        init1.raise_for_status()
        upload_id = init1.json()["upload_id"]
        assert init1.json()["uploaded_bytes"] == 0

        # 2. Send corrupted bytes for the chunk, then complete
        client.put(
            f"/api/uploads/{upload_id}/chunk",
            params={"offset": 0},
            headers={**dev_hdrs, "Content-Type": "application/octet-stream"},
            content=corrupt_bytes,
        ).raise_for_status()

        comp1 = client.post(f"/api/uploads/{upload_id}/complete", headers=dev_hdrs)
        assert comp1.status_code == 422

        # DB must show Failed (not rolled back to Uploading) and broadcast must have happened after commit
        assert observed_db_statuses_at_broadcast == ["Failed"]
        uploads_resp = client.get("/api/uploads", headers=admin_hdrs, params={"session_id": session_id})
        uploads_resp.raise_for_status()
        rows = uploads_resp.json()
        assert len(rows) == 1
        assert rows[0]["upload_id"] == upload_id
        assert rows[0]["status"] == "Failed"
        assert rows[0]["actual_checksum"] == hashlib.sha256(corrupt_bytes).hexdigest()
        assert not (settings.upload_staging_dir / f"{upload_id}.part").exists()

        # 3. Next agent retry attempt: init MUST return offset 0 and allow full re-upload to succeed
        init2 = client.post(
            "/api/uploads/init",
            headers=dev_hdrs,
            json={
                "recording_id": "rec-p1-1",
                "session_id": session_id,
                "filename": "RSSI.csv",
                "format": "CSV",
                "expected_checksum": expected_sha,
                "total_bytes": len(valid_bytes),
            },
        )
        init2.raise_for_status()
        init2_data = init2.json()
        assert init2_data["already_completed"] is False
        assert init2_data["uploaded_bytes"] == 0

        client.put(
            f"/api/uploads/{init2_data['upload_id']}/chunk",
            params={"offset": 0},
            headers={**dev_hdrs, "Content-Type": "application/octet-stream"},
            content=valid_bytes,
        ).raise_for_status()

        comp2 = client.post(f"/api/uploads/{init2_data['upload_id']}/complete", headers=dev_hdrs)
        comp2.raise_for_status()
        assert comp2.json()["status"] == "Completed"
        dest_path = Path(comp2.json()["destination_path"])
        assert dest_path.exists()
        assert dest_path.read_bytes() == valid_bytes


def test_p1_1_missing_staging_file_commits_failed_and_stale_failed_part_resets(tmp_path: Path):
    app, settings = _make_app(tmp_path)
    valid_bytes = b"Timestamp,SSID,BSSID\n2026-01-01T00:00:00Z,AP,11:22:33:44:55:66\n"
    expected_sha = hashlib.sha256(valid_bytes).hexdigest()

    with TestClient(app) as client:
        admin_hdrs, dev_hdrs, session_id = _setup_session_and_recording(
            client, app, device_id="rx-p1-1b", recording_id="rec-p1-1b"
        )

        init1 = client.post(
            "/api/uploads/init",
            headers=dev_hdrs,
            json={
                "recording_id": "rec-p1-1b",
                "session_id": session_id,
                "filename": "RSSI.csv",
                "format": "CSV",
                "expected_checksum": expected_sha,
                "total_bytes": len(valid_bytes),
            },
        )
        init1.raise_for_status()
        upload_id = init1.json()["upload_id"]

        # Complete without uploading any chunks -> staging file missing -> 422 and DB shows Failed
        comp1 = client.post(f"/api/uploads/{upload_id}/complete", headers=dev_hdrs)
        assert comp1.status_code == 422

        rows = client.get("/api/uploads", headers=admin_hdrs, params={"session_id": session_id}).json()
        assert rows[0]["status"] == "Failed"
        assert rows[0]["error_message"] == "Staging file missing"

        # Even if a stale .part file somehow exists for a Failed upload, init_upload must reset offset to 0
        part_file = settings.upload_staging_dir / f"{upload_id}.part"
        part_file.write_bytes(b"stale")
        init2 = client.post(
            "/api/uploads/init",
            headers=dev_hdrs,
            json={
                "recording_id": "rec-p1-1b",
                "session_id": session_id,
                "filename": "RSSI.csv",
                "format": "CSV",
                "expected_checksum": expected_sha,
                "total_bytes": len(valid_bytes),
            },
        )
        init2.raise_for_status()
        assert init2.json()["uploaded_bytes"] == 0
        assert not part_file.exists()
