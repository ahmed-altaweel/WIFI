"""P5-4 tests: Streaming dataset & ground-truth upload size/count limits returning HTTP 413."""

from __future__ import annotations

import io
import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


def _make_settings(tmp_path: Path, *, max_upload_bytes: int = 4096) -> Settings:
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
        max_upload_bytes=max_upload_bytes,
        initial_admin_username="admin",
        initial_admin_password="AdminPassword123!",
        mqtt_enabled=False,
        mqtt_credentials_file=data_dir / "mqtt_creds.json",
    )


def _auth_headers(client: TestClient) -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"username": "admin", "password": "AdminPassword123!"})
    resp.raise_for_status()
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_p5_4_oversized_dataset_and_ground_truth_return_413_while_streaming(tmp_path: Path, monkeypatch):
    from fastapi import UploadFile

    app = create_app(_make_settings(tmp_path, max_upload_bytes=2048))
    with TestClient(app) as client:
        headers = _auth_headers(client)

        client.post("/api/devices/provision", json={"device_id": "rx-p54"}, headers=headers).raise_for_status()
        sess = client.post(
            "/api/sessions",
            json={
                "name": "P5-4 Session",
                "selected_receivers": ["rx-p54"],
                "schema_id": "vtw-default-rssi-v1",
                "output_formats": ["CSV"],
            },
            headers=headers,
        ).json()
        sid = sess["session_id"]

        # Track whether UploadFile.read was ever called with size=-1 (full-file buffering!)
        full_reads = []
        orig_read = UploadFile.read

        async def spy_read(self, size: int = -1):
            if size is None or size < 0:
                full_reads.append(self.filename)
            return await orig_read(self, size)

        monkeypatch.setattr(UploadFile, "read", spy_read)

        # 1. Single oversized dataset CSV (> 2048 bytes) -> 413 without full buffering
        oversized_csv = b"Scan_Start,Receiver,Transmitter,RSSI_dBm,Status\n" + (b"2026-12-25 12:00:00,RX1,TX1,-50,detected\n" * 120)
        r_big = client.post(
            "/api/processing/datasets-upload",
            files={"files": ("big.csv", io.BytesIO(oversized_csv), "text/csv")},
            headers=headers,
        )
        assert r_big.status_code == 413, f"Expected 413 for oversized dataset, got {r_big.status_code}: {r_big.text}"
        assert full_reads == [], f"UploadFile.read(-1) buffered whole file in memory for: {full_reads}"

        # 2. Combined multi-file dataset upload exceeding cumulative max_upload_bytes -> 413
        part_csv = b"Scan_Start,Receiver,Transmitter,RSSI_dBm,Status\n" + (b"2026-12-25 12:00:00,RX1,TX1,-50,detected\n" * 35)
        assert 1200 < len(part_csv) < 2048
        r_cum = client.post(
            "/api/processing/datasets-upload",
            files=[
                ("files", ("part1.csv", io.BytesIO(part_csv), "text/csv")),
                ("files", ("part2.csv", io.BytesIO(part_csv), "text/csv")),
            ],
            headers=headers,
        )
        assert r_cum.status_code == 413

        # 3. Too many files (> max_dataset_files) -> 413 immediately
        app.state.container.settings.max_dataset_files = 2
        small_csv = b"Scan_Start,Receiver,Transmitter,RSSI_dBm,Status\n2026-12-25 12:00:00,RX1,TX1,-50,detected\n"
        r_many = client.post(
            "/api/processing/datasets-upload",
            files=[
                ("files", ("a.csv", io.BytesIO(small_csv), "text/csv")),
                ("files", ("b.csv", io.BytesIO(small_csv), "text/csv")),
                ("files", ("c.csv", io.BytesIO(small_csv), "text/csv")),
            ],
            headers=headers,
        )
        assert r_many.status_code == 413

        # 4. Oversized Ground Truth upload -> 413 without full buffering
        oversized_gt = b"time,person,x,y\n" + (b"2026-12-25T10:00:00Z,1,2.0,3.0\n" * 120)
        r_gt = client.post(
            "/api/processing/truth-upload",
            params={"experiment_id": sid},
            files={"file": ("gt.csv", io.BytesIO(oversized_gt), "text/csv")},
            headers=headers,
        )
        assert r_gt.status_code == 413
        assert full_reads == []

        # 5. Valid small dataset upload still succeeds (201)
        r_ok = client.post(
            "/api/processing/datasets-upload",
            files=[("files", ("ok.csv", io.BytesIO(small_csv), "text/csv"))],
            headers=headers,
        )
        assert r_ok.status_code == 201, r_ok.text
        assert full_reads == []
