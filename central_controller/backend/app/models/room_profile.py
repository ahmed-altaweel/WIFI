"""Pydantic schemas and strict geometry validators for reusable Room Profiles."""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator


def validate_finite_float(value: Any, label: str, *, min_val: Optional[float] = None, max_val: Optional[float] = None, exclusive_min: bool = False) -> float:
    if isinstance(value, bool):
        raise ValueError(f"يجب أن تكون قيمة '{label}' رقمية صالحة.")
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"يجب أن تكون قيمة '{label}' رقمية صالحة.") from exc
    if not math.isfinite(num):
        raise ValueError(f"يجب أن تكون قيمة '{label}' عدداً محدوداً (ليست NaN أو Infinity).")
    if min_val is not None:
        if exclusive_min and num <= min_val:
            raise ValueError(f"يجب أن تكون قيمة '{label}' أكبر من {min_val}.")
        if not exclusive_min and num < min_val:
            raise ValueError(f"يجب أن تكون قيمة '{label}' أكبر من أو تساوي {min_val}.")
    if max_val is not None and num > max_val:
        raise ValueError(f"يجب أن تكون قيمة '{label}' أقل من أو تساوي {max_val}.")
    return num


def validate_room_devices(
    devices: Any,
    room_length: float,
    room_width: float,
) -> Dict[str, List[float]]:
    if devices is None:
        return {}
    if not isinstance(devices, dict):
        raise ValueError("يجب أن تكون إحداثيات الأجهزة قاموساً (JSON object) بصيغة {اسم_الجهاز: [x, y]}.")
    clean: Dict[str, List[float]] = {}
    for raw_name, coords in devices.items():
        name = str(raw_name or "").strip()
        if not name:
            raise ValueError("يوجد اسم جهاز فارغ في قائمة الأجهزة.")
        if len(name) > 64:
            raise ValueError(f"اسم الجهاز '{name}' طويل جداً (الحد الأقصى 64 حرفاً).")
        if not isinstance(coords, (list, tuple)) or len(coords) != 2:
            raise ValueError(f"إحداثيات الجهاز '{name}' يجب أن تكون زوجاً [x, y].")
        x = validate_finite_float(coords[0], f"{name}.x")
        y = validate_finite_float(coords[1], f"{name}.y")
        if not (0.0 <= x <= room_length) or not (0.0 <= y <= room_width):
            raise ValueError(
                f"إحداثيات الجهاز '{name}' ({x}, {y}) خارج حدود الغرفة [0..{room_length}] × [0..{room_width}]."
            )
        clean[name] = [x, y]
    return clean


def _ensure_finite_nested(value: Any, path: str) -> Any:
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, (int, float)):
        if not math.isfinite(float(value)):
            raise ValueError(f"المعامل '{path}' يحتوي على قيمة غير محدودة (NaN/Infinity).")
        return value
    if isinstance(value, list):
        return [_ensure_finite_nested(item, f"{path}[{idx}]") for idx, item in enumerate(value)]
    if isinstance(value, dict):
        return {str(k): _ensure_finite_nested(v, f"{path}.{k}") for k, v in value.items()}
    raise ValueError(f"نوع قيمة غير مدعوم للمعامل '{path}'.")


