"""P1-6 tests: Path traversal and run/experiment existence enforcement on media, export, and storage endpoints."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings  # noqa: E402
from app.database.models_orm import ProcessingRunORM  # noqa: E402
from app.main import create_app  # noqa: E402


def _make_settings(tmp_path: Path) -> Settings:
    data_dir = tmp_path / "data"
    storage_root = tmp_path / "recordings"
    alt_root = tmp_path / "alt_storage"
    storage_root.mkdir(parents=True, exist_ok=True)
    alt_root.mkdir(parents=True, exist_ok=True)
    return Settings(
        host="127.0.0.1",
        port=0,
        data_dir=data_dir,
        database_url=f"sqlite:///{(data_dir / 'controller.db').as_posix()}",
        storage_root=storage_root,
        allowed_storage_roots=[storage_root, alt_root],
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


def test_p1_6_media_export_and_storage_path_traversal_blocked(tmp_path: Path):
    settings = _make_settings(tmp_path)
    app = create_app(settings)

    # Plant a secret outside storage_root (in alt_storage) and confirm .jwt_secret exists in data_dir
    alt_secret = tmp_path / "alt_storage" / "other_root_secret.txt"
    alt_secret.write_text("ALT_SECRET", encoding="utf-8")

    with TestClient(app) as client:
        headers = _auth_headers(client)
        assert (settings.data_dir / ".jwt_secret").is_file()

        # Create one legitimate processing run with a valid media artifact
        run_id = "run-valid-media1"
        run_dir = (settings.processing_runs_dir / run_id).resolve()
        plots_dir = run_dir / "plots"
        plots_dir.mkdir(parents=True, exist_ok=True)
        valid_png = plots_dir / "plot.png"
        valid_png.write_bytes(b"\x89PNG\r\n\x1a\nvalid")
        with app.state.container.db_manager.session() as db:
            db.add(
                ProcessingRunORM(
                    run_id=run_id,
                    experiment_id="exp-1",
                    experiment_label="Exp 1",
                    pipeline_id="pipeline_a_v5",
                    pipeline_version="1.0",
                    config_snapshot_json=json.dumps({}),
                    input_files_json=json.dumps([]),
                    status="Completed",
                    output_dir=str(run_dir),
                )
            )

        # 1. Valid media request succeeds
        r_ok = client.get(f"/api/processing/runs/{run_id}/media/plots/plot.png", headers=headers)
        assert r_ok.status_code == 200
        assert r_ok.content == b"\x89PNG\r\n\x1a\nvalid"

        # 2. Traversal in run_id must NEVER reach data_dir/.jwt_secret
        for bad_run in ("..", "../..", "..%2F..", ".%2e"):
            r_media = client.get(f"/api/processing/runs/{bad_run}/media/.jwt_secret", headers=headers)
            assert r_media.status_code in (400, 403, 404), f"run_id={bad_run!r} leaked {r_media.status_code}"
            assert b"jwt" not in r_media.content

        # 3. Direct call to resolve_media_path with '..' or absolute rel_path or unknown run_id
        pm = app.state.container.processing_manager
        for bad_args in (
            ("..", ".jwt_secret"),
            ("../..", "data/.jwt_secret"),
            (run_id, "../../.jwt_secret"),
            (run_id, str((settings.data_dir / ".jwt_secret").resolve())),
            (run_id, "."),
            (run_id, ""),
        ):
            try:
                pm.resolve_media_path(*bad_args)
                raise AssertionError(f"resolve_media_path unexpectedly succeeded for {bad_args!r}")
            except (PermissionError, ValueError, FileNotFoundError, KeyError):
                pass

        # Nonexistent run_id (even if folder exists on disk!) must be rejected
        ghost_dir = (settings.processing_runs_dir / "run-unregistered").resolve()
        ghost_dir.mkdir(parents=True, exist_ok=True)
        (ghost_dir / "orphan.png").write_bytes(b"ghost")
        r_ghost = client.get("/api/processing/runs/run-unregistered/media/orphan.png", headers=headers)
        assert r_ghost.status_code == 404

        # 4. Export endpoint rejects traversal run_id and unsupported format
        assert client.get("/api/processing/runs/..%2F../export/bundle", headers=headers).status_code in (400, 403, 404)
        assert client.get(f"/api/processing/runs/{run_id}/export/invalid_fmt", headers=headers).status_code == 400

        # 5. Experiment preview & dataset delete reject traversal IDs
        assert client.get("/api/processing/experiments/..%2Fsecret/preview", headers=headers).status_code in (400, 403, 404)
        assert client.get("/api/processing/experiments/..secret/preview", headers=headers).status_code == 403
        assert client.delete("/api/processing/datasets/..%2Fsecret", headers=headers).status_code in (400, 403, 404)
        assert client.delete("/api/processing/datasets/..secret", headers=headers).status_code == 403

        # 6. Storage download-path and browse reject absolute paths and paths escaping default_root
        assert client.get(
            "/api/storage/download-path",
            params={"path": str(alt_secret.resolve())},
            headers=headers,
        ).status_code == 403
        assert client.get(
            "/api/storage/download-path",
            params={"path": "../alt_storage/other_root_secret.txt"},
            headers=headers,
        ).status_code == 403
        assert client.get(
            "/api/storage/browse",
            params={"subdir": str(alt_secret.parent.resolve())},
            headers=headers,
        ).status_code == 403
