"""Parameter schemas, defaults, metadata, and validation for Pipeline A (V5) and Pipeline B (Comprehensive)."""

from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import available_timezones

import pandas as pd

PIPELINE_A_ID = "pipeline_a_v5"
PIPELINE_B_ID = "pipeline_b_comprehensive"

DEFAULT_DEVICES: Dict[str, List[float]] = {
    "TX1": [0.0, 4.0],
    "TX2": [2.5, 8.0],
    "TX3": [5.0, 4.0],
    "TX4": [2.5, 0.0],
    "TX5": [0.0, 8.0],
    "TX6": [5.0, 8.0],
    "TX7": [0.0, 0.0],
    "TX8": [5.0, 0.0],
    "RX1": [0.0, 4.0],
    "RX2": [0.0, 8.0],
    "RX3": [5.0, 4.0],
    "RX4": [5.0, 8.0],
    "RX5": [5.0, 0.0],
    "RX6": [0.0, 0.0],
}

PIPELINE_A_DEFAULTS: Dict[str, Any] = {
    "tz": "Etc/GMT-3",
    "reference_start": "2026-12-23 12:34:00",
    "reference_end": "2026-12-23 12:44:00",
    "analyze_start": "2026-12-23 12:45:00",
    "analyze_end": "2026-12-23 12:52:00",
    "room_length": 5.0,
    "room_width": 8.0,
    "cell_size": 1.0,
    "devices": copy.deepcopy(DEFAULT_DEVICES),
    "cols": {
        "time": "Scan_Start",
        "rx": "Receiver",
        "tx": "Transmitter",
        "rssi": "RSSI_dBm",
        "status": "Status",
    },
    "status_ok": "detected",
    "auto_adapt_receiver_schema": True,
    "normalize_device_ids": True,
    "resolve_bssid_from_session": True,
    "step": 1.0,
    "sensitivity": 1.0,
    "hold_s": 10.0,
    "confirm_s": 3.0,
    "p1": 0.6,
    "p0": 0.03,
    "max_sources_limit": 20,
    "rssi_min": -110.0,
    "rssi_max": -1.0,
    "generate_animation": False,
}

PIPELINE_B_DEFAULTS: Dict[str, Any] = {
    "mode": "custom",
    "run_config": {
        "load_data": True,
        "raw_analysis": True,
        "signal_analysis": True,
        "link_quality_analysis": True,
        "preprocessing": True,
        "window_analysis": True,
        "reference_analysis": True,
        "detection_analysis": True,
        "diagnostics": True,
        "pca": True,
        "nmf": True,
        "original_localization": True,
        "improved_localization": True,
        "localization_comparison": True,
        "parameter_sweep": True,
        "spatial_analysis": True,
        "export_windows": True,
        "offline_tracking": False,
        "live_tracking": False,
        "sonar_visualization": False,
        "final_report": True,
    },
    "tz": "Etc/GMT-3",
    "day": "2026-12-23",
    "ref_start": "12:34:00",
    "ref_end": "12:43:00",
    "empty_start": "12:43:00",
    "empty_end": "12:44:00",
    "person_start": "12:44:00",
    "person_end": "12:51:00",
    "revision": "1.0",
    "page_size": 4,
    "status_ok": "detected",
    "auto_adapt_receiver_schema": True,
    "normalize_device_ids": True,
    "resolve_bssid_from_session": True,
    "room_length": 5.0,
    "room_width": 8.0,
    "cell_size": 1.0,
    "devices": copy.deepcopy(DEFAULT_DEVICES),
    "window_seconds": 20,
    "step_seconds": 5,
    "min_readings": 3,
    "alpha": 0.6,
    "sigma_floor": 1.0,
    "rssi_min": -100.0,
    "rssi_max": 0.0,
    "z_threshold": 3.0,
    "z_floor": 2.0,
    "min_hits": 2,
    "min_valid_links": 18,
    "attenuation_only": True,
    "spatial_sigma": 0.35,
    "pixel": 0.05,
    "max_sources": 4,
    "min_support_links": 2,
    "support_weight": 0.5,
    "local_radius": 0.7,
    "peak_level": 0.8,
    "peak_margin": 1.5,
    "min_peak_floor": 0.15,
    "cluster_radius": 0.8,
    "min_separation": 0.9,
    "suppress_gain": 2.0,
    "min_relative_score": 0.1,
    "den_reg": 0.6,
    "min_cluster_windows": 3,
    "improved": {
        "sigma": 0.6,
        "sigma_values": [0.2, 0.4, 0.6, 0.8, 1.0, 1.5],
        "model": "excess",
        "frequency_ghz": None,
        "strategy": "soft",
        "soft_cap": 0.60,
        "gain": 2.0,
        "separation": 0.9,
        "prominence": 0.035,
        "radius": 1.0,
        "min_support": 3,
        "min_independent": 2,
        "angle_deg": 25.0,
        "cross_m": 1.8,
        "corr_limit": 0.90,
        "target_hz": 0.5,
        "adapt": 0.5,
        "sensitivity_floor": 0.1,
        "nmf_iterations": 6000,
        "components": 4,
        "gt_gate_m": 1.0,
    },
    "max_step": 1.2,
    "max_gap": 3,
    "min_track_len": 5,
    "smooth_window": 3,
    "move_threshold": 0.6,
    "track_dt": 5.0,
    "meas_std": 0.35,
    "accel_std": 0.15,
    "vel_decay": 0.85,
    "gate": 1.2,
    "confirm_hits": 3,
    "miss_limit": 3,
    "trail_len": 12,
    "arrow_seconds": 4.0,
    "live_gif_fps": 4,
    "sonar_origin": [2.5, 4.0],
    "sonar_trail": 6,
    "sonar_lead": 10,
    "sonar_sweep_deg": 24,
    "sonar_fps": 6,
    "generate_animations": False,
}


def _param(
    key: str,
    label: str,
    section: str,
    dtype: str,
    default: Any,
    description: str,
    *,
    unit: str = "",
    min_val: Optional[float] = None,
    max_val: Optional[float] = None,
    step: Optional[float] = None,
    options: Optional[List[str]] = None,
    required: bool = True,
    auto_calculated: bool = False,
) -> Dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "section": section,
        "type": dtype,
        "default": default,
        "description": description,
        "unit": unit,
        "min": min_val,
        "max": max_val,
        "step": step,
        "options": options,
        "required": required,
        "auto_calculated": auto_calculated,
    }


PIPELINE_A_SCHEMA: List[Dict[str, Any]] = [
    _param("tz", "المنطقة الزمنية (TZ)", "experiment", "string", "Etc/GMT-3", "المنطقة الزمنية لتفسير التوقيتات غير المزودة بإزاحة وعرض السلاسل الزمنية."),
    _param("reference_start", "بداية فترة المرجع (REFERENCE start)", "experiment", "datetime", "2026-12-23 12:34:00", "بداية فترة الغرفة الفارغة لحساب خط الأساس والمعايرة (تُحجز 60% للأساس و40% للمعايرة)."),
    _param("reference_end", "نهاية فترة المرجع (REFERENCE end)", "experiment", "datetime", "2026-12-23 12:44:00", "نهاية فترة الغرفة الفارغة (نصف مفتوحة)."),
    _param("analyze_start", "بداية فترة التحليل (ANALYZE start)", "experiment", "datetime", "2026-12-23 12:45:00", "بداية فترة التحليل والتوطين والتتبع."),
    _param("analyze_end", "نهاية فترة التحليل (ANALYZE end)", "experiment", "datetime", "2026-12-23 12:52:00", "نهاية فترة التحليل والتوطين والتتبع."),
    _param("status_ok", "قيمة الحالة المقبولة (STATUS_OK)", "experiment", "string", "detected", "القيمة النصية للحالة الصالحة في عمود Status (مثلاً detected في ملفات الدفتر أو OK في وكيل الاستقبال)."),
    _param("auto_adapt_receiver_schema", "تكييف أعمدة وكيل الاستقبال تلقائياً", "experiment", "boolean", True, "تحويل Timestamp/Receiver_ID/Transmitter_ID تلقائياً إذا لم تتوفر أعمدة Scan_Start/Receiver/Transmitter."),
    _param("normalize_device_ids", "توحيد معرفات الأجهزة (RX-1 ↔ RX1)", "experiment", "boolean", True, "مطابقة معرفات الأجهزة مع قاموس DEVICES مع الحفاظ على البيانات الأصلية."),
    _param("resolve_bssid_from_session", "استكمال TX من ربط BSSID بالجلسة", "experiment", "boolean", True, "عند خلو Transmitter_ID في ملفات الوكيل، يُستكمل من جدول ربط الشبكات في الجلسة إذا وُجد."),
    _param("room_length", "طول الغرفة (ROOM_LENGTH)", "geometry", "float", 5.0, "طول الغرفة على محور X.", unit="m", min_val=0.5, max_val=100.0, step=0.1),
    _param("room_width", "عرض الغرفة (ROOM_WIDTH)", "geometry", "float", 8.0, "عرض الغرفة على محور Y.", unit="m", min_val=0.5, max_val=100.0, step=0.1),
    _param("cell_size", "حجم الخلية المرجعية للعرض (CELL_SIZE)", "geometry", "float", 1.0, "تباعد الشبكة المرجعية للغرفة.", unit="m", min_val=0.1, max_val=10.0, step=0.1),
    _param("devices", "مواقع الأجهزة (DEVICES)", "geometry", "devices", copy.deepcopy(DEFAULT_DEVICES), "إحداثيات (x, y) بالمتر لكل جهاز إرسال TX واستقبال RX."),
    _param("step", "الخطوة الزمنية (step)", "signal", "float", 1.0, "الفارق الزمني بين إطارات التحليل والتتبع.", unit="s", min_val=0.1, max_val=60.0, step=0.1),
    _param("rssi_min", "الحد الأدنى لـ RSSI", "signal", "float", -110.0, "أدنى قيمة RSSI مقبولة قبل استبدالها بـ NaN.", unit="dBm", min_val=-130.0, max_val=-10.0, step=1.0),
    _param("rssi_max", "الحد الأقصى لـ RSSI", "signal", "float", -1.0, "أعلى قيمة RSSI مقبولة قبل استبدالها بـ NaN.", unit="dBm", min_val=-50.0, max_val=0.0, step=1.0),
    _param("sensitivity", "الحساسية (SENSITIVITY)", "localization", "float", 1.0, "مضاعف الحساسية: القيم الأكبر تخفض عتبة الروابط وعقوبة إضافة شخص.", min_val=0.1, max_val=5.0, step=0.05),
    _param("p1", "احتمال نشاط الرابط المار بالشخص (P1)", "localization", "float", 0.6, "احتمال تفعيل الرابط الذي يمر به الشخص في نموذج الأرجحية المشتركة.", min_val=0.05, max_val=0.99, step=0.01),
    _param("p0", "احتمال نشاط الرابط في الغرفة الفارغة (P0)", "localization", "float", 0.03, "احتمال النشاط الخلفي الكاذب للرابط في الغرفة الفارغة.", min_val=0.001, max_val=0.5, step=0.005),
    _param("max_sources_limit", "الحد الأقصى للمصادر في joint()", "localization", "integer", 20, "الحد الأعلى لعدد الأشخاص المرشحين في الإطار الواحد.", min_val=1, max_val=50, step=1),
    _param("hold_s", "مدة الاحتفاظ عند الانقطاع (HOLD_S)", "tracking", "float", 10.0, "عدد الثواني التي يُحتفظ فيها بالشخص المؤكد عند انقطاع الرصد.", unit="s", min_val=0.0, max_val=120.0, step=0.5),
    _param("confirm_s", "زمن تأكيد الهوية (confirm)", "tracking", "float", 3.0, "الزمن التراكمي المطلوب لتثبيت رقم هوية دائم للشخص.", unit="s", min_val=0.5, max_val=60.0, step=0.5),
    _param("generate_animation", "توليد ملف GIF للتتبع (اختياري)", "tracking", "boolean", False, "توليد ملف GIF بجانب العرض التفاعلي في الموقع.", required=False),
    # Auto-calculated read-only descriptors
    _param("auto_W", "طول النافذة الديناميكي (W)", "auto", "float", None, "يُحسب تلقائياً من كثافة قراءات المرجع: clip(ceil(8 / rate_p10), 4, 20).", unit="s", required=False, auto_calculated=True),
    _param("auto_sig", "عرض منطقة تأثير الشخص (sig)", "auto", "float", None, "يُحسب تلقائياً من أطوال الروابط: clip(0.08 * median(d), 0.2, 0.7).", unit="m", required=False, auto_calculated=True),
    _param("auto_sep", "حد الفصل المكاني (sep)", "auto", "float", None, "يُحسب تلقائياً: max(0.6, 2 * sig).", unit="m", required=False, auto_calculated=True),
    _param("auto_gate", "بوابة الربط في التتبع (gate)", "auto", "float", None, "يُحسب تلقائياً: max(sep, 1.2 * step + 2 * sig).", unit="m", required=False, auto_calculated=True),
    _param("auto_kappa", "عقوبة إضافة شخص (kappa)", "auto", "float", None, "تُحسب تلقائياً: 1.5 / sensitivity.", unit="nats", required=False, auto_calculated=True),
]

