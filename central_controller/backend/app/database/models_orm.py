"""SQLAlchemy ORM definitions for all persistent Controller entities."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.connection import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def ensure_utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class UTCDateTime(TypeDecorator):
    """Store timestamps as UTC and always return timezone-aware UTC datetimes."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: Optional[datetime], dialect) -> Optional[datetime]:
        if value is None:
            return None
        utc_val = ensure_utc(value)
        if dialect.name == "sqlite":
            # SQLite stores naive UTC strings; preserving this keeps legacy rows & SQL comparisons consistent.
            return utc_val.replace(tzinfo=None)
        return utc_val

    def process_result_value(self, value: Optional[datetime], dialect) -> Optional[datetime]:
        if value is None:
            return None
        if isinstance(value, str):
            value = datetime.fromisoformat(value)
        return ensure_utc(value)


class UserORM(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    role: Mapped[str] = mapped_column(String(32), default="admin", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)


class DeviceORM(Base):
    __tablename__ = "devices"

    device_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    hostname: Mapped[Optional[str]] = mapped_column(String(128))
    ip_address: Mapped[Optional[str]] = mapped_column(String(64))
    os_info: Mapped[Optional[str]] = mapped_column(String(256))
    adapter_info: Mapped[Optional[str]] = mapped_column(String(256))
    mac_address: Mapped[Optional[str]] = mapped_column(String(64))
    agent_version: Mapped[Optional[str]] = mapped_column(String(32))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    online: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="Disconnected", nullable=False)
    recording_status: Mapped[str] = mapped_column(String(32), default="Idle", nullable=False)
    last_heartbeat: Mapped[Optional[datetime]] = mapped_column(UTCDateTime())
    last_scan_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime())
    last_error: Mapped[Optional[str]] = mapped_column(Text)
    metrics_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    token_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    mqtt_username: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow, nullable=False)


class DiscoveredNetworkORM(Base):
    __tablename__ = "discovered_networks"
    __table_args__ = (UniqueConstraint("device_id", "bssid", name="uq_device_bssid"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(String(64), ForeignKey("devices.device_id", ondelete="CASCADE"), nullable=False, index=True)
    bssid: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    ssid: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    rssi_dbm: Mapped[Optional[float]] = mapped_column(Float)
    frequency_mhz: Mapped[Optional[int]] = mapped_column(Integer)
    channel: Mapped[Optional[int]] = mapped_column(Integer)
    band: Mapped[Optional[str]] = mapped_column(String(32))
    security: Mapped[Optional[str]] = mapped_column(String(64))
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)


class TransmitterMappingORM(Base):
    __tablename__ = "transmitter_mappings"
    __table_args__ = (UniqueConstraint("device_id", "bssid", name="uq_tx_device_bssid"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(String(64), ForeignKey("devices.device_id", ondelete="CASCADE"), nullable=False, index=True)
    bssid: Mapped[str] = mapped_column(String(64), nullable=False)
    ssid: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    transmitter_id: Mapped[Optional[str]] = mapped_column(String(64))
    selected: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(String(256))
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow, nullable=False)


class DataSchemaORM(Base):
    __tablename__ = "data_schemas"

    schema_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_system_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    fields_json: Mapped[str] = mapped_column(Text, nullable=False)
    output_formats_json: Mapped[str] = mapped_column(Text, default='["CSV"]', nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow, nullable=False)


class SchemaVersionORM(Base):
    __tablename__ = "schema_versions"
    __table_args__ = (UniqueConstraint("schema_id", "version", name="uq_schema_version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    schema_id: Mapped[str] = mapped_column(String(64), ForeignKey("data_schemas.schema_id", ondelete="CASCADE"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    fields_json: Mapped[str] = mapped_column(Text, nullable=False)
    output_formats_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)


class RecordingSessionORM(Base):
    __tablename__ = "recording_sessions"

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="Draft", nullable=False)
    schema_id: Mapped[str] = mapped_column(String(64), nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False)
    output_formats_json: Mapped[str] = mapped_column(Text, default='["CSV"]', nullable=False)
    selected_receivers_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    network_selections_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    recording_config_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    storage_config_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    scheduled_start_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    started_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime())
    stopped_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime())


