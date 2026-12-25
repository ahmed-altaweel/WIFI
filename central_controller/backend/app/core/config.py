"""Application settings loaded from environment variables with safe defaults."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import List
from urllib.parse import urlsplit

from dotenv import load_dotenv

load_dotenv()


def _load_or_create_secret(secret_file: Path, env_val: str) -> str:
    if env_val:
        return env_val
    secret_file.parent.mkdir(parents=True, exist_ok=True)
    if secret_file.exists():
        stored = secret_file.read_text(encoding="utf-8").strip()
        if stored:
            return stored
    generated = secrets.token_urlsafe(48)
    secret_file.write_text(generated, encoding="utf-8")
    return generated


@dataclass
class Settings:
    app_name: str = "Vision Through WiFi - Central Controller"
    version: str = "1.0.0"
    host: str = field(default_factory=lambda: os.getenv("VTW_HOST", "0.0.0.0"))
    port: int = field(default_factory=lambda: int(os.getenv("VTW_PORT", "8000")))
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("VTW_DATA_DIR", "data")).resolve())
    database_url: str = ""
    storage_root: Path = field(default_factory=lambda: Path(os.getenv("VTW_STORAGE_ROOT", "data/recordings")).resolve())
    allowed_storage_roots: List[Path] = field(default_factory=list)
    upload_staging_dir: Path = field(default_factory=lambda: Path(os.getenv("VTW_UPLOAD_STAGING_DIR", "data/staging")).resolve())
    processing_runs_dir: Path = field(default_factory=lambda: Path(os.getenv("VTW_PROCESSING_RUNS_DIR", "data/processing_runs")).resolve())
    max_upload_bytes: int = field(default_factory=lambda: int(os.getenv("VTW_MAX_UPLOAD_BYTES", str(512 * 1024 * 1024))))
    max_dataset_files: int = field(default_factory=lambda: int(os.getenv("VTW_MAX_DATASET_FILES", "32")))

    # Auth / JWT
    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = field(default_factory=lambda: int(os.getenv("VTW_JWT_EXPIRE_MINUTES", "720")))
    initial_admin_username: str = field(default_factory=lambda: os.getenv("VTW_ADMIN_USERNAME", ""))
    initial_admin_password: str = field(default_factory=lambda: os.getenv("VTW_ADMIN_PASSWORD", ""))

    # MQTT
    mqtt_enabled: bool = field(default_factory=lambda: os.getenv("VTW_MQTT_ENABLED", "true").lower() == "true")
    mqtt_embedded: bool = field(default_factory=lambda: os.getenv("VTW_MQTT_EMBEDDED", "true").lower() == "true")
    mqtt_bind_host: str = field(default_factory=lambda: os.getenv("VTW_MQTT_BIND_HOST", "0.0.0.0"))
    mqtt_host: str = field(default_factory=lambda: os.getenv("VTW_MQTT_HOST", "127.0.0.1"))
    mqtt_port: int = field(default_factory=lambda: int(os.getenv("VTW_MQTT_PORT", "1883")))
    mqtt_username: str = field(default_factory=lambda: os.getenv("VTW_MQTT_CONTROLLER_USER", "vtw_controller"))
    mqtt_password: str = ""
    mqtt_credentials_file: Path = field(
        default_factory=lambda: Path(os.getenv("VTW_MQTT_CREDENTIALS_FILE", "data/mqtt_credentials.json")).resolve()
    )
    advertised_host: str = field(default_factory=lambda: os.getenv("VTW_ADVERTISED_HOST", "").strip())
    advertised_url: str = field(
        default_factory=lambda: (
            os.getenv("VTW_ADVERTISED_URL") or os.getenv("VTW_ADVERTISED_CONTROLLER_URL") or ""
        )
        .strip()
        .rstrip("/")
    )

    # Reliability & Timing
    heartbeat_timeout_seconds: int = field(default_factory=lambda: int(os.getenv("VTW_HEARTBEAT_TIMEOUT_SECONDS", "15")))
    command_timeout_seconds: int = field(default_factory=lambda: int(os.getenv("VTW_COMMAND_TIMEOUT_SECONDS", "10")))
    reconcile_grace_seconds: int = field(default_factory=lambda: int(os.getenv("VTW_RECONCILE_GRACE_SECONDS", "5")))
    cors_origins: List[str] = field(
        default_factory=lambda: [
            o.strip()
            for o in os.getenv("VTW_CORS_ORIGINS", "*").split(",")
            if o.strip()
        ]
    )

    def __post_init__(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.storage_root.mkdir(parents=True, exist_ok=True)
        self.upload_staging_dir.mkdir(parents=True, exist_ok=True)
        self.processing_runs_dir.mkdir(parents=True, exist_ok=True)

        if not self.database_url:
            env_db = os.getenv("VTW_DATABASE_URL", "")
            if env_db:
                self.database_url = env_db
            else:
                db_path = (self.data_dir / "controller.db").as_posix()
                self.database_url = f"sqlite:///{db_path}"

        if not self.allowed_storage_roots:
            raw_roots = os.getenv("VTW_ALLOWED_STORAGE_ROOTS", "")
            if raw_roots.strip():
                self.allowed_storage_roots = [Path(p.strip()).resolve() for p in raw_roots.split(",") if p.strip()]
            else:
                self.allowed_storage_roots = [self.storage_root]
            if self.storage_root not in self.allowed_storage_roots:
                self.allowed_storage_roots.insert(0, self.storage_root)

        self.jwt_secret = _load_or_create_secret(
            self.data_dir / ".jwt_secret", os.getenv("VTW_JWT_SECRET", "")
        )
        self.mqtt_password = _load_or_create_secret(
            self.data_dir / ".mqtt_controller_secret", os.getenv("VTW_MQTT_CONTROLLER_PASS", "")
        )

        self.advertised_host = self.advertised_host.strip()
        if self.advertised_host:
            if "://" in self.advertised_host or "/" in self.advertised_host or any(
                ch.isspace() for ch in self.advertised_host
            ):
                raise ValueError(
                    f"Invalid VTW_ADVERTISED_HOST '{self.advertised_host}': expected hostname or IP without scheme/path."
                )

        self.advertised_url = self.advertised_url.strip().rstrip("/")
        if self.advertised_url:
            parsed = urlsplit(self.advertised_url)
            if (
                parsed.scheme not in ("http", "https")
                or not parsed.netloc
                or not parsed.hostname
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError(
                    f"Invalid VTW_ADVERTISED_URL '{self.advertised_url}': expected http(s)://host[:port]."
                )


def get_settings() -> Settings:
    return Settings()
