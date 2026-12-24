"""P2-5 regression tests: provisioning advertised host/URL, validated LAN detection, and warnings."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


def _make_app(tmp_path: Path, **overrides):
    data_dir = tmp_path / "data"
    storage_root = tmp_path / "recordings"
    kwargs = dict(
        host="0.0.0.0",
        port=8000,
        data_dir=data_dir,
        database_url=f"sqlite:///{(data_dir / 'test.db').as_posix()}",
        storage_root=storage_root,
        allowed_storage_roots=[storage_root],
        upload_staging_dir=tmp_path / "staging",
        processing_runs_dir=data_dir / "runs",
        initial_admin_username="admin",
        initial_admin_password="AdminPassword123!",
        mqtt_enabled=False,
        mqtt_bind_host="0.0.0.0",
        mqtt_host="127.0.0.1",
        mqtt_port=1883,
        mqtt_credentials_file=data_dir / "mqtt_creds.json",
    )
    kwargs.update(overrides)
    settings = Settings(**kwargs)
    return create_app(settings), settings


def _login_headers(client: TestClient) -> dict:
    login = client.post("/api/auth/login", json={"username": "admin", "password": "AdminPassword123!"})
    login.raise_for_status()
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def test_p2_5_advertised_host_and_url_override_vite_loopback_and_keep_controller_mqtt_host(tmp_path: Path):
    app, settings = _make_app(
        tmp_path,
        advertised_host="192.168.50.10",
        advertised_url="http://192.168.50.10:8080",
        mqtt_host="127.0.0.1",
    )
    with TestClient(app) as client:
        headers = _login_headers(client)
        # Simulate Vite proxy rewriting Host header to 127.0.0.1:8000
        resp = client.post(
            "/api/devices/provision",
            headers={**headers, "Host": "127.0.0.1:8000"},
            json={"device_id": "rx-adv-1"},
        )
        resp.raise_for_status()
        data = resp.json()
        assert data["mqtt_host"] == "192.168.50.10"
        assert data["controller_url"] == "http://192.168.50.10:8080"
        assert data["warnings"] == []
        # Controller's own connection setting must stay 127.0.0.1
        assert settings.mqtt_host == "127.0.0.1"


def test_p2_5_auto_detects_validated_lan_ip_with_warning_when_behind_vite_proxy(
    tmp_path: Path, monkeypatch, caplog
):
    from app.services import device_manager as dm_mod

    monkeypatch.setattr(dm_mod, "detect_lan_ip", lambda: "192.168.1.77")

    app, _ = _make_app(tmp_path)
    with caplog.at_level(logging.WARNING):
        with TestClient(app) as client:
            headers = _login_headers(client)
            resp = client.post(
                "/api/devices/provision",
                headers={**headers, "Host": "127.0.0.1:8000"},
                json={"device_id": "rx-lan-1"},
            )
            resp.raise_for_status()
            data = resp.json()

    assert data["mqtt_host"] == "192.168.1.77"
    assert data["controller_url"] == "http://192.168.1.77:8000"
    assert len(data["warnings"]) >= 1
    assert any("VTW_ADVERTISED" in w for w in data["warnings"])


def test_p2_5_rejects_invalid_lan_candidates_and_warns_on_loopback_fallback(
    tmp_path: Path, monkeypatch, caplog
):
    from app.services import device_manager as dm_mod

    # Ensure validator rejects loopback, APIPA (169.254.x.x), unspecified (0.0.0.0), and invalid strings
    assert not dm_mod.is_valid_lan_ip("127.0.0.1")
    assert not dm_mod.is_valid_lan_ip("169.254.10.20")
    assert not dm_mod.is_valid_lan_ip("0.0.0.0")
    assert not dm_mod.is_valid_lan_ip("not-an-ip")
    assert dm_mod.is_valid_lan_ip("192.168.1.50")

    monkeypatch.setattr(dm_mod, "detect_lan_ip", lambda: None)

    app, _ = _make_app(tmp_path)
    with caplog.at_level(logging.WARNING):
        with TestClient(app) as client:
            headers = _login_headers(client)
            resp = client.post(
                "/api/devices/provision",
                headers={**headers, "Host": "127.0.0.1:8000"},
                json={"device_id": "rx-loopback-warn"},
            )
            resp.raise_for_status()
            data = resp.json()

    assert data["mqtt_host"] == "127.0.0.1"
    assert data["controller_url"] == "http://127.0.0.1:8000"
    assert len(data["warnings"]) >= 1
    assert any("loopback" in w.lower() for w in data["warnings"])


def test_p2_5_forwarded_host_and_invalid_advertised_config(tmp_path: Path):
    import pytest

    # Invalid advertised URL / host rejected
    with pytest.raises(ValueError):
        _make_app(tmp_path / "bad_url", advertised_url="ftp://192.168.1.1")
    with pytest.raises(ValueError):
        _make_app(tmp_path / "bad_host", advertised_host="http://192.168.1.1")

    # X-Forwarded-Host is honored when no VTW_ADVERTISED_* is configured
    app, _ = _make_app(tmp_path / "fwd")
    with TestClient(app) as client:
        headers = _login_headers(client)
        resp = client.post(
            "/api/devices/provision",
            headers={
                **headers,
                "Host": "127.0.0.1:8000",
                "X-Forwarded-Host": "10.20.30.40:8000",
                "X-Forwarded-Proto": "http",
            },
            json={"device_id": "rx-fwd-1"},
        )
        resp.raise_for_status()
        data = resp.json()
        assert data["controller_url"] == "http://10.20.30.40:8000"
        assert data["mqtt_host"] == "10.20.30.40"
        assert len(data["warnings"]) >= 1

    # Explicit non-loopback VTW_MQTT_HOST is preserved when advertised_url is set
    app2, _ = _make_app(
        tmp_path / "ext_mqtt",
        advertised_url="https://vtw.lan:8443",
        mqtt_host="10.0.0.99",
    )
    with TestClient(app2) as client:
        headers = _login_headers(client)
        data2 = client.post("/api/devices/provision", headers=headers, json={"device_id": "rx-ext-mqtt"}).json()
        assert data2["controller_url"] == "https://vtw.lan:8443"
        assert data2["mqtt_host"] == "10.0.0.99"
        assert data2["warnings"] == []
