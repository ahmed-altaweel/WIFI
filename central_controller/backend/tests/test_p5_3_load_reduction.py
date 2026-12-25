"""P5-3 tests: Device token cache/invalidation, upload broadcast throttling, SQL summary counts, and WS send timeout."""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings  # noqa: E402
from app.database.models_orm import CommandORM, RecordingORM  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services.websocket_manager import WebSocketManager  # noqa: E402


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


def test_p5_3_device_token_cache_invalidation_and_chunk_broadcast_throttling(tmp_path: Path, monkeypatch):
    import app.services.device_manager as dm_mod

    app = create_app(_make_settings(tmp_path))
    with TestClient(app) as client:
        headers = _auth_headers(client)
        prov = client.post("/api/devices/provision", json={"device_id": "rx-p53"}, headers=headers).json()
        dev_headers = {"X-Device-ID": "rx-p53", "X-Device-Token": prov["device_token"]}

        sess = client.post(
            "/api/sessions",
            json={
                "name": "P5-3 Session",
                "selected_receivers": ["rx-p53"],
                "schema_id": "vtw-default-rssi-v1",
                "output_formats": ["CSV"],
            },
            headers=headers,
        ).json()
        sid = sess["session_id"]
        with app.state.container.db_manager.session() as db:
            db.add(RecordingORM(recording_id="rec-p53", session_id=sid, device_id="rx-p53", status="Stopped", schema_version=1))

        chunks = [f"row-{i:02d},OK\n".encode("utf-8") for i in range(12)]
        payload = b"".join(chunks)
        sha = hashlib.sha256(payload).hexdigest()

        pbkdf2_calls = 0
        orig_verify = dm_mod.verify_password

        def spy_verify(plain: str, stored_hash: str) -> bool:
            nonlocal pbkdf2_calls
            pbkdf2_calls += 1
            return orig_verify(plain, stored_hash)

        monkeypatch.setattr(dm_mod, "verify_password", spy_verify)

        ws_events: list[tuple[str, str]] = []
        orig_broadcast = app.state.container.ws_manager.broadcast

        async def spy_broadcast(event: str, data):
            if event == "upload_updated":
                ws_events.append((event, data["status"]))
            return await orig_broadcast(event, data)

        monkeypatch.setattr(app.state.container.ws_manager, "broadcast", spy_broadcast)

        init_r = client.post(
            "/api/uploads/init",
            headers=dev_headers,
            json={
                "recording_id": "rec-p53",
                "session_id": sid,
                "filename": "RSSI.csv",
                "format": "CSV",
                "expected_checksum": sha,
                "total_bytes": len(payload),
            },
        )
        assert init_r.status_code == 200
        uid = init_r.json()["upload_id"]

        offset = 0
        for ch in chunks:
            r_ch = client.put(
                f"/api/uploads/{uid}/chunk",
                params={"offset": offset},
                headers={**dev_headers, "Content-Type": "application/octet-stream"},
                content=ch,
            )
            assert r_ch.status_code == 200
            offset += len(ch)

        comp = client.post(f"/api/uploads/{uid}/complete", headers=dev_headers)
        assert comp.status_code == 200
        assert comp.json()["status"] == "Completed"

        # 1. PBKDF2 should run at most once for all 14 authenticated calls (init + 12 chunks + complete)
        assert pbkdf2_calls == 1, f"Expected 1 PBKDF2 verification with cache, got {pbkdf2_calls}"

        # 2. Progress broadcasts throttled, while terminal Completed state is ALWAYS sent
        assert ws_events[0] == ("upload_updated", "Uploading")
        assert ws_events[-1] == ("upload_updated", "Completed")
        assert len(ws_events) < 6, f"Expected throttled progress broadcasts, got {len(ws_events)}: {ws_events}"

        # 3. Reprovisioning immediately invalidates old token cache!
        prov2 = client.post("/api/devices/provision", json={"device_id": "rx-p53"}, headers=headers).json()
        assert prov2["device_token"] != prov["device_token"]
        assert client.post(f"/api/uploads/{uid}/complete", headers=dev_headers).status_code == 401
        new_headers = {"X-Device-ID": "rx-p53", "X-Device-Token": prov2["device_token"]}
        assert client.post(f"/api/uploads/{uid}/complete", headers=new_headers).status_code == 200

        # 4. Deleting device immediately invalidates new token cache too!
        assert client.delete("/api/devices/rx-p53", headers=headers).status_code == 200
        assert client.post(f"/api/uploads/{uid}/complete", headers=new_headers).status_code == 401


def test_p5_3_dashboard_summary_uses_count_queries_without_full_table_loads(tmp_path: Path, monkeypatch):
    app = create_app(_make_settings(tmp_path))
    with TestClient(app) as client:
        headers = _auth_headers(client)
        c = app.state.container
        c.device_manager.provision_device("rx-sum1", controller_url="http://127.0.0.1:8000")
        client.post(
            "/api/sessions",
            json={
                "name": "S1",
                "selected_receivers": ["rx-sum1"],
                "schema_id": "vtw-default-rssi-v1",
                "output_formats": ["CSV"],
            },
            headers=headers,
        ).raise_for_status()
        with c.db_manager.session() as db:
            db.add(CommandORM(command_id="cmd-fail-1", device_id="rx-sum1", action="scan_networks", payload_json="{}", status="failed"))

        # Must NOT call full-table list_devices / list_sessions / list_uploads / list_commands
        for target_obj, attr in (
            (c.device_manager, "list_devices"),
            (c.session_manager, "list_sessions"),
            (c.upload_manager, "list_uploads"),
            (c.comm_manager, "list_commands"),
        ):
            monkeypatch.setattr(target_obj, attr, lambda *a, _a=attr, **kw: (_ for _ in ()).throw(AssertionError(f"{_a} should not be called")))

        res = client.get("/api/dashboard/summary", headers=headers)
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["total_devices"] == 1
        assert data["online_devices"] == 0
        assert data["offline_devices"] == 1
        assert data["failed_operations"] == 1


def test_p5_3_websocket_broadcast_times_out_slow_client_without_blocking_fast_client():
    wm = WebSocketManager(send_timeout_seconds=0.12)
    fast_msgs = []

    class FastWS:
        async def accept(self):
            pass

        async def send_json(self, msg):
            fast_msgs.append(msg)

    class SlowWS:
        async def accept(self):
            pass

        async def send_json(self, msg):
            await asyncio.sleep(3.0)

    async def _run():
        fast = FastWS()
        slow = SlowWS()
        await wm.connect(fast)
        await wm.connect(slow)
        t0 = time.monotonic()
        await wm.broadcast("upload_updated", {"upload_id": "u1", "status": "Uploading"})
        elapsed = time.monotonic() - t0
        assert elapsed < 0.6, f"Slow client blocked broadcast for {elapsed:.2f}s"
        assert len(fast_msgs) == 1
        assert fast in wm._connections
        assert slow not in wm._connections

    asyncio.run(_run())