PIPELINE_B_SCHEMA: List[Dict[str, Any]] = [
    _param("mode", "وضع التشغيل (MODE)", "execution", "select", "custom", "اختر وضع التشغيل المطابق للدفتر أو custom لتخصيص المراحل يدوياً.", options=["custom", "raw", "original", "improved", "compare", "tracks", "all"]),
    _param("tz", "المنطقة الزمنية (TZ)", "experiment", "string", "Etc/GMT-3", "المنطقة الزمنية لعرض الجداول والرسوم وتفسير أوقات الفترات."),
    _param("day", "تاريخ التجربة (DAY)", "experiment", "string", "2026-12-23", "التاريخ المرجعي بصيغة YYYY-MM-DD عند استخدام صيغة HH:MM:SS."),
    _param("ref_start", "بداية المرجع (REF_START)", "experiment", "string", "12:34:00", "بداية فترة المرجع (HH:MM:SS أو تاريخ ووقت كامل)."),
    _param("ref_end", "نهاية المرجع (REF_END)", "experiment", "string", "12:43:00", "نهاية فترة المرجع."),
    _param("empty_start", "بداية الفارغة (EMPTY_START)", "experiment", "string", "12:43:00", "بداية فترة الغرفة الفارغة للمعايرة والإنذار الكاذب."),
    _param("empty_end", "نهاية الفارغة (EMPTY_END)", "experiment", "string", "12:44:00", "نهاية فترة الغرفة الفارغة."),
    _param("person_start", "بداية التجربة (PERSON_START)", "experiment", "string", "12:44:00", "بداية فترة وجود الأشخاص/الحركة."),
    _param("person_end", "نهاية التجربة (PERSON_END)", "experiment", "string", "12:51:00", "نهاية فترة وجود الأشخاص/الحركة."),
    _param("status_ok", "قيمة الحالة المقبولة", "experiment", "string", "detected", "القيمة المقبولة في Status أثناء التنظيف (detected في الدفتر، OK لملفات وكيل الاستقبال)."),
    _param("auto_adapt_receiver_schema", "تكييف أعمدة وكيل الاستقبال تلقائياً", "experiment", "boolean", True, "مواءمة Timestamp/Receiver_ID/Transmitter_ID مع الأعمدة المطلوبة دون تعديل CSV الأصلي."),
    _param("normalize_device_ids", "توحيد معرفات الأجهزة (RX-1 ↔ RX1)", "experiment", "boolean", True, "توحيد صيغة المعرفات لتطابق مفاتيح DEVICES."),
    _param("resolve_bssid_from_session", "استكمال TX من ربط BSSID بالجلسة", "experiment", "boolean", True, "استكمال Transmitter_ID الفارغ من إعدادات الجلسة عند توفر BSSID."),
    _param("page_size", "عدد النوافذ في الصفحة (PAGE_SIZE)", "experiment", "integer", 4, "عدد نوافذ التوطين المعروضة أو المصدرة في كل دفعة.", min_val=1, max_val=20, step=1),
    _param("revision", "إصدار الخوارزمية (REVISION)", "experiment", "string", "1.0", "معرّف المراجعة للتتبع وإعادة الإنتاج."),
    _param("room_length", "طول الغرفة (ROOM_LENGTH)", "geometry", "float", 5.0, "طول الغرفة على محور X.", unit="m", min_val=0.5, max_val=100.0, step=0.1),
    _param("room_width", "عرض الغرفة (ROOM_WIDTH)", "geometry", "float", 8.0, "عرض الغرفة على محور Y.", unit="m", min_val=0.5, max_val=100.0, step=0.1),
    _param("cell_size", "حجم الخلية (CELL_SIZE)", "geometry", "float", 1.0, "تباعد شبكة الخرائط وتسمية الخلايا C_row_col.", unit="m", min_val=0.1, max_val=10.0, step=0.1),
    _param("devices", "مواقع الأجهزة (DEVICES)", "geometry", "devices", copy.deepcopy(DEFAULT_DEVICES), "إحداثيات أجهزة TX و RX بالمتر."),
    _param("window_seconds", "طول النافذة (WINDOW_SECONDS)", "signal", "integer", 20, "مدة النافذة الزمنية المنزلقة.", unit="s", min_val=1, max_val=300, step=1),
    _param("step_seconds", "خطوة النافذة (STEP_SECONDS)", "signal", "integer", 5, "مقدار التقدم الزمني بين نافذتين.", unit="s", min_val=1, max_val=120, step=1),
    _param("min_readings", "أقل عدد قراءات (MIN_READINGS)", "signal", "integer", 3, "الحد الأدنى لعدد القراءات في النافذة لاحتساب متوسطها.", min_val=1, max_val=100, step=1),
    _param("alpha", "معامل EMA داخل النافذة (ALPHA)", "signal", "float", 0.6, "معامل التنعيم الأسي للقراءات داخل النافذة كما في الدفتر.", min_val=0.05, max_val=1.0, step=0.05),
    _param("sigma_floor", "أرضية الضوضاء (SIGMA_FLOOR)", "signal", "float", 1.0, "الحد الأدنى للانحراف المعياري المرجعي للرابط.", unit="dB", min_val=0.1, max_val=10.0, step=0.1),
    _param("rssi_min", "الحد الأدنى لـ RSSI بالتنظيف", "signal", "float", -100.0, "حد الاستبعاد السفلي الصارم (RSSI > RSSI_MIN).", unit="dBm", min_val=-130.0, max_val=-10.0, step=1.0),
    _param("rssi_max", "الحد الأقصى لـ RSSI بالتنظيف", "signal", "float", 0.0, "حد الاستبعاد العلوي الصارم (RSSI < RSSI_MAX).", unit="dBm", min_val=-50.0, max_val=10.0, step=1.0),
    _param("z_threshold", "عتبة الكشف (Z_THRESHOLD)", "detection", "float", 3.0, "العتبة المعيارية لحساب إصابة الرابط (hit_mask).", min_val=0.5, max_val=10.0, step=0.1),
    _param("z_floor", "أرضية الدليل (Z_FLOOR)", "detection", "float", 2.0, "القيمة المطروحة قبل قص الدليل عند الصفر.", min_val=0.0, max_val=10.0, step=0.1),
    _param("min_hits", "أقل إصابات للكشف (MIN_HITS)", "detection", "integer", 2, "الحد الأدنى لعدد الروابط المصابة لاعتبار النافذة مكتشفة.", min_val=1, max_val=50, step=1),
    _param("min_valid_links", "أقل روابط صالحة (MIN_VALID_LINKS)", "detection", "integer", 18, "الحد الأدنى للروابط الصالحة لتأهيل النافذة.", min_val=1, max_val=100, step=1),
    _param("attenuation_only", "التوهين فقط (ATTENUATION_ONLY)", "detection", "boolean", True, "عند التفعيل يُستخدم الانخفاض (-z) فقط بدل |z|."),
    _param("spatial_sigma", "عرض الترجيح المكاني الأصلي (SPATIAL_SIGMA)", "original_loc", "float", 0.35, "الانحراف المعياري للمسار الزائد في Original Method.", unit="m", min_val=0.05, max_val=5.0, step=0.05),
    _param("pixel", "دقة البكسل (PIXEL)", "original_loc", "float", 0.05, "طول ضلع خلية الخريطة الحرارية.", unit="m", min_val=0.02, max_val=0.5, step=0.01),
    _param("max_sources", "أقصى مصادر (MAX_SOURCES)", "original_loc", "integer", 4, "أقصى عدد مصادر في النافذة الواحدة.", min_val=1, max_val=20, step=1),
    _param("min_support_links", "أقل روابط دعم أصلي (MIN_SUPPORT_LINKS)", "original_loc", "integer", 2, "الحد الأدنى لروابط الدعم في Original Localization.", min_val=1, max_val=20, step=1),
    _param("support_weight", "عتبة وزن الدعم (SUPPORT_WEIGHT)", "original_loc", "float", 0.5, "أدنى وزن مكاني لاعتبار الرابط داعماً للنقطة.", min_val=0.05, max_val=0.99, step=0.05),
    _param("local_radius", "نصف قطر التحسين المحلي (LOCAL_RADIUS)", "original_loc", "float", 0.7, "نصف القطر حول القمة لحساب مركز الكتلة المرجح.", unit="m", min_val=0.1, max_val=3.0, step=0.05),
    _param("peak_level", "نسبة قص التحسين (PEAK_LEVEL)", "original_loc", "float", 0.8, "نسبة القمة المستخدمة لاختيار خلايا التحسين المحلي.", min_val=0.1, max_val=0.99, step=0.05),
    _param("peak_margin", "معامل معايرة EMPTY (PEAK_MARGIN)", "original_loc", "float", 1.5, "مضاعف المئين 99 لقمم EMPTY لتحديد عتبة القمة.", min_val=1.0, max_val=5.0, step=0.05),
    _param("min_peak_floor", "أدنى عتبة قمة (MIN_PEAK_FLOOR)", "original_loc", "float", 0.15, "الحد الأدنى المطلق لعتبة استخراج المصادر.", min_val=0.01, max_val=2.0, step=0.01),
    _param("cluster_radius", "نصف قطر التجميع (CLUSTER_RADIUS)", "original_loc", "float", 0.8, "نصف القطر لتجميع القمم مكانياً عبر الزمن.", unit="m", min_val=0.1, max_val=5.0, step=0.05),
    _param("min_separation", "أدنى فصل بين المصادر (MIN_SEPARATION)", "original_loc", "float", 0.9, "أقل مسافة بين قمتين متزامنتين في Original Method.", unit="m", min_val=0.1, max_val=5.0, step=0.05),
    _param("suppress_gain", "شدة تثبيط القمة (SUPPRESS_GAIN)", "original_loc", "float", 2.0, "شدة خصم دليل الروابط الداعمة بعد استخراج مصدر.", min_val=0.1, max_val=5.0, step=0.1),
    _param("min_relative_score", "أدنى نسبة للذروة الأولى (MIN_RELATIVE_SCORE)", "original_loc", "float", 0.1, "نسبة الدرجة الدنيا مقارنة بأقوى قمة في النافذة.", min_val=0.01, max_val=0.9, step=0.02),
    _param("den_reg", "معامل تنظيم المقام (DEN_REG)", "original_loc", "float", 0.6, "معامل إضافة نسبة من أقصى كثافة أوزان لمقام الخريطة.", min_val=0.0, max_val=2.0, step=0.05),
    _param("min_cluster_windows", "أقل نوافذ للمجموعة (MIN_CLUSTER_WINDOWS)", "original_loc", "integer", 3, "الحد الأدنى لعدد النوافذ المميزة لتأكيد مجموعة مكانية.", min_val=1, max_val=30, step=1),
    # Improved localization
    _param("improved.model", "نموذج الوزن (model)", "improved_loc", "select", "excess", "نموذج الأوزان المكانية: excess (المسار الزائد) أو fresnel (نطاق فرينل الأول).", options=["excess", "fresnel"]),
    _param("improved.sigma", "عرض النموذج المقترح (sigma)", "improved_loc", "float", 0.6, "المسافة المميزة لنموذج الأوزان المقترح (أو مضاعف في فرينل).", unit="m", min_val=0.05, max_val=5.0, step=0.05),
    _param("improved.frequency_ghz", "تردد القياس لفرينل (frequency_ghz)", "improved_loc", "float_nullable", None, "مطلوب فقط عند اختيار model=fresnel (مثلاً 2.4 أو 5.0).", unit="GHz", min_val=0.5, max_val=60.0, step=0.1, required=False),
    _param("improved.strategy", "استراتيجية الاستخراج (strategy)", "improved_loc", "select", "soft", "أسلوب منع التكرار: local أو nms أو soft.", options=["soft", "nms", "local"]),
    _param("improved.soft_cap", "أقصى خصم جزئي (soft_cap)", "improved_loc", "float", 0.60, "الحد الأقصى لخصم الدليل في استراتيجية soft (0 <= soft_cap < 1).", min_val=0.0, max_val=0.99, step=0.05),
    _param("improved.gain", "شدة خصم المقترح (gain)", "improved_loc", "float", 2.0, "شدة التثبيط في استراتيجية soft.", min_val=0.1, max_val=5.0, step=0.1),
    _param("improved.separation", "أدنى فصل بالمقترح (separation)", "improved_loc", "float", 0.9, "أدنى مسافة بين مصادر متزامنة في nms و soft.", unit="m", min_val=0.1, max_val=5.0, step=0.05),
    _param("improved.prominence", "البروز النسبي للقمم (prominence)", "improved_loc", "float", 0.035, "أدنى بروز نسبي للقمة مقارنة بمحيط المربع.", min_val=0.001, max_val=0.5, step=0.005),
    _param("improved.radius", "نصف قطر قياس البروز (radius)", "improved_loc", "float", 1.0, "نصف قطر المربع المحيط بالقمة لحساب البروز.", unit="m", min_val=0.1, max_val=5.0, step=0.1),
    _param("improved.min_support", "أقل روابط دعم (min_support)", "improved_loc", "integer", 3, "أدنى عدد روابط داعمة لقبول قمة في المقترح.", min_val=1, max_val=20, step=1),
    _param("improved.min_independent", "أقل اتجاهات مستقلة (min_independent)", "improved_loc", "integer", 2, "أدنى عدد روابط مستقلة هندسياً وإحصائياً.", min_val=1, max_val=10, step=1),
    _param("improved.angle_deg", "أدنى زاوية تقاطع (angle_deg)", "improved_loc", "float", 25.0, "أدنى زاوية بين رابطين لعدهما مستقلين اتجاهياً.", unit="deg", min_val=1.0, max_val=90.0, step=1.0),
    _param("improved.cross_m", "أقصى بعد للتقاطع (cross_m)", "improved_loc", "float", 1.8, "أقصى مسافة بين نقطة تقاطع رابطين وموقع القمة.", unit="m", min_val=0.1, max_val=10.0, step=0.1),
    _param("improved.corr_limit", "حد تشابه الاستجابة (corr_limit)", "improved_loc", "float", 0.90, "أقصى ارتباط مطلق مسموح بين رابطين مستقلين.", min_val=0.1, max_val=1.0, step=0.05),
    _param("improved.target_hz", "معدل التحديث المشبع (target_hz)", "improved_loc", "float", 0.5, "معدل التحديث المرجعي لحساب جودة الثقة.", unit="Hz", min_val=0.05, max_val=20.0, step=0.05),
    _param("improved.adapt", "وزن التكيف السببي (adapt)", "improved_loc", "float", 0.5, "حصة استجابة الماضي في تعزيز ثقة الرابط (0 <= adapt <= 1).", min_val=0.0, max_val=1.0, step=0.05),
    _param("improved.sensitivity_floor", "أرضية ثقة الرابط (sensitivity_floor)", "improved_loc", "float", 0.1, "الحصة الأساسية المحفوظة للرابط المستقر.", min_val=0.0, max_val=1.0, step=0.05),
    _param("improved.components", "رتبة PCA/NMF (components)", "improved_loc", "integer", 4, "عدد المكونات الاستكشافية في PCA و NMF.", min_val=1, max_val=15, step=1),
    _param("improved.nmf_iterations", "حد تكرارات NMF", "improved_loc", "integer", 6000, "الحد الأقصى لتكرارات خوارزمية NMF.", min_val=200, max_val=20000, step=200),
    _param("improved.gt_gate_m", "نصف قطر مطابقة الحقيقة (gt_gate_m)", "improved_loc", "float", 1.0, "أقصى مسافة لاحتساب TP مقابل ملف Ground Truth.", unit="m", min_val=0.1, max_val=5.0, step=0.1),
    _param("improved.sigma_values", "قيم مسح العرض (sigma_values)", "improved_loc", "float_list", [0.2, 0.4, 0.6, 0.8, 1.0, 1.5], "قائمة قيم sigma لاختبار الحساسية (parameter_sweep)."),
    # Offline tracking
    _param("max_step", "أقصى خطوة بين نافذتين (MAX_STEP)", "offline_tracking", "float", 1.2, "بوابة المسافة الأساسية للربط الهنغاري.", unit="m", min_val=0.1, max_val=10.0, step=0.1),
    _param("max_gap", "أقصى فجوة نوافذ (MAX_GAP)", "offline_tracking", "integer", 3, "عدد النوافذ المفقودة المسموح بها قبل إغلاق المسار.", min_val=0, max_val=20, step=1),
    _param("min_track_len", "أقل طول مسار (MIN_TRACK_LEN)", "offline_tracking", "integer", 5, "أقل عدد نقاط لقبول المسار في التتبع غير المتصل.", min_val=1, max_val=50, step=1),
    _param("smooth_window", "نافذة تنعيم المسار (SMOOTH_WINDOW)", "offline_tracking", "integer", 3, "طول المتوسط المتحرك المركزي لإحداثيات المسار.", min_val=1, max_val=15, step=1),
    _param("move_threshold", "عتبة الحركة (MOVE_THRESHOLD)", "offline_tracking", "float", 0.6, "المسافة الصافية لتصنيف المسار كمتحرك مقابل شبه ثابت.", unit="m", min_val=0.05, max_val=5.0, step=0.05),
    # Online tracking
    _param("track_dt", "زمن خطوة كالمان (TRACK_DT)", "online_tracking", "float", 5.0, "الفترة الزمنية لخطوة التنبؤ في مرشح كالمان (عادة = STEP_SECONDS).", unit="s", min_val=0.1, max_val=120.0, step=0.5),
    _param("meas_std", "انحراف ضوضاء القياس (MEAS_STD)", "online_tracking", "float", 0.35, "الانحراف المعياري لقياس الموضع في مصفوفة R لكالمان.", unit="m", min_val=0.05, max_val=3.0, step=0.05),
    _param("accel_std", "انحراف التسارع (ACCEL_STD)", "online_tracking", "float", 0.15, "ضوضاء العملية لنموذج السرعة الثابتة المتضائلة في كالمان.", unit="m/s^2", min_val=0.01, max_val=2.0, step=0.01),
    _param("vel_decay", "تضائل السرعة (VEL_DECAY)", "online_tracking", "float", 0.85, "معامل تخميد السرعة في مصفوفة الانتقال F.", min_val=0.1, max_val=1.0, step=0.05),
    _param("gate", "بوابة الربط اللحظي (GATE)", "online_tracking", "float", 1.2, "نصف قطر البوابة الأساسية في OnlineTracker.", unit="m", min_val=0.1, max_val=10.0, step=0.1),
    _param("confirm_hits", "إصابات التأكيد (CONFIRM_HITS)", "online_tracking", "integer", 3, "عدد الإصابات المطلوب لتأكيد المسار في التتبع اللحظي.", min_val=1, max_val=20, step=1),
    _param("miss_limit", "حد الفقد للمؤكد (MISS_LIMIT)", "online_tracking", "integer", 3, "عدد النوافذ المفقودة المسموحة للمسار المؤكد.", min_val=0, max_val=20, step=1),
    _param("trail_len", "طول ذيل المسار (TRAIL_LEN)", "online_tracking", "integer", 12, "عدد النقاط السابقة المعروضة في ذيل المسار.", min_val=1, max_val=50, step=1),
    _param("arrow_seconds", "زمن سهم السرعة (ARROW_SECONDS)", "online_tracking", "float", 4.0, "طول سهم السرعة بالثواني.", unit="s", min_val=0.5, max_val=20.0, step=0.5),
    # Sonar
    _param("sonar_origin", "مركز عرض السونار (SONAR_ORIGIN)", "sonar", "point", [2.5, 4.0], "نقطة المرجع الهندسية (ox, oy) لحساب السمت ونصف القطر (ليس مسافة لاسلكية).", unit="m"),
    _param("sonar_trail", "أثر السونار (SONAR_TRAIL)", "sonar", "integer", 6, "عدد الإطارات السابقة المعروضة بالتلاشي.", min_val=0, max_val=30, step=1),
    _param("sonar_lead", "نوافذ EMPTY التمهيدية (SONAR_LEAD)", "sonar", "integer", 10, "عدد نوافذ EMPTY السابقة لفترة PERSON في السونار.", min_val=0, max_val=50, step=1),
    _param("sonar_sweep_deg", "زاوية المسح لكل إطار (SONAR_SWEEP_DEG)", "sonar", "float", 24.0, "زاوية تقدم شعاع السونار في كل إطار.", unit="deg", min_val=1.0, max_val=180.0, step=1.0),
    _param("generate_animations", "توليد ملفات GIF للحركة (اختياري)", "sonar", "boolean", False, "توليد GIF للتتبع اللحظي والسونار بجانب التشغيل التفاعلي في الموقع.", required=False),
]

