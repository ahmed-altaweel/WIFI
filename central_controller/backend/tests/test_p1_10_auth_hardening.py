"""P1-10 tests: Auth hardening (header-only REST, serialized setup, login throttling, WS active-user/first-frame auth, log redaction, CORS)."""

from __future__ import annotations

import concurrent.futures
import io
import json
import logging
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


def _make_settings(
    tmp_path: Path,
    *,
    cors_origins: list[str] | None = None,
    seed_admin: bool = True,
) -> Settings:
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
        initial_admin_username="admin" if seed_admin else "",
        initial_admin_password="AdminPassword123!" if seed_admin else "",
        mqtt_enabled=False,
        mqtt_credentials_file=data_dir / "mqtt_creds.json",
        cors_origins=cors_origins if cors_origins is not None else ["*"],
    )


def test_p1_10_parallel_initial_setup_creates_only_one_admin(tmp_path: Path):
    app = create_app(_make_settings(tmp_path, seed_admin=False))
    with TestClient(app) as client:
        assert client.get("/api/auth/status").json()["setup_required"] is True

        def _setup(i: int) -> int:
            r = client.post(
                "/api/auth/setup",
                json={"username": f"admin{i}", "password": "StrongPassword123!"},
            )
            return r.status_code

        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
            statuses = [f.result() for f in [pool.submit(_setup, i) for i in range(12)]]

        assert statuses.count(200) == 1, f"Expected exactly one 200 setup, got {statuses}"
        assert statuses.count(409) == 11, f"Expected 11 conflicts, got {statuses}"
        with app.state.container.db_manager.session() as db:
            assert app.state.container.user_repo.count(db) == 1


def test_p1_10_rest_rejects_query_token_and_login_throttling_and_cors(tmp_path: Path):
    app = create_app(_make_settings(tmp_path, cors_origins=["*"]))
    with TestClient(app) as client:
        # 1. Login fails throttle after repeated bad attempts -> 429, then recovers with valid creds after reset or new user
        for _ in range(5):
            r_bad = client.post("/api/auth/login", json={"username": "admin", "password": "WrongPassword!"})
            assert r_bad.status_code == 401
        r_throttled = client.post("/api/auth/login", json={"username": "admin", "password": "WrongPassword!"})
        assert r_throttled.status_code == 429
        assert "Retry-After" in r_throttled.headers

        # A distinct username isn't blocked by admin's lockout; create an active second user via DB or use another key
        with app.state.container.db_manager.session() as db:
            from app.core.security import hash_password
            app.state.container.user_repo.create(
                db,
                username="operator2",
                password_hash=hash_password("OperatorPass123!"),
                role="admin",
            )
        r_login = client.post("/api/auth/login", json={"username": "operator2", "password": "OperatorPass123!"})
        assert r_login.status_code == 200
        tok = r_login.json()["access_token"]

        # 2. REST rejects ?token= and accepts Authorization: Bearer
        assert client.get("/api/devices", params={"token": tok}).status_code == 401
        assert client.get("/api/auth/me", params={"token": tok}).status_code == 401
        assert client.get("/api/devices", headers={"Authorization": f"Bearer {tok}"}).status_code == 200
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 200

        # 3. Wildcard CORS disables allow-credentials
        cors_resp = client.options(
            "/api/devices",
            headers={"Origin": "https://example.com", "Access-Control-Request-Method": "GET"},
        )
        assert cors_resp.headers.get("access-control-allow-credentials", "").lower() != "true"

    # Explicit non-wildcard CORS allows credentials
    app_explicit = create_app(_make_settings(tmp_path / "explicit", cors_origins=["http://localhost:5173"]))
    with TestClient(app_explicit) as client2:
        cors_resp2 = client2.options(
            "/api/devices",
            headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
        )
        assert cors_resp2.headers.get("access-control-allow-credentials", "").lower() == "true"


