"""Dynamic RSSI Data Schema Management, Validation, Versioning, and Sample Preview Service."""

from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.database.connection import DatabaseManager
from app.database.models_orm import DataSchemaORM
from app.database.repositories.schema_repo import SchemaRepository
from app.database.repositories.session_repo import SessionRepository
from app.models.data_schema import (
    DataSchemaCreate,
    DataSchemaResponse,
    DataSchemaUpdate,
    FieldDataType,
    FieldSourceType,
    OutputFormat,
    SchemaFieldDefinition,
    SchemaPreviewResponse,
)

DEFAULT_FULL_SCHEMA_ID = "vtw-default-rssi-v1"
LEGACY_VTW_SCHEMA_ID = "vtw-legacy-v1_2_0"


def _default_rssi_fields() -> List[SchemaFieldDefinition]:
    return [
        SchemaFieldDefinition(
            name="Timestamp",
            label="Timestamp",
            data_type=FieldDataType.DATETIME,
            required=True,
            description="Measurement timestamp (ISO-8601)",
            format="iso8601_ms",
            source_type=FieldSourceType.SYSTEM,
            source_key="timestamp",
            is_mandatory=True,
        ),
        SchemaFieldDefinition(
            name="Session_ID",
            label="Session ID",
            data_type=FieldDataType.UUID,
            required=True,
            description="Recording session identifier",
            source_type=FieldSourceType.SESSION,
            source_key="session_id",
            is_mandatory=True,
        ),
        SchemaFieldDefinition(
            name="Recording_ID",
            label="Recording ID",
            data_type=FieldDataType.UUID,
            required=True,
            description="Recording instance identifier",
            source_type=FieldSourceType.SESSION,
            source_key="recording_id",
            is_mandatory=True,
        ),
        SchemaFieldDefinition(
            name="Receiver_ID",
            label="Receiver ID",
            data_type=FieldDataType.STRING,
            required=True,
            description="RX device identifier",
            source_type=FieldSourceType.SESSION,
            source_key="receiver_id",
            is_mandatory=True,
        ),
        SchemaFieldDefinition(
            name="Transmitter_ID",
            label="Transmitter ID",
            data_type=FieldDataType.STRING,
            required=False,
            default_value="",
            description="Configured TX device identifier (e.g. TX1)",
            source_type=FieldSourceType.SESSION,
            source_key="transmitter_id",
            is_mandatory=False,
        ),
        SchemaFieldDefinition(
            name="SSID",
            label="SSID",
            data_type=FieldDataType.STRING,
            required=False,
            default_value="",
            description="Wi-Fi network name",
            source_type=FieldSourceType.WIFI,
            source_key="ssid",
            is_mandatory=False,
        ),
        SchemaFieldDefinition(
            name="BSSID",
            label="BSSID",
            data_type=FieldDataType.STRING,
            required=True,
            description="Access point MAC identifier",
            source_type=FieldSourceType.WIFI,
            source_key="bssid",
            is_mandatory=True,
        ),
        SchemaFieldDefinition(
            name="RSSI_dBm",
            label="RSSI (dBm)",
            data_type=FieldDataType.FLOAT,
            required=False,
            description="Received signal strength in dBm (null when network temporarily missing)",
            constraints={"min": -120, "max": 0},
            source_type=FieldSourceType.WIFI,
            source_key="rssi_dbm",
            is_mandatory=True,
        ),
        SchemaFieldDefinition(
            name="Frequency_MHz",
            label="Frequency (MHz)",
            data_type=FieldDataType.INTEGER,
            required=False,
            description="Operating frequency in MHz",
            source_type=FieldSourceType.WIFI,
            source_key="frequency_mhz",
            is_mandatory=False,
        ),
        SchemaFieldDefinition(
            name="Channel",
            label="Channel",
            data_type=FieldDataType.INTEGER,
            required=False,
            description="Wi-Fi channel number",
            source_type=FieldSourceType.WIFI,
            source_key="channel",
            is_mandatory=False,
        ),
        SchemaFieldDefinition(
            name="Scan_ID",
            label="Scan ID",
            data_type=FieldDataType.UUID,
            required=True,
            description="Scan operation identifier",
            source_type=FieldSourceType.SYSTEM,
            source_key="scan_id",
            is_mandatory=False,
        ),
        SchemaFieldDefinition(
            name="Sequence_Number",
            label="Sequence Number",
            data_type=FieldDataType.INTEGER,
            required=True,
            description="Measurement sequence number",
            constraints={"min": 1},
            source_type=FieldSourceType.SYSTEM,
            source_key="sequence_number",
            is_mandatory=False,
        ),
        SchemaFieldDefinition(
            name="Adapter_ID",
            label="Adapter ID",
            data_type=FieldDataType.STRING,
            required=False,
            description="Local Wi-Fi adapter name/identifier",
            source_type=FieldSourceType.SYSTEM,
            source_key="adapter_id",
            is_mandatory=False,
        ),
        SchemaFieldDefinition(
            name="Status",
            label="Status",
            data_type=FieldDataType.STRING,
            required=True,
            default_value="OK",
            description="Measurement status (OK or MISSING)",
            source_type=FieldSourceType.SYSTEM,
            source_key="status",
            is_mandatory=False,
        ),
    ]


def _legacy_vtw_fields() -> List[SchemaFieldDefinition]:
    return [
        SchemaFieldDefinition(
            name="Timestamp",
            label="Timestamp",
            data_type=FieldDataType.DATETIME,
            required=True,
            description="Measurement timestamp (compatible with wifi_rssi_logger.py)",
            format="iso8601_ms",
            source_type=FieldSourceType.SYSTEM,
            source_key="timestamp",
            is_mandatory=True,
        ),
        SchemaFieldDefinition(
            name="SSID",
            label="SSID",
            data_type=FieldDataType.STRING,
            required=False,
            default_value="",
            description="Wi-Fi network name",
            source_type=FieldSourceType.WIFI,
            source_key="ssid",
            is_mandatory=False,
        ),
        SchemaFieldDefinition(
            name="BSSID",
            label="BSSID",
            data_type=FieldDataType.STRING,
            required=True,
            description="Access point BSSID",
            source_type=FieldSourceType.WIFI,
            source_key="bssid",
            is_mandatory=True,
        ),
        SchemaFieldDefinition(
            name="RSSI_dBm",
            label="RSSI (dBm)",
            data_type=FieldDataType.FLOAT,
            required=False,
            description="Received signal strength in dBm",
            source_type=FieldSourceType.WIFI,
            source_key="rssi_dbm",
            is_mandatory=True,
        ),
        SchemaFieldDefinition(
            name="Frequency_MHz",
            label="Frequency (MHz)",
            data_type=FieldDataType.INTEGER,
            required=False,
            description="Operating frequency",
            source_type=FieldSourceType.WIFI,
            source_key="frequency_mhz",
            is_mandatory=False,
        ),
    ]