PIPELINE_B_STAGES = [
    {"id": "load_data", "order": 1, "name": "قراءة ملفات القياس وتدقيق الأعمدة", "needs": []},
    {"id": "raw_analysis", "order": 2, "name": "تحليل البيانات الخام والشواذ", "needs": ["load_data"]},
    {"id": "signal_analysis", "order": 3, "name": "تحليل السلاسل الزمنية والتذبذب", "needs": ["load_data"]},
    {"id": "link_quality_analysis", "order": 4, "name": "تحليل جودة الروابط وترتيبها", "needs": ["load_data"]},
    {"id": "preprocessing", "order": 5, "name": "التنظيف الأصلي للبيانات (Preprocessing)", "needs": ["load_data"]},
    {"id": "window_analysis", "order": 6, "name": "معالجة النوافذ الزمنية", "needs": ["preprocessing"]},
    {"id": "reference_analysis", "order": 7, "name": "تقدير المرجع والضوضاء", "needs": ["preprocessing"]},
    {"id": "detection_analysis", "order": 8, "name": "كشف تغيّر الإشارة (EMPTY vs PERSON)", "needs": ["reference_analysis"]},
    {"id": "diagnostics", "order": 9, "name": "التشخيص المكاني واستجابة الروابط", "needs": ["reference_analysis"]},
    {"id": "pca", "order": 10, "name": "تحليل المكونات الرئيسية (PCA)", "needs": ["reference_analysis"]},
    {"id": "nmf", "order": 11, "name": "تحليل العوامل غير السالبة (NMF)", "needs": ["reference_analysis"]},
    {"id": "original_localization", "order": 12, "name": "التوطين الأصلي (Original Method)", "needs": ["reference_analysis"]},
    {"id": "improved_localization", "order": 13, "name": "التوطين المقترح متعدد المصادر (Improved Method)", "needs": ["reference_analysis"]},
    {"id": "localization_comparison", "order": 14, "name": "مقارنة التوطين والتحقق الاختياري", "needs": ["original_localization", "improved_localization"]},
    {"id": "parameter_sweep", "order": 15, "name": "مسح معاملات التوطين (Parameter Sweep)", "needs": ["improved_localization"]},
    {"id": "spatial_analysis", "order": 16, "name": "التحليل المكاني والتجميع عبر الزمن", "needs": ["reference_analysis"]},
    {"id": "export_windows", "order": 17, "name": "خرائط النوافذ التفصيلية (Window Maps)", "needs": ["reference_analysis"]},
    {"id": "offline_tracking", "order": 18, "name": "التتبع غير المتصل (Offline Tracking)", "needs": ["reference_analysis"]},
    {"id": "live_tracking", "order": 19, "name": "التتبع اللحظي السببي (Online Kalman Tracking)", "needs": ["reference_analysis"]},
    {"id": "sonar_visualization", "order": 20, "name": "العرض القطبي الهندسي (Sonar)", "needs": ["reference_analysis"]},
    {"id": "final_report", "order": 21, "name": "التقرير النهائي وحدود الاستنتاج", "needs": []},
]

PIPELINE_A_STAGES = [
    {"id": "v5_load_prepare", "order": 1, "name": "تحميل البيانات وتحضيرها وفحص الفترات", "needs": []},
    {"id": "v5_detector_calibration", "order": 2, "name": "معايرة المرجع الديناميكية والهندسة المكانية", "needs": ["v5_load_prepare"]},
    {"id": "v5_z_scoring", "order": 3, "name": "حساب الدرجات المعيارية وفقد الحزم والأدلة", "needs": ["v5_detector_calibration"]},
    {"id": "v5_joint_tracking", "order": 4, "name": "التوطين المشترك متعدد المصادر وإدارة المسارات", "needs": ["v5_z_scoring"]},
    {"id": "v5_results_export", "order": 5, "name": "ملخص النتائج والتصدير والتحقق الاختياري", "needs": ["v5_joint_tracking"]},
]


def deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    result = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(result.get(k), dict):
            result[k] = deep_merge(result[k], v)
        else:
            result[k] = copy.deepcopy(v)
    return result


def get_pipeline_defaults(pipeline_id: str) -> Dict[str, Any]:
    if pipeline_id == PIPELINE_A_ID:
        return copy.deepcopy(PIPELINE_A_DEFAULTS)
    if pipeline_id == PIPELINE_B_ID:
        return copy.deepcopy(PIPELINE_B_DEFAULTS)
    raise ValueError(f"Unknown pipeline_id: {pipeline_id}")