def test_p1_10_websocket_active_user_check_first_frame_auth_and_log_redaction(tmp_path: Path, capsys):
    from app.core.logging_config import TokenRedactionFilter
    app = create_app(_make_settings(tmp_path))
    with TestClient(app) as client:
        r_login = client.post("/api/auth/login", json={"username": "admin", "password": "AdminPassword123!"})
        tok = r_login.json()["access_token"]

        # 1. First-frame auth over clean /ws URL succeeds and sends snapshot
        with client.websocket_connect("/ws") as ws:
            ws.send_text(json.dumps({"type": "auth", "token": tok}))
            snap = ws.receive_json()
            assert snap["event"] == "snapshot"
            ws.send_text("ping")
            assert ws.receive_json()["event"] == "pong"

        # 2. Legacy /ws?token=... still connects for integration compatibility
        with client.websocket_connect(f"/ws?token={tok}") as ws_legacy:
            snap_legacy = ws_legacy.receive_json()
            assert snap_legacy["event"] == "snapshot"

        # 3. Malformed first frame or bad token closes cleanly with 1008
        with client.websocket_connect("/ws") as ws_bad:
            ws_bad.send_text("not-json")
            msg = ws_bad.receive()
            assert msg["type"] == "websocket.close" and msg["code"] == 1008

        # 4. Deactivated user is rejected on both legacy WS and first-frame WS with 1008
        with app.state.container.db_manager.session() as db:
            u = app.state.container.user_repo.get_by_username(db, "admin")
            assert u is not None
            u.is_active = False

        with pytest.raises(WebSocketDisconnect) as exc_info:
            with client.websocket_connect(f"/ws?token={tok}"):
                pass
        assert exc_info.value.code == 1008

        with client.websocket_connect("/ws") as ws_inact2:
            ws_inact2.send_text(json.dumps({"type": "auth", "token": tok}))
            msg2 = ws_inact2.receive()
            assert msg2["type"] == "websocket.close" and msg2["code"] == 1008

        # 5. Access logger & root logger redact token= in both msg and args even after uvicorn Config mutates levels!
        uvicorn_access = logging.getLogger("uvicorn.access")
        secret_tok = "eyJhbGciOiJIUzI1NiJ9.SECRET_JWT_PAYLOAD.SIG"
        buf = io.StringIO()
        cap_handler = logging.StreamHandler(buf)
        cap_handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
        prev_level = uvicorn_access.level
        prev_disabled = uvicorn_access.disabled
        uvicorn_access.disabled = False
        uvicorn_access.setLevel(logging.INFO)
        uvicorn_access.addHandler(cap_handler)
        try:
            uvicorn_access.info('%s - "%s %s HTTP/%s" %d', "127.0.0.1:50000", "GET", f"/ws?token={secret_tok}", "1.1", 101)
            uvicorn_access.info(f"GET /api/devices?token={secret_tok}")
        finally:
            uvicorn_access.removeHandler(cap_handler)
            uvicorn_access.setLevel(prev_level)
            uvicorn_access.disabled = prev_disabled
        out = buf.getvalue()
        assert secret_tok not in out
        assert out.count("token=[REDACTED]") == 2

        capsys.readouterr()
        logging.getLogger("vtw.test").info('%s %s', "GET", f"/api/devices?token={secret_tok}")
        root_out = capsys.readouterr().out
        assert secret_tok not in root_out
        assert "token=[REDACTED]" in root_out

        # Direct filter test for dict/tuple %-args
        rec = logging.LogRecord(
            name="uvicorn.access",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="%(method)s %(path)s",
            args={"method": "GET", "path": f"/ws?token={secret_tok}&foo=1"},
            exc_info=None,
        )
        assert TokenRedactionFilter().filter(rec) is True
        assert secret_tok not in rec.getMessage()
        assert "token=[REDACTED]&foo=1" in rec.getMessage()


def test_p1_10_throttler_pruning_and_ws_auth_timeout():
    import asyncio
    from unittest.mock import AsyncMock, MagicMock
    from app.api.ws import websocket_endpoint
    from app.core.security import LoginAttemptThrottler

    # Bounded throttler evicts old keys cleanly
    throttler = LoginAttemptThrottler(window_seconds=60.0, max_failures=3, max_keys=5)
    for idx in range(12):
        throttler.record_failure(("127.0.0.1", f"user{idx}"))
    assert len(throttler._failures) <= 5

    # Hanging WebSocket with no auth frame times out and closes with 1008
    fake_ws = MagicMock()
    fake_ws.app.state.container = MagicMock()
    fake_ws.accept = AsyncMock()
    fake_ws.close = AsyncMock()

    async def _never():
        await asyncio.sleep(10)
        return ""

    fake_ws.receive_text = _never

    async def _run_timeout():
        orig_wait_for = asyncio.wait_for
        async def _fast_wait_for(coro, timeout=None):
            return await orig_wait_for(coro, timeout=0.05)
        asyncio.wait_for = _fast_wait_for
        try:
            await websocket_endpoint(fake_ws, token="")
        finally:
            asyncio.wait_for = orig_wait_for

    asyncio.run(_run_timeout())
    fake_ws.accept.assert_awaited_once()
    fake_ws.close.assert_awaited_once_with(code=1008)
