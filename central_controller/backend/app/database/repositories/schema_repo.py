"""Data schema and immutable version repository."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models_orm import DataSchemaORM, SchemaVersionORM


class SchemaRepository:
    def list_all(self, db: Session) -> List[DataSchemaORM]:
        return list(db.scalars(select(DataSchemaORM).order_by(DataSchemaORM.is_system_default.desc(), DataSchemaORM.name)).all())

    def get(self, db: Session, schema_id: str) -> Optional[DataSchemaORM]:
        return db.get(DataSchemaORM, schema_id)

    def get_by_name(self, db: Session, name: str) -> Optional[DataSchemaORM]:
        return db.scalar(select(DataSchemaORM).where(DataSchemaORM.name == name))

    def get_version(self, db: Session, schema_id: str, version: int) -> Optional[SchemaVersionORM]:
        stmt = select(SchemaVersionORM).where(
            SchemaVersionORM.schema_id == schema_id,
            SchemaVersionORM.version == version,
        )
        return db.scalar(stmt)

    def list_versions(self, db: Session, schema_id: str) -> List[SchemaVersionORM]:
        stmt = (
            select(SchemaVersionORM)
            .where(SchemaVersionORM.schema_id == schema_id)
            .order_by(SchemaVersionORM.version.desc())
        )
        return list(db.scalars(stmt).all())

    def create(
        self,
        db: Session,
        schema_id: str,
        name: str,
        description: str,
        fields_json: str,
        output_formats_json: str,
        is_system_default: bool = False,
    ) -> DataSchemaORM:
        now = datetime.now(timezone.utc)
        schema = DataSchemaORM(
            schema_id=schema_id,
            name=name,
            description=description,
            version=1,
            is_system_default=is_system_default,
            fields_json=fields_json,
            output_formats_json=output_formats_json,
            created_at=now,
            updated_at=now,
        )
        db.add(schema)
        db.flush()
        self._snapshot_version(db, schema)
        return schema

    def update(
        self,
        db: Session,
        schema: DataSchemaORM,
        name: str,
        description: str,
        fields_json: str,
        output_formats_json: str,
    ) -> DataSchemaORM:
        schema.name = name
        schema.description = description
        schema.version += 1
        schema.fields_json = fields_json
        schema.output_formats_json = output_formats_json
        schema.updated_at = datetime.now(timezone.utc)
        db.flush()
        self._snapshot_version(db, schema)
        return schema

    def _snapshot_version(self, db: Session, schema: DataSchemaORM) -> None:
        snap = SchemaVersionORM(
            schema_id=schema.schema_id,
            version=schema.version,
            name=schema.name,
            fields_json=schema.fields_json,
            output_formats_json=schema.output_formats_json,
        )
        db.add(snap)
        db.flush()

    def delete(self, db: Session, schema: DataSchemaORM) -> None:
        db.delete(schema)
        db.flush()