def get_pipeline_catalog() -> List[Dict[str, Any]]:
    return [
        {
            "pipeline_id": PIPELINE_A_ID,
            "name": "Pipeline A: WiFi Localization V5",
            "notebook_source": "wifi_localization_v5.ipynb",
            "description": "توطين وتتبع الأشخاص بـ RSSI وفقد الحزم: نافذة ديناميكية، معايرة 60/40، كشف مشترك احتمالي (joint_gain / joint)، وتثبيت الهوية مع الاحتفاظ HOLD_S.",
            "defaults": get_pipeline_defaults(PIPELINE_A_ID),
            "schema": PIPELINE_A_SCHEMA,
            "stages": PIPELINE_A_STAGES,
        },
        {
            "pipeline_id": PIPELINE_B_ID,
            "name": "Pipeline B: Comprehensive RSSI Analysis, Localization & Tracking",
            "notebook_source": "wifi_localization_analysis_and_tracking.ipynb",
            "description": "سير العمل التحليلي الشامل (17 مرحلة + PCA/NMF): فحص الخام والشواذ، جودة الروابط، EMA للنوافذ، مقارنة Original و Improved، التجميع المكاني، التتبع غير المتصل واللحظي (كالمان)، السونار، والتقرير النهائي.",
            "defaults": get_pipeline_defaults(PIPELINE_B_ID),
            "schema": PIPELINE_B_SCHEMA,
            "stages": PIPELINE_B_STAGES,
        },
    ]


