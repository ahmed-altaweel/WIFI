"""P3-4 failing-first regression tests: upload error classification, conflict re-init, archive, and safe delete."""

from __future__ import annotations

import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, List

TESTS_DIR = Path(__file__).resolve().parent
AGENT_ROOT = TESTS_DIR.parent
for p in (AGENT_ROOT, TESTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from agent.config import AgentConfig  # noqa: E402
from agent.file_uploader import FileUploader  # noqa: E402
from agent.local_storage import LocalStorageManager, compute_sha256  # noqa: E402


class _MockUploadServer:
    """Minimal threaded HTTP server simulating controller /api/uploads/* responses."""

    def __init__(self, handler_fn: Callable[[str, str, Dict[str, str], bytes], tuple[int, Dict[str, Any]]]):
        self.handler_fn = handler_fn
        self.requests: List[tuple[str, str]] = []
        self._lock = threading.Lock()
        parent = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def _dispatch(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length > 0 else b""
                headers = {k.lower(): v for k, v in self.headers.items()}
                with parent._lock:
                    parent.requests.append((self.command, self.path))
                code, payload = parent.handler_fn(self.command, self.path, headers, body)
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self):
                self._dispatch()

            def do_PUT(self):
                self._dispatch()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_args):
        self.server.shutdown()
        self.server.server_close()


def _seed_file(tmp_path: Path, storage: LocalStorageManager, name: str = "RSSI.csv", content: bytes = b"a,b\n1,2\n") -> Path:
    rec_dir = storage.get_recording_dir("sess-u", "rec-u")
    fpath = rec_dir / name
    fpath.write_bytes(content)
    storage.enqueue_upload(
        "sess-u",
        "rec-u",
        {
            "filename": name,
            "format": "CSV",
            "path": fpath,
            "checksum": compute_sha256(fpath),
            "size_bytes": fpath.stat().st_size,
        },
    )
    return fpath


def _cfg(tmp_path: Path, base_url: str, delete_after: bool = False) -> AgentConfig:
    return AgentConfig(
        device_id="rx-upl",
        device_token="tok-upl",
        controller_url=base_url,
        local_data_dir=tmp_path / "ReceiverData",
        log_file=tmp_path / "logs" / "upl.log",
        upload_chunk_size=1024,
        upload_retry_base_seconds=0.05,
        upload_retry_max_seconds=0.1,
        delete_local_after_upload=delete_after,
    )


def test_p3_4_401_and_403_pause_without_infinite_retry_and_allow_manual_retry(tmp_path: Path):
    storage = LocalStorageManager(tmp_path / "ReceiverData")
    fpath = _seed_file(tmp_path, storage)
    status_events: List[tuple[str, Dict[str, Any]]] = []

    mode = {"code": 401}

    def handler(method: str, path: str, _hdrs: Dict[str, str], _body: bytes):
        if mode["code"] == 401:
            return 401, {"detail": "Invalid device credentials"}
        if mode["code"] == 403:
            return 403, {"detail": "Recording does not belong to this device"}
        if path == "/api/uploads/init":
            return 200, {"upload_id": "upl-ok", "already_completed": False, "uploaded_bytes": 0}
        if path.startswith("/api/uploads/upl-ok/chunk"):
            return 200, {"upload_id": "upl-ok", "status": "Uploading"}
        if path == "/api/uploads/upl-ok/complete":
            return 200, {"upload_id": "upl-ok", "status": "Completed"}
        return 404, {"detail": "not found"}

    with _MockUploadServer(handler) as srv:
        uploader = FileUploader(
            _cfg(tmp_path, srv.base_url, delete_after=True),
            storage,
            on_status_change=lambda st, d: status_events.append((st, d)),
        )
        uploader.start()
        try:
            deadline = time.time() + 3.0
            while time.time() < deadline:
                q = storage.load_upload_queue()
                if q and q[0].get("status") == "failed":
                    break
                time.sleep(0.02)
            q = storage.load_upload_queue()
            assert q[0]["status"] == "failed"
            assert "401" in (q[0].get("last_error") or "")
            assert fpath.exists(), "Local file MUST NOT be deleted on 401"

            # Wait briefly to confirm 401 is paused (no infinite automatic retries)
            calls_after_fail = len(srv.requests)
            time.sleep(0.25)
            assert len(srv.requests) == calls_after_fail

            # Switch to 403 and trigger manual retry
            mode["code"] = 403
            assert uploader.retry_now() == 1
            deadline = time.time() + 3.0
            while time.time() < deadline:
                q = storage.load_upload_queue()
                if q and q[0].get("status") == "failed" and "403" in (q[0].get("last_error") or ""):
                    break
                time.sleep(0.02)
            assert storage.load_upload_queue()[0]["status"] == "failed"
            assert "403" in (storage.load_upload_queue()[0].get("last_error") or "")
            assert fpath.exists(), "Local file MUST NOT be deleted on 403"

            # Now fix auth and trigger manual retry -> upload succeeds and archives
            mode["code"] = 200
            assert uploader.retry_now() == 1
            deadline = time.time() + 3.0
            while time.time() < deadline:
                if storage.get_upload_summary()["completed"] == 1:
                    break
                time.sleep(0.02)
            assert storage.get_upload_summary()["completed"] == 1
            assert not fpath.exists(), "Local file deleted only after server-confirmed completion"
        finally:
            uploader.stop()


