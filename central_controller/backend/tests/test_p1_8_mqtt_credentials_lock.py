"""P1-8 tests: Locked, atomic MQTT credential updates and fail-loud corruption protection."""

from __future__ import annotations

import concurrent.futures
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings  # noqa: E402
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


def test_p1_8_parallel_provisioning_preserves_all_20_credentials(tmp_path: Path):
    settings = _make_settings(tmp_path)
    app = create_app(settings)
    with TestClient(app):
        dm = app.state.container.device_manager

        def _prov(i: int) -> str:
            res = dm.provision_device(f"rx-par-{i:02d}", controller_url="http://127.0.0.1:8000")
            return res.mqtt_username

        with concurrent.futures.ThreadPoolExecutor(max_workers=20) as pool:
            futures = [pool.submit(_prov, i) for i in range(20)]
            created_users = {f.result() for f in futures}

        assert len(created_users) == 20
        raw = json.loads(settings.mqtt_credentials_file.read_text(encoding="utf-8"))
        usernames = {u["username"] for u in raw["users"]}
        assert settings.mqtt_username in usernames
        for u in created_users:
            assert u in usernames, f"Lost MQTT credential for {u} during parallel provisioning"
        assert len(raw["users"]) == 21


def test_p1_8_corrupt_credentials_file_preserved_and_fails_loudly(tmp_path: Path):
    settings = _make_settings(tmp_path)
    app = create_app(settings)
    with TestClient(app):
        dm = app.state.container.device_manager
        dm.provision_device("rx-keep", controller_url="http://127.0.0.1:8000")

        corrupt_payload = '{"users": [{"username": "vtw_controller" BROKEN_JSON'
        settings.mqtt_credentials_file.write_text(corrupt_payload, encoding="utf-8")

        with pytest.raises(RuntimeError, match="Corrupt MQTT credentials file"):
            dm._sync_device_mqtt_credential("rx-new", "device_rx-new", "secret-123")
        assert settings.mqtt_credentials_file.read_text(encoding="utf-8") == corrupt_payload

        with pytest.raises(RuntimeError, match="Corrupt MQTT credentials file"):
            dm._ensure_controller_mqtt_credentials()
        assert settings.mqtt_credentials_file.read_text(encoding="utf-8") == corrupt_payload

        with pytest.raises(RuntimeError, match="Corrupt MQTT credentials file"):
            dm._remove_device_mqtt_credential("device_rx-keep")
        assert settings.mqtt_credentials_file.read_text(encoding="utf-8") == corrupt_payload

        # Wrong schema (non-dict or non-list users) also preserved and rejected loudly
        bad_schema = '{"users": "not-a-list"}'
        settings.mqtt_credentials_file.write_text(bad_schema, encoding="utf-8")
        with pytest.raises(RuntimeError, match="Corrupt MQTT credentials file"):
            dm._sync_device_mqtt_credential("rx-new2", "device_rx-new2", "secret-456")
        assert settings.mqtt_credentials_file.read_text(encoding="utf-8") == bad_schema
