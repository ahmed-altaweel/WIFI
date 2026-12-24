"""P2-4 regression tests: UTCDateTime reads legacy naive SQLite timestamps as UTC and preserves offsets in API output."""

from __future__ import annotations

import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql, sqlite

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings  # noqa: E402
from app.database.models_orm import RecordingSessionORM  # noqa: E402
from app.main import create_app  # noqa: E402


def _make_settings(tmp_path: Path, db_path: Path) -> Settings:
    data_dir = tmp_path / "data"
    storage_root = tmp_path / "recordings"
    return Settings(
        host="127.0.0.1",
        port=0,
        data_dir=data_dir,
        database_url=f"sqlite:///{db_path.as_posix()}",
        storage_root=storage_root,
        allowed_storage_roots=[storage_root],
        upload_staging_dir=tmp_path / "staging",
        processing_runs_dir=data_dir / "runs",
        initial_admin_username="admin",
        initial_admin_password="AdminPassword123!",
        mqtt_enabled=False,
        mqtt_credentials_file=data_dir / "mqtt_creds.json",
    )


def _assert_utc_iso(ts_str: str) -> datetime:
    assert ts_str, "Timestamp string must not be empty"
    parsed = datetime.fromisoformat(ts_str)
    assert parsed.tzinfo is not None, f"Timestamp {ts_str!r} is missing UTC offset / Z marker"
    assert parsed.utcoffset() == timedelta(0), f"Timestamp {ts_str!r} is not UTC"
    return parsed


def test_p2_4_existing_naive_sqlite_timestamps_read_back_as_utc(tmp_path: Path):
    db_path = tmp_path / "legacy.db"
    settings = _make_settings(tmp_path, db_path)

    # Bootstrap schema then inject raw naive UTC timestamps directly via sqlite3 (simulating pre-P2-4 rows)
    app = create_app(settings)
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"username": "admin", "password": "AdminPassword123!"})
        login.raise_for_status()
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        client.post("/api/devices/provision", headers=headers, json={"device_id": "rx-utc"}).raise_for_status()
        sess = client.post(
            "/api/sessions",
            headers=headers,
            json={
                "name": "Legacy Timestamp Session",
                "selected_receivers": ["rx-utc"],
                "schema_id": "vtw-default-rssi-v1",
                "output_formats": ["CSV"],
            },
        )
        sess.raise_for_status()
        sid = sess.json()["session_id"]

    conn = sqlite3.connect(db_path)
    conn.execute(
        "UPDATE recording_sessions SET created_at = ?, started_at = ? WHERE session_id = ?",
        ("2026-12-23 21:39:36.016605", "2026-12-23 21:40:00.000000", sid),
    )
    conn.execute(
        "UPDATE devices SET last_heartbeat = ?, created_at = ? WHERE device_id = ?",
        ("2026-12-23 21:39:50.500000", "2026-12-23 21:39:00.000000", "rx-utc"),
    )
    conn.commit()
    conn.close()

    # Re-open app on the legacy naive SQLite rows
    app2 = create_app(settings)
    with TestClient(app2) as client:
        login = client.post("/api/auth/login", json={"username": "admin", "password": "AdminPassword123!"})
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        # ORM attribute itself must be UTC-aware
        with app2.state.container.db_manager.session() as db:
            orm_sess = db.get(RecordingSessionORM, sid)
            assert orm_sess is not None
            assert orm_sess.created_at.tzinfo == timezone.utc
            assert orm_sess.started_at == datetime(2026, 12, 23, 21, 40, 0, tzinfo=timezone.utc)

        # REST API JSON payloads must include UTC offset / Z marker
        s_json = client.get(f"/api/sessions/{sid}", headers=headers).json()
        assert _assert_utc_iso(s_json["created_at"]) == datetime(2026, 12, 23, 21, 39, 36, 16605, tzinfo=timezone.utc)
        assert _assert_utc_iso(s_json["started_at"]) == datetime(2026, 12, 23, 21, 40, 0, tzinfo=timezone.utc)

        d_json = client.get("/api/devices/rx-utc", headers=headers).json()
        _assert_utc_iso(d_json["created_at"])
        assert _assert_utc_iso(d_json["last_heartbeat"]) == datetime(2026, 12, 23, 21, 39, 50, 500000, tzinfo=timezone.utc)

        audit_rows = client.get("/api/audit", headers=headers).json()
        assert audit_rows
        _assert_utc_iso(audit_rows[0]["created_at"])

        schemas_rows = client.get("/api/schemas", headers=headers).json()
        assert schemas_rows
        _assert_utc_iso(schemas_rows[0]["created_at"])
        _assert_utc_iso(schemas_rows[0]["updated_at"])


def test_p2_4_non_utc_offset_roundtrip_and_dialect_binding(tmp_path: Path):
    db_path = tmp_path / "roundtrip.db"
    settings = _make_settings(tmp_path, db_path)
    app = create_app(settings)

    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"username": "admin", "password": "AdminPassword123!"})
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        client.post("/api/devices/provision", headers=headers, json={"device_id": "rx-tz"}).raise_for_status()

        # Submit scheduled_start_at in UTC+03:00 (01:00+03:00 == 22:00Z previous day)
        resp = client.post(
            "/api/sessions",
            headers=headers,
            json={
                "name": "TZ Offset Session",
                "selected_receivers": ["rx-tz"],
                "schema_id": "vtw-default-rssi-v1",
                "output_formats": ["CSV"],
                "recording_config": {"scheduled_start_at": "2026-12-25T01:00:00+03:00"},
            },
        )
        resp.raise_for_status()
        data = resp.json()
        parsed = _assert_utc_iso(data["scheduled_start_at"])
        assert parsed == datetime(2026, 12, 24, 22, 0, 0, tzinfo=timezone.utc)

    # Verify column type handles both SQLite and PostgreSQL dialects cleanly
    col_type = RecordingSessionORM.__table__.c.scheduled_start_at.type
    plus3 = datetime(2026, 12, 25, 1, 0, 0, tzinfo=timezone(timedelta(hours=3)))
    pg_bound = col_type.process_bind_param(plus3, postgresql.dialect())
    assert pg_bound is not None and pg_bound.tzinfo == timezone.utc
    assert pg_bound == datetime(2026, 12, 24, 22, 0, 0, tzinfo=timezone.utc)
    pg_read = col_type.process_result_value(pg_bound, postgresql.dialect())
    assert pg_read == datetime(2026, 12, 24, 22, 0, 0, tzinfo=timezone.utc)

    sq_bound = col_type.process_bind_param(plus3, sqlite.dialect())
    assert sq_bound is not None and sq_bound.tzinfo is None
    assert sq_bound == datetime(2026, 12, 24, 22, 0, 0)
    sq_read = col_type.process_result_value(sq_bound, sqlite.dialect())
    assert sq_read == datetime(2026, 12, 24, 22, 0, 0, tzinfo=timezone.utc)
