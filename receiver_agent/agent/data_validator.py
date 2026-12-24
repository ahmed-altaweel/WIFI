"""Data validation, type normalization, duplicate detection, and record shaping according to DataSchema."""

from __future__ import annotations

import json
import re
import uuid
from collections import OrderedDict
from datetime import date, datetime, timezone, tzinfo
from typing import Any, Dict, Optional, Set, Tuple

from agent.data_schema import DataSchema, SchemaField


class DataValidator:
    """Shapes raw Wi-Fi + session context into schema-compliant ordered records."""

    def __init__(self, schema: DataSchema, target_tz: Optional[tzinfo] = None):
        self.schema = schema
        self.target_tz = target_tz
        self._seen_keys: Set[Tuple[str, str]] = set()

    def reset_deduplication(self) -> None:
        self._seen_keys.clear()

    def is_duplicate(self, scan_id: str, bssid: str) -> bool:
        key = (scan_id, bssid.lower())
        if key in self._seen_keys:
            return True
        self._seen_keys.add(key)
        # Keep memory bounded over long recordings (only recent scan IDs matter)
        if len(self._seen_keys) > 10_000:
            self._seen_keys.clear()
        return False

    def build_record(self, measurement: Dict[str, Any], session_context: Dict[str, Any]) -> OrderedDict[str, Any]:
        merged = dict(session_context)
        merged.update(measurement)

        is_missing_reading = str(merged.get("status") or "").upper() == "MISSING"
        record: OrderedDict[str, Any] = OrderedDict()

        for fld in self.schema.fields:
            raw_val = self._extract_value(fld, merged)
            if raw_val is None or raw_val == "":
                if fld.default_value is not None:
                    raw_val = fld.default_value
                elif fld.required and not (is_missing_reading and fld.source_key in ("rssi_dbm", "frequency_mhz", "channel")):
                    raise ValueError(f"Missing required field '{fld.name}'")
                else:
                    record[fld.name] = None
                    continue

            coerced = self._coerce_and_validate(fld, raw_val, target_tz=self.target_tz)
            record[fld.name] = coerced

        return record

    @staticmethod
    def _extract_value(fld: SchemaField, context: Dict[str, Any]) -> Any:
        if fld.source_key and fld.source_key in context:
            return context[fld.source_key]
        if fld.name in context:
            return context[fld.name]
        low = fld.name.lower()
        if low in context:
            return context[low]
        return fld.default_value

    @staticmethod
    def _coerce_and_validate(
        fld: SchemaField,
        value: Any,
        target_tz: Optional[tzinfo] = None,
    ) -> Any:
        dtype = fld.data_type
        if dtype == "String":
            val = str(value)
            if fld.format == "upper":
                val = val.upper()
            elif fld.format == "lower":
                val = val.lower()
            DataValidator._validate_constraints(fld, val)
            return val

        if dtype == "Integer":
            val = int(round(float(value)))
            DataValidator._validate_constraints(fld, val)
            return val

        if dtype == "Float":
            val = float(value)
            if fld.format and fld.format.startswith("%.") and fld.format.endswith("f"):
                decimals = int(fld.format[2:-1])
                val = round(val, decimals)
            DataValidator._validate_constraints(fld, val)
            return val

        if dtype == "Boolean":
            if isinstance(value, bool):
                return value
            s = str(value).strip().lower()
            if s in ("true", "1", "yes"):
                return True
            if s in ("false", "0", "no"):
                return False
            raise ValueError(f"Invalid Boolean value '{value}' for field '{fld.name}'")

        if dtype == "DateTime":
            dt = _normalize_datetime(value, target_tz=target_tz)
            if fld.format == "iso8601":
                return dt.isoformat(timespec="seconds")
            return dt.isoformat(timespec="milliseconds")

        if dtype == "Date":
            if isinstance(value, datetime):
                return _normalize_datetime(value, target_tz=target_tz).date().isoformat()
            if isinstance(value, date):
                return value.isoformat()
            raw_str = str(value).strip()
            if "T" in raw_str or " " in raw_str or ":" in raw_str:
                return _normalize_datetime(raw_str, target_tz=target_tz).date().isoformat()
            return date.fromisoformat(raw_str).isoformat()

        if dtype == "UUID":
            s = str(value).strip()
            try:
                return str(uuid.UUID(s))
            except ValueError:
                return s

        if dtype == "JSON":
            if isinstance(value, (dict, list)):
                return value
            return json.loads(str(value))

        return value

    @staticmethod
    def _validate_constraints(fld: SchemaField, value: Any) -> None:
        c = fld.constraints or {}
        if not c:
            return
        if isinstance(value, (int, float)):
            if "min" in c and c["min"] is not None and value < float(c["min"]):
                raise ValueError(f"Field '{fld.name}' value {value} < min {c['min']}")
            if "max" in c and c["max"] is not None and value > float(c["max"]):
                raise ValueError(f"Field '{fld.name}' value {value} > max {c['max']}")
        if isinstance(value, str):
            if "min_length" in c and c["min_length"] is not None and len(value) < int(c["min_length"]):
                raise ValueError(f"Field '{fld.name}' length < {c['min_length']}")
            if "max_length" in c and c["max_length"] is not None and len(value) > int(c["max_length"]):
                raise ValueError(f"Field '{fld.name}' length > {c['max_length']}")
            if "pattern" in c and c["pattern"]:
                if not re.match(str(c["pattern"]), value):
                    raise ValueError(f"Field '{fld.name}' failed pattern '{c['pattern']}'")
            if "enum" in c and c["enum"]:
                if value not in c["enum"]:
                    raise ValueError(f"Field '{fld.name}' value '{value}' not in allowed enum")


def _normalize_datetime(value: Any, target_tz: Optional[tzinfo] = None) -> datetime:
    if isinstance(value, datetime):
        dt = value
    else:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if target_tz is not None:
        if dt.tzinfo is None:
            return dt.replace(tzinfo=target_tz)
        return dt.astimezone(target_tz)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt
