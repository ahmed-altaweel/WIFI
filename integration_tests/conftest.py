"""Cross-application integration test fixtures launching independent Controller (with embedded MQTT) and Receiver Agents."""

from __future__ import annotations

import socket
import sys
import threading
import time
from pathlib import Path
from typing import Iterator

import httpx
import pytest
import uvicorn

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT_DIR / "central_controller" / "backend"
AGENT_DIR = ROOT_DIR / "receiver_agent"

for p in (ROOT_DIR, BACKEND_DIR, AGENT_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class LiveTestStack:
    def __init__(self, tmp_path: Path):
        self.tmp_path = tmp_path
        self.mqtt_port = find_free_port()
        self.http_port = find_free_port()
        self.cred_file = tmp_path / "mqtt_credentials.json"
        self.storage_root = tmp_path / "recordings"
        self.staging_dir = tmp_path / "staging"
        self.data_dir = tmp_path / "data"

        self.settings = Settings(
            host="127.0.0.1",
            port=self.http_port,
            data_dir=self.data_dir,
            database_url=f"sqlite:///{(self.data_dir / 'test_controller.db').as_posix()}",
            storage_root=self.storage_root,
            allowed_storage_roots=[self.storage_root],
            upload_staging_dir=self.staging_dir,
            initial_admin_username="testadmin",
            initial_admin_password="TestPassword123!",
            mqtt_enabled=True,
            mqtt_embedded=True,
            mqtt_bind_host="127.0.0.1",
            mqtt_host="127.0.0.1",
            mqtt_port=self.mqtt_port,
            mqtt_credentials_file=self.cred_file,
            heartbeat_timeout_seconds=3,
            command_timeout_seconds=3,
        )

        self.app = create_app(self.settings)
        config = uvicorn.Config(self.app, host="127.0.0.1", port=self.http_port, log_level="warning")
        self._server = uvicorn.Server(config)
        self._server_thread = threading.Thread(target=self._server.run, daemon=True)
        self._server_thread.start()

        with httpx.Client(base_url=self.base_url, timeout=5.0, trust_env=False) as probe:
            deadline = time.time() + 10.0
            while time.time() < deadline:
                try:
                    r = probe.get("/api/health")
                    if r.status_code == 200 and r.json().get("mqtt_connected"):
                        break
                except Exception:
                    pass
                time.sleep(0.1)

            login_resp = probe.post(
                "/api/auth/login",
                json={"username": "testadmin", "password": "TestPassword123!"},
            )
            login_resp.raise_for_status()
            self.admin_token = login_resp.json()["access_token"]

        self.client = httpx.Client(
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {self.admin_token}"},
            timeout=10.0,
            trust_env=False,
        )

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.http_port}"

    def close(self) -> None:
        self.client.close()
        self._server.should_exit = True
        self._server_thread.join(timeout=5.0)


@pytest.fixture
def live_stack(tmp_path: Path) -> Iterator[LiveTestStack]:
    stack = LiveTestStack(tmp_path)
    try:
        yield stack
    finally:
        stack.close()