def parse_nb1_timestamp(val: Any, tz: str) -> pd.Timestamp:
    t = pd.Timestamp(val)
    if t.tzinfo is None:
        t = t.tz_localize(tz)
    else:
        t = t.tz_convert(tz)
    return t


def parse_nb2_period_ts(val: str, day: str, tz: str) -> pd.Timestamp:
    s = str(val).strip()
    if len(s) <= 8 and ":" in s and " " not in s and "T" not in s:
        s = f"{day} {s}"
    t = pd.Timestamp(s)
    if t.tzinfo is None:
        t = t.tz_localize(tz)
    else:
        t = t.tz_convert(tz)
    return t


def _validate_devices(devices: Any) -> Tuple[List[str], Dict[str, List[float]]]:
    errors: List[str] = []
    if not isinstance(devices, dict) or not devices:
        return ["يجب تحديد إحداثيات الأجهزة DEVICES (TX و RX) بشكل غير فارغ."], {}
    clean: Dict[str, List[float]] = {}
    for k, coords in devices.items():
        name = str(k).strip()
        if not name:
            errors.append("يوجد اسم جهاز فارغ في DEVICES.")
            continue
        if not isinstance(coords, (list, tuple)) or len(coords) != 2:
            errors.append(f"إحداثيات الجهاز '{name}' يجب أن تكون زوجاً [x, y].")
            continue
        try:
            x, y = float(coords[0]), float(coords[1])
        except (TypeError, ValueError):
            errors.append(f"إحداثيات الجهاز '{name}' ليست قيماً عددية صالحة.")
            continue
        clean[name] = [x, y]
    return errors, clean