class SchemaManager:
    def __init__(self, db_manager: DatabaseManager):
        self.db_manager = db_manager
        self.repo = SchemaRepository()
        self.session_repo = SessionRepository()

    def seed_defaults(self) -> None:
        with self.db_manager.session() as db:
            if not self.repo.get(db, DEFAULT_FULL_SCHEMA_ID):
                fields = [f.model_dump(mode="json") for f in _default_rssi_fields()]
                self.repo.create(
                    db,
                    schema_id=DEFAULT_FULL_SCHEMA_ID,
                    name="Vision Through WiFi - Default RSSI Schema",
                    description="Standard distributed RSSI acquisition schema with session, transmitter, and quality metadata.",
                    fields_json=json.dumps(fields),
                    output_formats_json=json.dumps(["CSV"]),
                    is_system_default=True,
                )
            if not self.repo.get(db, LEGACY_VTW_SCHEMA_ID):
                legacy_fields = [f.model_dump(mode="json") for f in _legacy_vtw_fields()]
                self.repo.create(
                    db,
                    schema_id=LEGACY_VTW_SCHEMA_ID,
                    name="Vision Through WiFi - Legacy v1.2.0 Schema",
                    description="5-column schema compatible with legacy wifi_rssi_logger.py CSV files.",
                    fields_json=json.dumps(legacy_fields),
                    output_formats_json=json.dumps(["CSV"]),
                    is_system_default=True,
                )

    @staticmethod
    def _to_response(orm: DataSchemaORM) -> DataSchemaResponse:
        fields = [SchemaFieldDefinition(**f) for f in json.loads(orm.fields_json)]
        formats = [OutputFormat(fmt) for fmt in json.loads(orm.output_formats_json)]
        return DataSchemaResponse(
            schema_id=orm.schema_id,
            name=orm.name,
            description=orm.description,
            version=orm.version,
            is_system_default=orm.is_system_default,
            fields=fields,
            output_formats=formats,
            created_at=orm.created_at,
            updated_at=orm.updated_at,
        )

    def list_schemas(self) -> List[DataSchemaResponse]:
        with self.db_manager.session() as db:
            return [self._to_response(row) for row in self.repo.list_all(db)]

    def get_schema(self, schema_id: str) -> Optional[DataSchemaResponse]:
        with self.db_manager.session() as db:
            row = self.repo.get(db, schema_id)
            return self._to_response(row) if row else None

    def get_schema_version_snapshot(self, schema_id: str, version: int) -> Optional[Dict[str, Any]]:
        with self.db_manager.session() as db:
            snap = self.repo.get_version(db, schema_id, version)
            if not snap:
                return None
            return {
                "schema_id": snap.schema_id,
                "version": snap.version,
                "name": snap.name,
                "fields": json.loads(snap.fields_json),
                "output_formats": json.loads(snap.output_formats_json),
                "created_at": snap.created_at.isoformat(),
            }

    def list_schema_versions(self, schema_id: str) -> List[Dict[str, Any]]:
        with self.db_manager.session() as db:
            snaps = self.repo.list_versions(db, schema_id)
            return [
                {
                    "schema_id": s.schema_id,
                    "version": s.version,
                    "name": s.name,
                    "fields": json.loads(s.fields_json),
                    "output_formats": json.loads(s.output_formats_json),
                    "created_at": s.created_at.isoformat(),
                }
                for s in snaps
            ]

    def validate_schema_definition(
        self,
        payload: DataSchemaCreate,
        existing_schema: Optional[DataSchemaORM] = None,
    ) -> List[str]:
        errors: List[str] = []
        if not payload.fields:
            errors.append("Schema must define at least one field.")
        if not payload.output_formats:
            errors.append("Schema must select at least one output format.")

        # Protect mandatory fields from being removed when editing an existing schema
        if existing_schema is not None:
            existing_fields = [SchemaFieldDefinition(**f) for f in json.loads(existing_schema.fields_json)]
            mandatory_names = {f.name for f in existing_fields if f.is_mandatory}
            new_names = {f.name for f in payload.fields}
            missing_mandatory = sorted(mandatory_names - new_names)
            if missing_mandatory:
                errors.append(
                    f"Cannot remove mandatory system fields: {', '.join(missing_mandatory)}"
                )

        # Ensure core acquisition integrity fields exist
        field_names = {f.name for f in payload.fields}
        source_keys = {f.source_key for f in payload.fields if f.source_key}
        if "Timestamp" not in field_names and "timestamp" not in source_keys:
            errors.append("Schema must include a Timestamp field (source_key='timestamp').")
        if "BSSID" not in field_names and "bssid" not in source_keys:
            errors.append("Schema must include a BSSID field (source_key='bssid').")
        if "RSSI_dBm" not in field_names and "rssi_dbm" not in source_keys:
            errors.append("Schema must include an RSSI_dBm field (source_key='rssi_dbm').")

        for fld in payload.fields:
            if fld.constraints:
                mn = fld.constraints.get("min")
                mx = fld.constraints.get("max")
                if mn is not None and mx is not None and float(mn) > float(mx):
                    errors.append(f"Field '{fld.name}' has min constraint > max constraint.")
        return errors

    def create_schema(self, payload: DataSchemaCreate) -> DataSchemaResponse:
        errors = self.validate_schema_definition(payload)
        if errors:
            raise ValueError("; ".join(errors))
        with self.db_manager.session() as db:
            if self.repo.get_by_name(db, payload.name):
                raise ValueError(f"Schema named '{payload.name}' already exists.")
            schema_id = f"schema-{uuid.uuid4().hex[:12]}"
            row = self.repo.create(
                db,
                schema_id=schema_id,
                name=payload.name,
                description=payload.description,
                fields_json=json.dumps([f.model_dump(mode="json") for f in payload.fields]),
                output_formats_json=json.dumps([f.value for f in payload.output_formats]),
                is_system_default=False,
            )
            return self._to_response(row)

    def update_schema(self, schema_id: str, payload: DataSchemaUpdate) -> DataSchemaResponse:
        with self.db_manager.session() as db:
            row = self.repo.get(db, schema_id)
            if not row:
                raise KeyError(f"Schema '{schema_id}' not found")
            errors = self.validate_schema_definition(payload, existing_schema=row)
            if errors:
                raise ValueError("; ".join(errors))
            other = self.repo.get_by_name(db, payload.name)
            if other and other.schema_id != schema_id:
                raise ValueError(f"Another schema named '{payload.name}' already exists.")
            updated = self.repo.update(
                db,
                row,
                name=payload.name,
                description=payload.description,
                fields_json=json.dumps([f.model_dump(mode="json") for f in payload.fields]),
                output_formats_json=json.dumps([f.value for f in payload.output_formats]),
            )
            return self._to_response(updated)

    def duplicate_schema(self, schema_id: str, new_name: Optional[str] = None) -> DataSchemaResponse:
        with self.db_manager.session() as db:
            row = self.repo.get(db, schema_id)
            if not row:
                raise KeyError(f"Schema '{schema_id}' not found")
            base_name = new_name or f"{row.name} (Copy)"
            candidate = base_name
            suffix = 2
            while self.repo.get_by_name(db, candidate):
                candidate = f"{base_name} {suffix}"
                suffix += 1
            new_id = f"schema-{uuid.uuid4().hex[:12]}"
            dup = self.repo.create(
                db,
                schema_id=new_id,
                name=candidate,
                description=row.description,
                fields_json=row.fields_json,
                output_formats_json=row.output_formats_json,
                is_system_default=False,
            )
            return self._to_response(dup)

    def delete_schema(self, schema_id: str) -> None:
        with self.db_manager.session() as db:
            row = self.repo.get(db, schema_id)
            if not row:
                raise KeyError(f"Schema '{schema_id}' not found")
            if row.is_system_default:
                raise ValueError("System default schemas cannot be deleted.")
            if self.session_repo.count_sessions_using_schema(db, schema_id) > 0:
                raise ValueError("Schema is referenced by existing recording sessions and cannot be deleted.")
            self.repo.delete(db, row)

    def preview_schema(self, payload: DataSchemaCreate) -> SchemaPreviewResponse:
        errors = self.validate_schema_definition(payload)
        now_iso = datetime.now().astimezone().isoformat(timespec="milliseconds")
        sample_context = {
            "timestamp": now_iso,
            "session_id": "sess-019a4f12",
            "recording_id": "rec-78b31d09",
            "receiver_id": "rx-01",
            "transmitter_id": "TX1",
            "ssid": "Lab_AP_TX1",
            "bssid": "aa:bb:cc:dd:ee:01",
            "rssi_dbm": -42.0,
            "frequency_mhz": 2437,
            "channel": 6,
            "band": "2.4 GHz",
            "security": "WPA2-PSK",
            "scan_id": "scan-0001",
            "sequence_number": 1,
            "adapter_id": "wlan0",
            "status": "OK",
        }
        sample_row: Dict[str, Any] = {}
        for fld in payload.fields:
            val = None
            if fld.source_key and fld.source_key in sample_context:
                val = sample_context[fld.source_key]
            elif fld.default_value is not None:
                val = fld.default_value
            else:
                val = _sample_value_for_type(fld.data_type, fld.name)
            sample_row[fld.name] = val

        sample_row_2 = dict(sample_row)
        for fld in payload.fields:
            if fld.source_key == "transmitter_id":
                sample_row_2[fld.name] = "TX2"
            elif fld.source_key == "bssid":
                sample_row_2[fld.name] = "aa:bb:cc:dd:ee:02"
            elif fld.source_key == "ssid":
                sample_row_2[fld.name] = "Lab_AP_TX2"
            elif fld.source_key == "rssi_dbm":
                sample_row_2[fld.name] = -61.5
            elif fld.source_key == "sequence_number":
                sample_row_2[fld.name] = 2

        rows = [sample_row, sample_row_2]
        csv_buf = io.StringIO()
        headers = [f.name for f in payload.fields]
        writer = csv.DictWriter(csv_buf, fieldnames=headers)
        writer.writeheader()
        for r in rows:
            writer.writerow({k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in r.items()})

        jsonl_str = "\n".join(json.dumps(r) for r in rows)
        return SchemaPreviewResponse(
            valid=len(errors) == 0,
            errors=errors,
            sample_csv=csv_buf.getvalue(),
            sample_json=rows,
            sample_jsonl=jsonl_str,
        )


def _sample_value_for_type(data_type: FieldDataType, name: str) -> Any:
    if data_type == FieldDataType.STRING:
        return f"sample_{name.lower()}"
    if data_type == FieldDataType.INTEGER:
        return 1
    if data_type == FieldDataType.FLOAT:
        return 0.0
    if data_type == FieldDataType.BOOLEAN:
        return True
    if data_type == FieldDataType.DATE:
        return datetime.now().astimezone().date().isoformat()
    if data_type == FieldDataType.DATETIME:
        return datetime.now().astimezone().isoformat(timespec="milliseconds")
    if data_type == FieldDataType.UUID:
        return str(uuid.uuid4())
    if data_type == FieldDataType.JSON:
        return {"note": "sample"}
    return ""
