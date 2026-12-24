"""Dynamic RSSI data schema models."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator


class FieldDataType(str, Enum):
    STRING = "String"
    INTEGER = "Integer"
    FLOAT = "Float"
    BOOLEAN = "Boolean"
    DATE = "Date"
    DATETIME = "DateTime"
    UUID = "UUID"
    JSON = "JSON"


class FieldSourceType(str, Enum):
    SYSTEM = "system"
    WIFI = "wifi"
    SESSION = "session"
    CUSTOM = "custom"


class OutputFormat(str, Enum):
    CSV = "CSV"
    JSON = "JSON"
    JSONL = "JSONL"


class SchemaFieldDefinition(BaseModel):
    name: str = Field(..., min_length=1, max_length=64, pattern=r"^[a-zA-Z_][a-zA-Z0-9_]*$")
    label: str = Field(..., min_length=1, max_length=100)
    data_type: FieldDataType
    required: bool = True
    default_value: Optional[Any] = None
    description: str = ""
    format: Optional[str] = None
    constraints: Dict[str, Any] = Field(default_factory=dict)
    source_type: FieldSourceType = FieldSourceType.CUSTOM
    source_key: Optional[str] = None
    is_mandatory: bool = False


class DataSchemaCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    description: str = ""
    fields: List[SchemaFieldDefinition] = Field(..., min_length=1)
    output_formats: List[OutputFormat] = Field(default_factory=lambda: [OutputFormat.CSV])

    @field_validator("fields")
    @classmethod
    def check_unique_names(cls, v: List[SchemaFieldDefinition]) -> List[SchemaFieldDefinition]:
        names = [f.name for f in v]
        if len(names) != len(set(names)):
            raise ValueError("Field names within a schema must be unique")
        return v

    @field_validator("output_formats")
    @classmethod
    def check_formats(cls, v: List[OutputFormat]) -> List[OutputFormat]:
        if not v:
            raise ValueError("At least one output format must be selected")
        # preserve order, deduplicate
        seen = []
        for item in v:
            if item not in seen:
                seen.append(item)
        return seen


class DataSchemaUpdate(DataSchemaCreate):
    pass


class DataSchemaResponse(BaseModel):
    schema_id: str
    name: str
    description: str
    version: int
    is_system_default: bool
    fields: List[SchemaFieldDefinition]
    output_formats: List[OutputFormat]
    created_at: datetime
    updated_at: datetime


class SchemaPreviewResponse(BaseModel):
    valid: bool
    errors: List[str] = Field(default_factory=list)
    sample_csv: str = ""
    sample_json: List[Dict[str, Any]] = Field(default_factory=list)
    sample_jsonl: str = ""