class RecordingORM(Base):
    __tablename__ = "recordings"

    recording_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), ForeignKey("recording_sessions.session_id", ondelete="CASCADE"), nullable=False, index=True)
    device_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), default="Configuring", nullable=False)
    command_id: Mapped[Optional[str]] = mapped_column(String(64))
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False)
    measurement_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_rssi_dbm: Mapped[Optional[float]] = mapped_column(Float)
    last_reading_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime())
    error_message: Mapped[Optional[str]] = mapped_column(Text)
    local_path: Mapped[Optional[str]] = mapped_column(Text)
    started_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime())
    stopped_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime())


class RecordingStopIntentORM(Base):
    __tablename__ = "recording_stop_intents"

    recording_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    device_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    reason: Mapped[Optional[str]] = mapped_column(Text)
    requested_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    last_dispatched_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime())


class UploadORM(Base):
    __tablename__ = "uploads"

    upload_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    recording_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    device_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    filename: Mapped[str] = mapped_column(String(256), nullable=False)
    format: Mapped[str] = mapped_column(String(16), default="CSV", nullable=False)
    expected_checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    actual_checksum: Mapped[Optional[str]] = mapped_column(String(64))
    total_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    uploaded_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="Pending", nullable=False)
    destination_path: Mapped[Optional[str]] = mapped_column(Text)
    error_message: Mapped[Optional[str]] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    completed_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime())


class CommandORM(Base):
    __tablename__ = "commands"

    command_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    device_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    session_id: Mapped[Optional[str]] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text)
    sent_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    acked_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime())
    timeout_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime())


class AuditLogORM(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    target_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target_id: Mapped[Optional[str]] = mapped_column(String(128))
    details_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    ip_address: Mapped[Optional[str]] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False, index=True)


class AppSettingORM(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow, nullable=False)


class ProcessingConfigORM(Base):
    __tablename__ = "processing_configs"

    config_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    pipeline_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    experiment_id: Mapped[Optional[str]] = mapped_column(String(128), index=True)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    config_json: Mapped[str] = mapped_column(Text, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_by: Mapped[str] = mapped_column(String(64), default="admin", nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow, nullable=False)


class ProcessingRunORM(Base):
    __tablename__ = "processing_runs"

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    experiment_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    experiment_label: Mapped[str] = mapped_column(String(256), default="", nullable=False)
    pipeline_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    pipeline_version: Mapped[str] = mapped_column(String(32), default="1.0", nullable=False)
    config_id: Mapped[Optional[str]] = mapped_column(String(64))
    config_snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    input_files_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    ground_truth_path: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), default="Pending", nullable=False, index=True)
    current_stage: Mapped[Optional[str]] = mapped_column(String(64))
    total_stages: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completed_stages: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text)
    output_dir: Mapped[str] = mapped_column(Text, default="", nullable=False)
    summary_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    started_by: Mapped[str] = mapped_column(String(64), default="admin", nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False, index=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime())
    finished_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime())
    duration_seconds: Mapped[Optional[float]] = mapped_column(Float)


class ProcessingStageResultORM(Base):
    __tablename__ = "processing_stage_results"
    __table_args__ = (UniqueConstraint("run_id", "stage_id", name="uq_run_stage"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("processing_runs.run_id", ondelete="CASCADE"), nullable=False, index=True
    )
    stage_order: Mapped[int] = mapped_column(Integer, nullable=False)
    stage_id: Mapped[str] = mapped_column(String(64), nullable=False)
    stage_name: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="Pending", nullable=False)
    reason: Mapped[str] = mapped_column(Text, default="", nullable=False)
    started_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime())
    finished_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime())
    duration_seconds: Mapped[Optional[float]] = mapped_column(Float)
    metrics_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    artifacts_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)


class RoomProfileORM(Base):
    __tablename__ = "room_profiles"

    profile_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    room_length: Mapped[float] = mapped_column(Float, nullable=False)
    room_width: Mapped[float] = mapped_column(Float, nullable=False)
    cell_size: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    devices_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    presets_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_by: Mapped[str] = mapped_column(String(64), default="admin", nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow, nullable=False)