def test_p3_4_reinit_on_409_offset_and_422_checksum_conflicts(tmp_path: Path):
    storage = LocalStorageManager(tmp_path / "ReceiverData")
    fpath = _seed_file(tmp_path, storage, content=b"0123456789" * 200)  # 2000 bytes (2 chunks of 1024)

    state = {"init_calls": 0, "chunk_calls": 0, "complete_calls": 0, "received": bytearray()}

    def handler(method: str, path: str, _hdrs: Dict[str, str], body: bytes):
        if path == "/api/uploads/init":
            state["init_calls"] += 1
            if state["init_calls"] == 1:
                # Server claims offset 500, then rejects chunk with 409 offset conflict
                return 200, {"upload_id": "upl-1", "already_completed": False, "uploaded_bytes": 500}
            state["received"] = bytearray()
            return 200, {"upload_id": f"upl-{state['init_calls']}", "already_completed": False, "uploaded_bytes": 0}
        if path.endswith("/chunk") or "/chunk?" in path:
            state["chunk_calls"] += 1
            if path.startswith("/api/uploads/upl-1/"):
                return 409, {"detail": "Offset mismatch"}
            state["received"].extend(body)
            return 200, {"status": "Uploading"}
        if path.endswith("/complete"):
            state["complete_calls"] += 1
            if state["complete_calls"] == 1:
                # First complete returns 422 checksum mismatch -> must trigger re-init
                return 422, {"detail": "Checksum mismatch"}
            return 200, {"status": "Completed"}
        return 404, {"detail": "not found"}

    with _MockUploadServer(handler) as srv:
        uploader = FileUploader(_cfg(tmp_path, srv.base_url, delete_after=False), storage)
        item = storage.load_upload_queue()[0]
        # First round: 409 on chunk -> re-inits to upl-2 -> 422 on complete!
        # Let's verify upload_single_item re-inits on 409 (and on 422 in next attempt or same attempt)
        ok = False
        for _ in range(2):
            try:
                ok = uploader.upload_single_item(item)
                if ok:
                    break
            except Exception:
                pass
        assert ok is True
        assert state["init_calls"] >= 2
        assert state["complete_calls"] == 2
        assert bytes(state["received"]) == fpath.read_bytes()
        assert fpath.exists(), "delete_local_after_upload=False must preserve file"


def test_p3_4_archives_completed_entries_and_already_completed_respects_delete_flag(tmp_path: Path):
    storage = LocalStorageManager(tmp_path / "ReceiverData")
    fpath1 = _seed_file(tmp_path, storage, name="RSSI.csv", content=b"c1\n1\n")
    fpath2 = _seed_file(tmp_path, storage, name="RSSI.json", content=b"[]")

    def handler(method: str, path: str, _hdrs: Dict[str, str], body: bytes):
        if path == "/api/uploads/init":
            req = json.loads(body.decode("utf-8"))
            if req["filename"] == "RSSI.json":
                return 200, {"upload_id": "upl-already", "already_completed": True, "uploaded_bytes": req["total_bytes"]}
            return 200, {"upload_id": "upl-norm", "already_completed": False, "uploaded_bytes": 0}
        if "/chunk" in path:
            return 200, {"status": "Uploading"}
        if path.endswith("/complete"):
            return 200, {"status": "Completed"}
        return 404, {}

    with _MockUploadServer(handler) as srv:
        uploader = FileUploader(_cfg(tmp_path, srv.base_url, delete_after=True), storage)
        uploader.start()
        try:
            deadline = time.time() + 3.0
            while time.time() < deadline:
                if storage.get_upload_summary()["completed"] == 2 and storage.get_upload_summary()["pending"] == 0:
                    break
                time.sleep(0.02)
            assert storage.get_upload_summary() == {
                "total": 2,
                "pending": 0,
                "retry_wait": 0,
                "completed": 2,
                "failed": 0,
            }
            # Active pending queue MUST no longer accumulate completed entries
            assert storage.load_upload_queue() == []
            archived = storage.load_completed_archive()
            assert {a["filename"] for a in archived} == {"RSSI.csv", "RSSI.json"}
            assert not fpath1.exists()
            assert not fpath2.exists()
        finally:
            uploader.stop()


def test_p3_4_disconnect_and_restart_resumes_cleanly(tmp_path: Path):
    storage = LocalStorageManager(tmp_path / "ReceiverData")
    fpath = _seed_file(tmp_path, storage, content=b"x" * 1500)

    fail_network = {"drop": True}

    def handler(method: str, path: str, _hdrs: Dict[str, str], _body: bytes):
        if fail_network["drop"]:
            return 503, {"detail": "Service unavailable"}
        if path == "/api/uploads/init":
            return 200, {"upload_id": "upl-rec", "already_completed": False, "uploaded_bytes": 0}
        if "/chunk" in path:
            return 200, {"status": "Uploading"}
        if path.endswith("/complete"):
            return 200, {"status": "Completed"}
        return 404, {}

    with _MockUploadServer(handler) as srv:
        u1 = FileUploader(_cfg(tmp_path, srv.base_url), storage)
        u1.start()
        deadline = time.time() + 3.0
        while time.time() < deadline:
            q = storage.load_upload_queue()
            if q and q[0].get("status") == "retry_wait":
                break
            time.sleep(0.02)
        assert storage.load_upload_queue()[0]["status"] == "retry_wait"
        assert fpath.exists()
        u1.stop()

        # Simulate restart + outage recovered
        fail_network["drop"] = False
        storage2 = LocalStorageManager(tmp_path / "ReceiverData")
        u2 = FileUploader(_cfg(tmp_path, srv.base_url), storage2)
        u2.start()
        try:
            deadline = time.time() + 3.0
            while time.time() < deadline:
                if storage2.get_upload_summary()["completed"] == 1:
                    break
                time.sleep(0.02)
            assert storage2.get_upload_summary()["completed"] == 1
            assert storage2.load_upload_queue() == []
            assert fpath.exists()
        finally:
            u2.stop()