def validate_pipeline_config(pipeline_id: str, raw_config: Dict[str, Any]) -> Tuple[List[str], List[str], Dict[str, Any]]:
    """Validate and normalize configuration before execution. Returns (errors, warnings, normalized_config)."""
    errors: List[str] = []
    warnings: List[str] = []
    cfg = deep_merge(get_pipeline_defaults(pipeline_id), raw_config or {})
    if raw_config and "devices" in raw_config:
        # Replace device map instead of merging defaults back in so only selected/uploaded devices remain
        cfg["devices"] = copy.deepcopy(raw_config["devices"])

    tz = str(cfg.get("tz", "Etc/GMT-3")).strip()
    try:
        pd.Timestamp("2026-01-01", tz=tz)
    except Exception:
        if tz not in available_timezones():
            errors.append(f"المنطقة الزمنية غير صالحة: {tz}")

    dev_errs, clean_devices = _validate_devices(cfg.get("devices"))
    errors.extend(dev_errs)
    cfg["devices"] = clean_devices

    if float(cfg.get("room_length", 0)) <= 0 or float(cfg.get("room_width", 0)) <= 0:
        errors.append("أبعاد الغرفة ROOM_LENGTH و ROOM_WIDTH يجب أن تكون أكبر من الصفر.")
    if float(cfg.get("cell_size", 0)) <= 0:
        errors.append("حجم الخلية CELL_SIZE يجب أن يكون أكبر من الصفر.")

    if pipeline_id == PIPELINE_A_ID:
        try:
            r0 = parse_nb1_timestamp(cfg["reference_start"], tz)
            r1 = parse_nb1_timestamp(cfg["reference_end"], tz)
            a0 = parse_nb1_timestamp(cfg["analyze_start"], tz)
            a1 = parse_nb1_timestamp(cfg["analyze_end"], tz)
            if not (r0 < r1):
                errors.append("يجب أن يكون REFERENCE start أقل من REFERENCE end.")
            if not (a0 < a1):
                errors.append("يجب أن يكون ANALYZE start أقل من ANALYZE end.")
            if r1 > a0:
                warnings.append("فترة المرجع تتداخل مع فترة التحليل؛ تأكد أن الغرفة فارغة خلال المرجع.")
        except Exception as exc:
            errors.append(f"صيغة وقت غير صالحة في الفترات: {exc}")

        if float(cfg.get("step", 0)) <= 0:
            errors.append("الخطوة الزمنية step يجب أن تكون > 0.")
        if float(cfg.get("sensitivity", 0)) <= 0:
            errors.append("الحساسية sensitivity يجب أن تكون > 0.")
        if float(cfg.get("hold_s", -1)) < 0:
            errors.append("مدة الاحتفاظ hold_s يجب أن تكون >= 0.")
        if float(cfg.get("confirm_s", 0)) <= 0:
            errors.append("زمن التأكيد confirm_s يجب أن يكون > 0.")
        if not (0 < float(cfg.get("p1", 0)) < 1) or not (0 < float(cfg.get("p0", 0)) < 1):
            errors.append("يجب أن تكون قيم P1 و P0 محصورة في (0, 1).")
        if float(cfg.get("rssi_min", -110)) >= float(cfg.get("rssi_max", -1)):
            errors.append("يجب أن يكون rssi_min أقل من rssi_max.")
        return errors, warnings, cfg

    if pipeline_id == PIPELINE_B_ID:
        rx = [k for k in clean_devices if k.startswith("RX")]
        tx = [k for k in clean_devices if k.startswith("TX")]
        if not rx or not tx:
            errors.append("يجب أن يحتوي قاموس DEVICES على أجهزة RX و TX.")
        try:
            day = str(cfg.get("day", "2026-12-23")).strip()
            rs = parse_nb2_period_ts(cfg["ref_start"], day, tz)
            re_ = parse_nb2_period_ts(cfg["ref_end"], day, tz)
            es = parse_nb2_period_ts(cfg["empty_start"], day, tz)
            ee = parse_nb2_period_ts(cfg["empty_end"], day, tz)
            ps = parse_nb2_period_ts(cfg["person_start"], day, tz)
            pe = parse_nb2_period_ts(cfg["person_end"], day, tz)
            if not (rs < re_ <= es < ee <= ps < pe):
                errors.append("تأكد من ترتيب الفترات وعدم تداخلها: REF_START < REF_END <= EMPTY_START < EMPTY_END <= PERSON_START < PERSON_END.")
            delta = pd.Timedelta(seconds=int(cfg["window_seconds"]))
            step = pd.Timedelta(seconds=int(cfg["step_seconds"]))
            if step <= pd.Timedelta(0) or delta <= pd.Timedelta(0):
                errors.append("WINDOW_SECONDS و STEP_SECONDS يجب أن يكونا أكبر من الصفر.")
            elif any((b - a) < delta for a, b in [(rs, re_), (es, ee), (ps, pe)]):
                errors.append("طول النافذة WINDOW_SECONDS أكبر من إحدى الفترات الثلاث.")
        except Exception as exc:
            errors.append(f"خطأ في تحليل تواريخ وأزمنة الفترات: {exc}")

        if int(cfg.get("page_size", 0)) < 1:
            errors.append("PAGE_SIZE يجب أن يكون >= 1.")
        if not (0 < float(cfg.get("alpha", 0.6)) <= 1.0):
            errors.append("معامل ALPHA يجب أن يكون في (0, 1].")
        imp = cfg.get("improved", {})
        if not (0 <= float(imp.get("soft_cap", 0.6)) < 1):
            errors.append("soft_cap يجب أن يكون في [0, 1).")
        if not (0 <= float(imp.get("adapt", 0.5)) <= 1):
            errors.append("adapt يجب أن يكون في [0, 1].")
        if imp.get("model") not in ("excess", "fresnel"):
            errors.append("improved.model يجب أن يكون 'excess' أو 'fresnel'.")
        if imp.get("model") == "fresnel" and (imp.get("frequency_ghz") is None or float(imp.get("frequency_ghz", 0)) <= 0):
            warnings.append("نموذج Fresnel يحتاج frequency_ghz > 0؛ سيتخطى مرحلة المقترح إن لم يُدخل التردد.")
        if imp.get("strategy") not in ("local", "nms", "soft"):
            errors.append("improved.strategy يجب أن يكون 'local' أو 'nms' أو 'soft'.")
        if float(cfg.get("rssi_min", -100)) >= float(cfg.get("rssi_max", 0)):
            errors.append("يجب أن يكون RSSI_MIN أقل من RSSI_MAX.")
        return errors, warnings, cfg

    raise ValueError(f"Unknown pipeline_id: {pipeline_id}")
