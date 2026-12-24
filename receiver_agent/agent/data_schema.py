"""Dynamic data schema parser and structural validator on the Receiver Agent."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

SUPPORTED_TYPES = {"String", "Integer", "Float", "Boolean", "Date", "DateTime", "UUID", "JSON"}
SUPPORTED_FORMATS = {"CSV", "JSON", "JSONL"}


@dataclass
class SchemaField:
    name: str
    label: str
    data_type: str
    required: bool = True
    default_value: Any = None
    description: str = ""
    format: Optional[str] = None
    constraints: Dict[str, Any] = field(default_factory=dict)
    source_type: str = "custom"
    source_key: Optional[str] = None
    is_mandatory: bool = False


@dataclass
class DataSchema:
    schema_id: str
    version: int
    name: str
    fields: List[SchemaField]
    output_formats: List[str]

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "DataSchema":
        if not isinstance(raw, dict):
            raise ValueError("Schema payload must be a JSON object")
        schema_id = str(raw.get("schema_id") or "").strip()
        if not schema_id:
            raise ValueError("Schema is missing 'schema_id'")
        version = int(raw.get("version") or 0)
        if version < 1:
            raise ValueError("Schema 'version' must be >= 1")
        name = str(raw.get("name") or schema_id)
        raw_fields = raw.get("fields")
        if not isinstance(raw_fields, list) or not raw_fields:
            raise ValueError("Schema must include a non-empty 'fields' list")

        fields: List[SchemaField] = []
        seen_names = set()
        for f in raw_fields:
            fname = str(f.get("name") or "").strip()
            if not fname:
                raise ValueError("Schema field missing 'name'")
            if fname in seen_names:
                raise ValueError(f"Duplicate schema field name: '{fname}'")
            seen_names.add(fname)
            dtype = str(f.get("data_type") or "")
            if dtype not in SUPPORTED_TYPES:
                raise ValueError(f"Unsupported field data_type '{dtype}' on field '{fname}'")
            fields.append(
                SchemaField(
                    name=fname,
                    label=str(f.get("label") or fname),
                    data_type=dtype,
                    required=bool(f.get("required", True)),
                    default_value=f.get("default_value"),
                    description=str(f.get("description") or ""),
                    format=f.get("format"),
                    constraints=dict(f.get("constraints") or {}),
                    source_type=str(f.get("source_type") or "custom"),
                    source_key=f.get("source_key"),
                    is_mandatory=bool(f.get("is_mandatory", False)),
                )
            )

        formats = [str(fmt).upper() for fmt in (raw.get("output_formats") or ["CSV"])]
        for fmt in formats:
            if fmt not in SUPPORTED_FORMATS:
                raise ValueError(f"Unsupported output format '{fmt}'")

        return cls(
            schema_id=schema_id,
            version=version,
            name=name,
            fields=fields,
            output_formats=formats,
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_id": self.schema_id,
            "version": self.version,
            "name": self.name,
            "output_formats": self.output_formats,
            "fields": [
                {
                    "name": f.name,
                    "label": f.label,
                    "data_type": f.data_type,
                    "required": f.required,
                    "default_value": f.default_value,
                    "description": f.description,
                    "format": f.format,
                    "constraints": f.constraints,
                    "source_type": f.source_type,
                    "source_key": f.source_key,
                    "is_mandatory": f.is_mandatory,
                }
                for f in self.fields
            ],
        }
