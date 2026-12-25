"""Stage 4A tests: Reusable Room Profiles CRUD, geometry validation, presets, and legacy DB compatibility."""

from __future__ import annotations

import json
import shutil
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


def _make_settings(tmp_path: Path, db_path: Path | None = None) -> Settings:
    data_dir = tmp_path / "data"
    storage_root = tmp_path / "recordings"
    target_db = db_path or (data_dir / "controller.db")
    return Settings(
        host="127.0.0.1",
        port=0,
        data_dir=data_dir,
        database_url=f"sqlite:///{target_db.as_posix()}",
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


def test_room_profiles_crud_duplicate_and_audit(tmp_path: Path):
    app = create_app(_make_settings(tmp_path))
    with TestClient(app) as client:
        assert client.get("/api/room-profiles").status_code == 401
        headers = _auth_headers(client)

        assert client.get("/api/room-profiles", headers=headers).json() == []

        # Create profile including wall-boundary coordinates [0, 0] and [5, 8]
        create_payload = {
            "name": "مختبر 5×8 الرئيسي",
            "description": "غرفة الاختبار القياسية",
            "room_length": 5.0,
            "room_width": 8.0,
            "cell_size": 1.0,
            "devices": {
                "TX1": [0.0, 4.0],
                "TX2": [5.0, 8.0],
                "RX1": [0.0, 0.0],
                "RX2": [5.0, 0.0],
            },
            "presets": {
                "pixel": 0.05,
                "spatial_sigma": 0.35,
                "min_valid_links": 18,
                "sonar_origin": [2.5, 4.0],
                "frequency_ghz": 2.4,
            },
        }
        r_create = client.post("/api/room-profiles", json=create_payload, headers=headers)
        assert r_create.status_code == 201, r_create.text
        created = r_create.json()
        pid = created["profile_id"]
        assert pid.startswith("room-")
        assert created["name"] == "مختبر 5×8 الرئيسي"
        assert created["devices"]["RX1"] == [0.0, 0.0]
        assert created["devices"]["TX2"] == [5.0, 8.0]
        assert created["presets"]["min_valid_links"] == 18
        for ts_key in ("created_at", "updated_at"):
            parsed = datetime.fromisoformat(created[ts_key])
            assert parsed.tzinfo is not None and parsed.utcoffset() == timedelta(0)

        # List and Get
        listed = client.get("/api/room-profiles", headers=headers).json()
        assert len(listed) == 1 and listed[0]["profile_id"] == pid
        fetched = client.get(f"/api/room-profiles/{pid}", headers=headers)
        assert fetched.status_code == 200
        assert fetched.json()["name"] == "مختبر 5×8 الرئيسي"

        # Duplicate name rejected with 409
        r_dup_name = client.post("/api/room-profiles", json=create_payload, headers=headers)
        assert r_dup_name.status_code == 409

        # Update dimensions & devices
        r_upd = client.put(
            f"/api/room-profiles/{pid}",
            json={
                "name": "مختبر 6×9 المحدّث",
                "room_length": 6.0,
                "room_width": 9.0,
                "devices": {"TX1": [6.0, 4.5], "RX1": [0.0, 9.0]},
            },
            headers=headers,
        )
        assert r_upd.status_code == 200, r_upd.text
        assert r_upd.json()["room_length"] == 6.0
        assert r_upd.json()["devices"]["TX1"] == [6.0, 4.5]

        # Duplicate without custom name -> auto suffixes
        d1 = client.post(f"/api/room-profiles/{pid}/duplicate", json={}, headers=headers)
        assert d1.status_code == 201, d1.text
        assert d1.json()["name"] == "مختبر 6×9 المحدّث (نسخة)"
        d2 = client.post(f"/api/room-profiles/{pid}/duplicate", json={}, headers=headers)
        assert d2.status_code == 201, d2.text
        assert d2.json()["name"] == "مختبر 6×9 المحدّث (نسخة 2)"

        # Delete
        assert client.delete(f"/api/room-profiles/{d1.json()['profile_id']}", headers=headers).status_code == 204
        assert client.get(f"/api/room-profiles/{d1.json()['profile_id']}", headers=headers).status_code == 404
        assert client.delete("/api/room-profiles/room-missing", headers=headers).status_code == 404

        # Audit entries recorded
        audit_actions = {row["action"] for row in client.get("/api/audit", headers=headers).json()}
        assert {
            "room_profile_created",
            "room_profile_updated",
            "room_profile_duplicated",
            "room_profile_deleted",
        }.issubset(audit_actions)


def test_room_profiles_bounds_and_finite_validation(tmp_path: Path):
    app = create_app(_make_settings(tmp_path))
    with TestClient(app) as client:
        headers = _auth_headers(client)

        # Out-of-bounds device coordinates rejected
        bad_cases = [
            {"name": "BadNegX", "room_length": 5.0, "room_width": 8.0, "devices": {"TX1": [-0.1, 4.0]}},
            {"name": "BadOverX", "room_length": 5.0, "room_width": 8.0, "devices": {"TX1": [5.1, 4.0]}},
            {"name": "BadNegY", "room_length": 5.0, "room_width": 8.0, "devices": {"RX1": [2.0, -0.01]}},
            {"name": "BadOverY", "room_length": 5.0, "room_width": 8.0, "devices": {"RX1": [2.0, 8.05]}},
            {"name": "BadDim", "room_length": 0.0, "room_width": 8.0, "devices": {}},
            {"name": "BadSonar", "room_length": 5.0, "room_width": 8.0, "devices": {}, "presets": {"sonar_origin": [6.0, 4.0]}},
        ]
        for payload in bad_cases:
            resp = client.post("/api/room-profiles", json=payload, headers=headers)
            assert resp.status_code in (400, 422), f"Expected rejection for {payload}: {resp.status_code} {resp.text}"

        # Non-finite JSON (NaN / Inf) sent raw
        raw_nan = json.dumps({"name": "NaNRoom", "room_length": 5.0, "room_width": 8.0, "devices": {"TX1": [1.0, 2.0]}}).replace(
            "1.0", "NaN"
        )
        r_nan = client.post(
            "/api/room-profiles",
            content=raw_nan,
            headers={**headers, "Content-Type": "application/json"},
        )
        assert r_nan.status_code in (400, 422)

        # Partial update shrinking room below existing device coordinates must fail and preserve original
        ok = client.post(
            "/api/room-profiles",
            json={"name": "ShrinkCheck", "room_length": 5.0, "room_width": 8.0, "devices": {"TX1": [4.5, 7.5]}},
            headers=headers,
        ).json()
        r_shrink = client.put(
            f"/api/room-profiles/{ok['profile_id']}",
            json={"room_length": 4.0},
            headers=headers,
        )
        assert r_shrink.status_code == 400
        still = client.get(f"/api/room-profiles/{ok['profile_id']}", headers=headers).json()
        assert still["room_length"] == 5.0


def test_room_profiles_table_added_safely_to_existing_db_copy(tmp_path: Path):
    backup_src = BACKEND_DIR.parents[0] / "data" / "controller.db.bak-stage4a"
    if not backup_src.is_file():
        return
    copied_db = tmp_path / "copied_controller.db"
    shutil.copy2(backup_src, copied_db)

    conn = sqlite3.connect(copied_db)
    before_tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    before_users = conn.execute("SELECT count(*) FROM users").fetchone()[0]
    conn.close()

    app = create_app(_make_settings(tmp_path, db_path=copied_db))
    with TestClient(app):
        pass

    conn2 = sqlite3.connect(copied_db)
    after_tables = {r[0] for r in conn2.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    after_users = conn2.execute("SELECT count(*) FROM users").fetchone()[0]
    conn2.close()

    assert "room_profiles" in after_tables
    assert before_tables.issubset(after_tables)
    assert after_users == before_users