def validate_room_presets(
    presets: Any,
    room_length: float,
    room_width: float,
) -> Dict[str, Any]:
    if presets is None:
        return {}
    if not isinstance(presets, dict):
        raise ValueError("يجب أن تكون المعاملات الاختيارية المرفقة قاموساً (JSON object).")
    clean: Dict[str, Any] = _ensure_finite_nested(dict(presets), "presets")

    if "pixel" in clean and clean["pixel"] is not None:
        clean["pixel"] = validate_finite_float(clean["pixel"], "presets.pixel", min_val=0.0, max_val=5.0, exclusive_min=True)
    if "spatial_sigma" in clean and clean["spatial_sigma"] is not None:
        clean["spatial_sigma"] = validate_finite_float(clean["spatial_sigma"], "presets.spatial_sigma", min_val=0.0, max_val=10.0, exclusive_min=True)
    if "min_valid_links" in clean and clean["min_valid_links"] is not None:
        val = validate_finite_float(clean["min_valid_links"], "presets.min_valid_links", min_val=1.0, max_val=500.0)
        if not float(val).is_integer():
            raise ValueError("يجب أن يكون presets.min_valid_links عدداً صحيحاً موجباً.")
        clean["min_valid_links"] = int(val)
    if "frequency_ghz" in clean and clean["frequency_ghz"] is not None:
        clean["frequency_ghz"] = validate_finite_float(clean["frequency_ghz"], "presets.frequency_ghz", min_val=0.0, max_val=100.0, exclusive_min=True)
    if "sonar_origin" in clean and clean["sonar_origin"] is not None:
        orig = clean["sonar_origin"]
        if not isinstance(orig, list) or len(orig) != 2:
            raise ValueError("يجب أن يكون presets.sonar_origin زوج إحداثيات [ox, oy].")
        ox = validate_finite_float(orig[0], "presets.sonar_origin.x")
        oy = validate_finite_float(orig[1], "presets.sonar_origin.y")
        if not (0.0 <= ox <= room_length) or not (0.0 <= oy <= room_width):
            raise ValueError(
                f"مركز السونار ({ox}, {oy}) خارج حدود الغرفة [0..{room_length}] × [0..{room_width}]."
            )
        clean["sonar_origin"] = [ox, oy]
    return clean


class RoomProfileCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    room_length: float
    room_width: float
    cell_size: float = 1.0
    devices: Dict[str, List[float]] = Field(default_factory=dict)
    presets: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def _clean_name(cls, v: str) -> str:
        s = (v or "").strip()
        if not s:
            raise ValueError("اسم ملف تعريف الغرفة مطلوب.")
        return s

    @field_validator("room_length")
    @classmethod
    def _check_len(cls, v: float) -> float:
        return validate_finite_float(v, "room_length", min_val=0.0, max_val=200.0, exclusive_min=True)

    @field_validator("room_width")
    @classmethod
    def _check_width(cls, v: float) -> float:
        return validate_finite_float(v, "room_width", min_val=0.0, max_val=200.0, exclusive_min=True)

    @field_validator("cell_size")
    @classmethod
    def _check_cell(cls, v: float) -> float:
        return validate_finite_float(v, "cell_size", min_val=0.0, max_val=50.0, exclusive_min=True)


class RoomProfileUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    description: Optional[str] = Field(default=None, max_length=1000)
    room_length: Optional[float] = None
    room_width: Optional[float] = None
    cell_size: Optional[float] = None
    devices: Optional[Dict[str, List[float]]] = None
    presets: Optional[Dict[str, Any]] = None

    @field_validator("name")
    @classmethod
    def _clean_name(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        s = v.strip()
        if not s:
            raise ValueError("اسم ملف تعريف الغرفة لا يمكن أن يكون فارغاً.")
        return s

    @field_validator("room_length")
    @classmethod
    def _check_len(cls, v: Optional[float]) -> Optional[float]:
        if v is None:
            return None
        return validate_finite_float(v, "room_length", min_val=0.0, max_val=200.0, exclusive_min=True)

    @field_validator("room_width")
    @classmethod
    def _check_width(cls, v: Optional[float]) -> Optional[float]:
        if v is None:
            return None
        return validate_finite_float(v, "room_width", min_val=0.0, max_val=200.0, exclusive_min=True)

    @field_validator("cell_size")
    @classmethod
    def _check_cell(cls, v: Optional[float]) -> Optional[float]:
        if v is None:
            return None
        return validate_finite_float(v, "cell_size", min_val=0.0, max_val=50.0, exclusive_min=True)


class RoomProfileDuplicateRequest(BaseModel):
    name: Optional[str] = Field(default=None, max_length=120)


class RoomProfileResponse(BaseModel):
    profile_id: str
    name: str
    description: str
    room_length: float
    room_width: float
    cell_size: float
    devices: Dict[str, List[float]]
    presets: Dict[str, Any]
    created_by: str
    created_at: datetime
    updated_at: datetime
