export const LTR_ISOLATE_START = "\u2066";
export const LTR_ISOLATE_END = "\u2069";

/**
 * Wrap a technical token in Unicode LTR isolate marks so colons, hyphens,
 * slashes, and minus signs never flip visually inside RTL Arabic prose.
 */
export function isolateLtr(value) {
  if (value === null || value === undefined) return "";
  const str = String(value);
  if (!str) return "";
  if (str.startsWith(LTR_ISOLATE_START) && str.endsWith(LTR_ISOLATE_END)) {
    return str;
  }
  return `${LTR_ISOLATE_START}${str}${LTR_ISOLATE_END}`;
}

const TECHNICAL_TOKEN_RE =
  /(?:[A-Za-z]:\\[^\s'"]+|\/(?:[\w.-]+\/)+[\w.-]*|\b[\w.-]+(?:\/[\w.-]+)+\.(?:csv|json|jsonl|png|gif|zip|md|npz|part)\b|\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?|\b(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}\b|\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b|(?<![A-Za-z0-9_])-\d+(?:\.\d+)?(?:\s*(?:dBm|dB|Hz|kHz|MHz|GHz|ms|s|m))?\b|\b(?:TX|RX)\d+(?:[-_](?:TX|RX)\d+)?\b|\b(?:rx|tx|rec|sess|run|cmd|upl|cfg|exp|sch)[-_][A-Za-z0-9._-]+\b|\b[\w.-]+\.(?:csv|json|jsonl|png|gif|zip|md|npz|part)\b|\b[A-Fa-f0-9]{16,64}\b)/gi;

/**
 * Wrap bare technical identifiers, negative RSSI values, timestamps, BSSIDs,
 * IPs, and file paths inside Arabic text in LTR isolate marks without
 * double-wrapping already-isolated spans.
 */
export function isolateTechnicalTokens(text) {
  if (text === null || text === undefined) return "";
  const str = String(text);
  if (!str) return "";
  // Split around existing isolate pairs so we never double-wrap
  const segments = str.split(/(\u2066[^\u2069]*\u2069)/g);
  return segments
    .map((seg) => {
      if (seg.startsWith(LTR_ISOLATE_START) && seg.endsWith(LTR_ISOLATE_END)) {
        return seg;
      }
      return seg.replace(TECHNICAL_TOKEN_RE, (match) => isolateLtr(match));
    })
    .join("");
}

export const STATUS_LABELS = {
  Connected: "متصل",
  Idle: "خامل",
  Scanning: "جاري المسح",
  Configuring: "جاري التهيئة",
  Scheduled: "مجدولة",
  Recording: "جاري التسجيل",
  Stopping: "جاري الإيقاف",
  Uploading: "جاري الرفع",
  "Upload Complete": "اكتمل الرفع",
  Completed: "مكتمل",
  Running: "قيد التنفيذ",
  Skipped: "تم التخطي",
  Cancelled: "ملغى",
  Stopped: "متوقف",
  Draft: "مسودة",
  Ready: "جاهز",
  Disconnected: "غير متصل",
  Offline: "غير متصل",
  Error: "خطأ",
  Failed: "فشل",
  Pending: "قيد الانتظار",
  timed_out: "انتهت المهلة",
  failed: "فشل",
  executed: "تم التنفيذ",
  acknowledged: "تم الاستلام",
  delivered: "تم التسليم",
  pending: "قيد الانتظار",
  ok: "صالح",
  OK: "صالح",
  EMPTY: "فترة الفراغ",
  PERSON: "فترة الأشخاص",
  REF: "فترة المرجع",
  ANALYZE: "فترة التحليل",
};

export function translateStatus(status) {
  if (status === null || status === undefined || status === "") return "غير معروف";
  const key = String(status);
  return STATUS_LABELS[key] || STATUS_LABELS[key.trim()] || key;
}

export const STAGE_LABELS = {
  v5_load_prepare: "تحميل البيانات وتحضيرها وفحص الفترات",
  v5_detector_calibration: "معايرة المرجع الديناميكية والهندسة المكانية",
  v5_z_scoring: "حساب الدرجات المعيارية وفقد الحزم والأدلة",
  v5_joint_tracking: "التوطين المشترك متعدد المصادر وإدارة المسارات",
  v5_results_export: "ملخص النتائج والتصدير والتحقق الاختياري",
  load_data: "قراءة ملفات القياس وتدقيق الأعمدة",
  raw_analysis: "تحليل البيانات الخام والشواذ",
  signal_analysis: "تحليل السلاسل الزمنية والتذبذب",
  link_quality_analysis: "تحليل جودة الروابط وترتيبها",
  preprocessing: "التنظيف الأصلي للبيانات",
  window_analysis: "معالجة النوافذ الزمنية",
  reference_analysis: "تقدير المرجع والضوضاء",
  detection_analysis: "كشف تغيّر الإشارة (فراغ مقابل وجود أشخاص)",
  diagnostics: "التشخيص المكاني واستجابة الروابط",
  pca: "تحليل المكونات الرئيسية (PCA)",
  nmf: "تحليل العوامل غير السالبة (NMF)",
  original_localization: "التوطين الأصلي (Original)",
  improved_localization: "التوطين المقترح متعدد المصادر (Improved)",
  localization_comparison: "مقارنة التوطين والتحقق الاختياري",
  parameter_sweep: "مسح معاملات التوطين",
  spatial_analysis: "التحليل المكاني والتجميع عبر الزمن",
  export_windows: "خرائط النوافذ التفصيلية",
  offline_tracking: "التتبع غير المتصل",
  live_tracking: "التتبع اللحظي السببي (كالمان)",
  sonar_visualization: "العرض القطبي الهندسي (السونار)",
  final_report: "التقرير النهائي وحدود الاستنتاج",
};

export function translateStageName(stageId, fallbackName = "") {
  if (stageId && STAGE_LABELS[stageId]) return STAGE_LABELS[stageId];
  return fallbackName || stageId || "";
}

export const PIPELINE_LABELS = {
  pipeline_a_v5: "المسار أ: التوطين والتتبع المشترك (V5)",
  pipeline_b_comprehensive: "المسار ب: التحليل الشامل والتوطين والتتبع",
};

export function translatePipelineName(pipelineId, fallbackName = "") {
  if (pipelineId && PIPELINE_LABELS[pipelineId]) return PIPELINE_LABELS[pipelineId];
  return fallbackName || pipelineId || "";
}

export const METHOD_LABELS = {
  Original: "التوطين الأصلي (Original)",
  Improved: "التوطين المقترح (Improved)",
  "Original Localization": "التوطين الأصلي (Original)",
  "Improved Localization": "التوطين المقترح (Improved)",
  v5: "التوطين المشترك (V5)",
};

export function translateMethodName(method) {
  if (!method) return "";
  return METHOD_LABELS[method] || method;
}

export const COLUMN_HEADER_LABELS = {
  // Files & dataset preview
  filename: "اسم الملف",
  row_count: "عدد الصفوف",
  uploading_device: "الجهاز الرافع",
  sha256: "بصمة SHA-256",
  file_size_bytes: "الحجم",
  schema_type: "صيغة الملف",
  t: "الطابع الزمني",
  rows: "الصفوف",
  // Measurement columns
  Scan_Start: "بداية المسح",
  Timestamp: "الطابع الزمني",
  Scan_ID: "معرف المسح",
  Receiver: "المستقبل",
  Receiver_ID: "معرف المستقبل",
  Transmitter: "المرسل",
  Transmitter_ID: "معرف المرسل",
  BSSID: "عنوان BSSID",
  SSID: "اسم الشبكة SSID",
  RSSI_dBm: "قوة الإشارة (dBm)",
  Status: "الحالة",
  Channel: "القناة",
  Band: "النطاق",
  Frequency_MHz: "التردد (MHz)",
  // Data types & counts
  Column: "العمود",
  Type: "النوع",
  Missing: "المفقود",
  Count: "العدد",
  Pct_numeric: "النسبة (%)",
  All: "الكل",
  REF: "المرجع (REF)",
  EMPTY: "الفراغ (EMPTY)",
  PERSON: "الأشخاص (PERSON)",
  // Link & receiver stats
  link: "الرابط",
  Link: "الرابط",
  rx: "المستقبل RX",
  tx: "المرسل TX",
  Receiver_pair: "الرابط",
  length_m: "الطول (م)",
  mu_dBm: "متوسط المرجع (dBm)",
  sd_dB: "الانحراف المعياري (dB)",
  cm_count: "معامل العدد",
  cs_rel: "الاعتمادية النسبية",
  thr_z: "عتبة Z",
  Pairs: "الأزواج",
  Repeats: "التكرارات",
  Repeated: "نسبة التكرار",
  Unique: "القيم الفريدة",
  Update_Hz: "معدل التحديث (Hz)",
  size: "الإجمالي",
  count: "الصالحة",
  mean: "المتوسط",
  std: "الانحراف المعياري",
  NonDetected: "غير المرصود",
  Rate_Hz: "معدل القراءة (Hz)",
  MaxGap_s: "أكبر فجوة (ث)",
  IQR: "شذوذ IQR",
  Z: "شذوذ Z",
  MAD: "شذوذ MAD",
  RecordingCheck: "فحص التسجيل",
  PossibleSignalChange: "تغيّر محتمل بالإشارة",
  Variance: "التباين",
  MeanAbs: "متوسط الفارق المطلق",
  Jumps: "القفزات",
  RefMean: "متوسط المرجع",
  REF_SD: "انحراف REF",
  EMPTY_SD: "انحراف EMPTY",
  PERSON_SD: "انحراف PERSON",
  REF_mean: "متوسط REF",
  EMPTY_mean: "متوسط EMPTY",
  PERSON_mean: "متوسط PERSON",
  Contrast: "التباين النسبي",
  Base: "الجودة الأساسية",
  Quality: "الجودة النهائية",
  // Window & detection analysis
  Insufficient: "نوافذ غير كافية",
  Empty: "نوافذ فارغة",
  Mean_n: "متوسط القراءات",
  Mean_dBm: "متوسط RSSI (dBm)",
  Mean_SD_dB: "متوسط الانحراف (dB)",
  Gap_s: "الفجوة (ث)",
  Start: "بداية النافذة",
  Period: "الفترة",
  Valid: "روابط صالحة",
  Hits: "الإصابات",
  Detected: "تم الكشف",
  Evidence: "الدليل",
  Eligible: "مؤهلة",
  Conditional: "الكشف المشروط",
  Windows: "النوافذ",
  Rate: "المعدل",
  MeanHits: "متوسط الإصابات",
  MeanValid: "متوسط الروابط الصالحة",
  MeanEvidence: "متوسط الدليل",
  Shift: "الانزياح",
  Shift_EMPTY: "انزياح EMPTY",
  Shift_PERSON: "انزياح PERSON",
  "Shift Score": "درجة الانزياح",
  Jitter_EMPTY: "تذبذب EMPTY",
  Jitter_PERSON: "تذبذب PERSON",
  "Jitter Score": "درجة التذبذب",
  Delta_dB: "الفرق (dB)",
  Best: "أعلى درجة",
  // Localization & sources
  Rank: "الترتيب",
  X: "X (م)",
  Y: "Y (م)",
  Xs: "X منعم (م)",
  Ys: "Y منعم (م)",
  Score: "الدرجة",
  Support: "روابط الدعم",
  Independent: "روابط مستقلة",
  Prominence: "البروز",
  LinkNames: "أسماء الروابط",
  Sources: "المصادر",
  Peak: "ذروة الخريطة",
  min: "الأدنى",
  max: "الأقصى",
  // Peak audit
  "Insufficient data": "بيانات غير كافية",
  "Below threshold": "دون العتبة",
  "Local peaks": "قمم محلية",
  "Low prominence": "بروز منخفض",
  "Too close": "قريبة جداً",
  "Weak support": "دعم ضعيف",
  "Shared geometry": "هندسة مشتركة",
  // Comparison & parameter sweep
  Metric: "المقياس",
  Original: "الأصلي (Original)",
  Improved: "المقترح (Improved)",
  Model: "النموذج",
  Width: "العرض (σ)",
  Strategy: "الاستراتيجية",
  Threshold: "العتبة",
  HalfPeak_m2: "مساحة نصف القمة (م²)",
  // Spatial clustering & support audit
  Directions: "الاتجاهات",
  MaxAngle_deg: "أقصى زاوية (°)",
  NearbyCrossings: "تقاطعات قريبة",
  MaxAbsCorr: "أقصى ارتباط مطلق",
  A: "المصدر أ",
  B: "المصدر ب",
  Distance_m: "المسافة (م)",
  Jaccard: "تشابه Jaccard",
  Shared: "الروابط المشتركة",
  Name: "الاسم",
  Median_m: "الوسيط المكاني (م)",
  // Tracking & V5
  label: "المعرّف",
  frames: "الإطارات",
  held_frames: "إطارات الاحتفاظ",
  path_length_m: "طول المسار (م)",
  start_xy: "نقطة البداية",
  end_xy: "نقطة النهاية",
  first_seen: "أول ظهور",
  last_seen: "آخر ظهور",
  Track: "المسار",
  TrackId: "رقم المسار",
  Time: "الوقت",
  Velocity: "السرعة (م/ث)",
  Direction: "الاتجاه (°)",
  Confidence: "الثقة",
  Id: "المعرّف",
  ID: "المعرّف",
  VX: "السرعة X",
  VY: "السرعة Y",
  Confirmed: "مؤكد",
  Measured: "مقاس",
  Speed: "السرعة (م/ث)",
  First: "أول رصد",
  Last: "آخر رصد",
  Path_m: "طول المسار (م)",
  Delay_s: "تأخر التأكيد (ث)",
  Speed_mps: "متوسط السرعة (م/ث)",
  Missed: "إطارات مفقودة",
  // Sonar & execution
  Azimuth_deg: "زاوية السمت (°)",
  Range_m: "نصف القطر (م)",
  Stage: "المرحلة",
  Reason: "السبب",
  Seconds: "الزمن (ث)",
  index: "الفهرس",
  level_0: "المستوى 1",
  level_1: "المستوى 2",
};

export const ENGLISH_COLUMN_HEADER_LABELS = {
  filename: "File",
  row_count: "Rows",
  uploading_device: "Device",
  sha256: "SHA-256",
  file_size_bytes: "Size",
  schema_type: "Schema",
  t: "Time",
  rows: "Rows",
  Scan_Start: "Scan Start",
  Timestamp: "Timestamp",
  Scan_ID: "Scan ID",
  Receiver: "Receiver",
  Receiver_ID: "Receiver ID",
  Transmitter: "Transmitter",
  Transmitter_ID: "TX ID",
  BSSID: "BSSID",
  SSID: "SSID",
  RSSI_dBm: "RSSI (dBm)",
  Status: "Status",
  Channel: "Channel",
  Band: "Band",
  Frequency_MHz: "Freq (MHz)",
  Column: "Column",
  Type: "Type",
  Missing: "Missing",
  Count: "Count",
  Pct_numeric: "Numeric (%)",
  All: "All",
  REF: "REF",
  EMPTY: "EMPTY",
  PERSON: "PERSON",
  link: "Link",
  Link: "Link",
  rx: "RX",
  tx: "TX",
  Receiver_pair: "Link",
  length_m: "Length (m)",
  mu_dBm: "Ref Mean (dBm)",
  sd_dB: "SD (dB)",
  cm_count: "CM Count",
  cs_rel: "CS Rel",
  thr_z: "Z Thr",
  Pairs: "Pairs",
  Repeats: "Repeats",
  Repeated: "Repeat Ratio",
  Unique: "Unique",
  Update_Hz: "Update (Hz)",
  size: "Total",
  count: "Valid",
  mean: "Mean",
  std: "SD",
  NonDetected: "Non-Detected",
  Rate_Hz: "Rate (Hz)",
  MaxGap_s: "Max Gap (s)",
  IQR: "IQR Outliers",
  Z: "Z Outliers",
  MAD: "MAD Outliers",
  RecordingCheck: "Recording Check",
  PossibleSignalChange: "Signal Change",
  Variance: "Variance",
  MeanAbs: "Mean Abs",
  Jumps: "Jumps",
  RefMean: "Ref Mean",
  REF_SD: "REF SD",
  EMPTY_SD: "EMPTY SD",
  PERSON_SD: "PERSON SD",
  REF_mean: "REF Mean",
  EMPTY_mean: "EMPTY Mean",
  PERSON_mean: "PERSON Mean",
  Contrast: "Contrast",
  Base: "Base Quality",
  Quality: "Quality",
  Insufficient: "Insufficient",
  Empty: "Empty",
  Mean_n: "Mean Samples",
  Mean_dBm: "Mean RSSI (dBm)",
  Mean_SD_dB: "Mean SD (dB)",
  Gap_s: "Gap (s)",
  Start: "Window Start",
  Period: "Period",
  Valid: "Valid Links",
  Hits: "Hits",
  Detected: "Detected",
  Evidence: "Evidence",
  Eligible: "Eligible",
  Conditional: "Conditional",
  Windows: "Windows",
  Rate: "Rate",
  MeanHits: "Mean Hits",
  MeanValid: "Mean Valid",
  MeanEvidence: "Mean Evidence",
  Shift: "Shift",
  Shift_EMPTY: "Shift (EMPTY)",
  Shift_PERSON: "Shift (PERSON)",
  "Shift Score": "Shift Score",
  Jitter_EMPTY: "Jitter (EMPTY)",
  Jitter_PERSON: "Jitter (PERSON)",
  "Jitter Score": "Jitter Score",
  Delta_dB: "Delta (dB)",
  Best: "Best",
  Rank: "Rank",
  X: "X (m)",
  Y: "Y (m)",
  Xs: "X Smooth (m)",
  Ys: "Y Smooth (m)",
  Score: "Score",
  Support: "Support",
  Independent: "Independent",
  Prominence: "Prominence",
  LinkNames: "Links",
  Sources: "Sources",
  Peak: "Peak",
  min: "Min",
  max: "Max",
  Width: "Width (σ)",
  HalfPeak_m2: "Half-Peak (m²)",
  Directions: "Directions",
  MaxAngle_deg: "Max Angle (°)",
  NearbyCrossings: "Nearby Crossings",
  MaxAbsCorr: "Max |Corr|",
  A: "Source A",
  B: "Source B",
  Distance_m: "Distance (m)",
  Jaccard: "Jaccard",
  Shared: "Shared Links",
  Name: "Name",
  Median_m: "Median (m)",
  label: "Label",
  frames: "Frames",
  held_frames: "Held Frames",
  path_length_m: "Path (m)",
  start_xy: "Start XY",
  end_xy: "End XY",
  first_seen: "First Seen",
  last_seen: "Last Seen",
  Track: "Track",
  TrackId: "Track ID",
  Time: "Time",
  Velocity: "Velocity (m/s)",
  Direction: "Direction (°)",
  Confidence: "Confidence",
  Id: "ID",
  ID: "ID",
  VX: "VX",
  VY: "VY",
  Confirmed: "Confirmed",
  Measured: "Measured",
  Speed: "Speed (m/s)",
  First: "First Seen",
  Last: "Last Seen",
  Path_m: "Path (m)",
  Delay_s: "Delay (s)",
  Speed_mps: "Speed (m/s)",
  Missed: "Missed",
  Azimuth_deg: "Azimuth (°)",
  Range_m: "Range (m)",
  Stage: "Stage",
  Reason: "Reason",
  Seconds: "Duration (s)",
  index: "Index",
  level_0: "Level 1",
  level_1: "Level 2",
};

const ACRONYM_TOKENS = new Set(["id", "ip", "rssi", "tx", "rx", "sd", "snr", "ref", "empty", "person", "bssid", "ssid", "sha", "utc", "iqr", "mad", "z", "x", "y", "xy", "vx", "vy", "ok"]);

/**
 * Display-only English engineering column header for DataTable.
 * Leaves underlying row keys intact for sorting, filtering, and exports.
 */
export function formatEngineeringColumnHeader(col) {
  if (col === null || col === undefined) return "";
  const key = String(col);
  if (ENGLISH_COLUMN_HEADER_LABELS[key]) return ENGLISH_COLUMN_HEADER_LABELS[key];
  if (!key.includes("_")) return key;
  return key
    .split("_")
    .filter(Boolean)
    .map((part) => {
      const lower = part.toLowerCase();
      if (ACRONYM_TOKENS.has(lower)) return part.toUpperCase();
      if (/^(dbm|db|hz|khz|mhz|ghz|ms|mps)$/i.test(part)) return part;
      return part.charAt(0).toUpperCase() + part.slice(1);
    })
    .join(" ");
}

/**
 * Display-only translation of DataTable column headers.
 * Underlying row keys stay untouched for sorting, filtering, and exports.
 */
export function translateColumnHeader(col) {
  if (col === null || col === undefined) return "";
  const key = String(col);
  return COLUMN_HEADER_LABELS[key] || key;
}

export const FACT_KEY_LABELS = {
  links: "عدد الروابط",
  "Number of Sources": "عدد المصادر المكتشفة",
  "Mean Peak Score": "متوسط درجة القمم",
  "Support Links": "متوسط روابط الدعم",
  "Spatial Separation (m)": "متوسط الفصل المكاني (م)",
  "Min separation (m)": "أدنى فصل مكاني (م)",
  "Pairs < cluster radius": "أزواج دون نصف قطر التجميع",
  "Mean support Jaccard": "متوسط تشابه الدعم (Jaccard)",
  "False Positives": "إنذارات EMPTY الكاذبة",
  "Empty Detection Rate": "معدل كشف EMPTY",
  "Person Detection Rate": "معدل كشف PERSON",
  "Multi-peak windows": "نوافذ متعددة القمم",
  "Max simultaneous": "أقصى مصادر متزامنة",
  "Runtime (s)": "زمن التنفيذ (ث)",
  "Offline tracks": "المسارات غير المتصلة",
  "Confirmed online tracks": "المسارات اللحظية المؤكدة",
};

export function translateFactKey(key) {
  if (key === null || key === undefined) return "";
  const k = String(key);
  return FACT_KEY_LABELS[k] || translateColumnHeader(k);
}

const EXACT_MESSAGES = {
  "Administrator account already exists. Please sign in.":
    "حساب المسؤول موجود بالفعل. يرجى تسجيل الدخول.",
  "Invalid username or password": "اسم المستخدم أو كلمة المرور غير صحيحة.",
  "Invalid token subject": "موضوع رمز المصادقة غير صالح.",
  "Inactive or unknown user": "المستخدم غير نشط أو غير معروف.",
  "Invalid device credentials": "بيانات اعتماد الجهاز غير صالحة.",
  "Authentication token expired": "انتهت صلاحية رمز المصادقة؛ يرجى تسجيل الدخول مجدداً.",
  "Invalid authentication token": "رمز المصادقة غير صالح.",
  "Missing authentication token": "رمز المصادقة مفقود.",
  "Missing device authentication headers": "ترويسات مصادقة الجهاز مفقودة.",
  "Device not found": "الجهاز غير موجود.",
  "Device is offline": "الجهاز غير متصل حالياً.",
  "Session not found": "الجلسة غير موجودة.",
  "No receivers selected": "لم يتم تحديد أي أجهزة استقبال.",
  "Schema not found": "بنية البيانات غير موجودة.",
  "Schema version snapshot missing": "لقطة إصدار بنية البيانات مفقودة.",
  "Cannot edit a session while any recording is active. Stop recording first.":
    "لا يمكن تعديل الجلسة أثناء وجود تسجيل نشط. أوقف التسجيل أولاً.",
  "Device offline when stop requested": "كان الجهاز غير متصل عند طلب الإيقاف.",
  "Closed pending stop after reconnect confirmation":
    "تم إغلاق الإيقاف المعلق بعد تأكيد إعادة الاتصال.",
  "MQTT broker unavailable; command not published":
    "وسيط MQTT غير متاح؛ تعذّر نشر الأمر.",
  "Command acknowledgment timed out (execution status unknown)":
    "انتهت مهلة تأكيد استلام الأمر (حالة التنفيذ غير معروفة).",
  "Start command timed out": "انتهت مهلة أمر بدء التسجيل.",
  "Stop command timed out; device confirmation pending":
    "انتهت مهلة أمر الإيقاف؛ بانتظار تأكيد الجهاز.",
  "System default schemas cannot be deleted.":
    "لا يمكن حذف بنى البيانات الافتراضية للنظام.",
  "Schema is referenced by existing recording sessions and cannot be deleted.":
    "بنية البيانات مرتبطة بجلسات تسجيل حالية ولا يمكن حذفها.",
  "Field names within a schema must be unique":
    "يجب أن تكون أسماء الحقول داخل البنية فريدة.",
  "At least one output format must be selected":
    "يجب اختيار صيغة إخراج واحدة على الأقل.",
  "Uploaded file record not found": "سجل الملف المرفوع غير موجود.",
  "Configured storage destination root is not permitted.":
    "مسار التخزين المركزي المُعد غير مسموح به.",
  "Session folder name cannot contain path separators or '..'.":
    `لا يمكن أن يحتوي اسم مجلد الجلسة على فواصل مسار أو ${isolateLtr("..")}.`,
  "Filename pattern cannot contain path separators or '..'.":
    `لا يمكن أن يحتوي نمط اسم الملف على فواصل مسار أو ${isolateLtr("..")}.`,
  "Path traversal detected in destination path resolution.":
    "تم رصد محاولة تجاوز مسار غير مصرح بها.",
  "Invalid filename": "اسم الملف غير صالح.",
  "Staging file missing": "ملف التجهيز المؤقت مفقود على الخادم.",
  "Uploaded file data not found on server":
    "بيانات الملف المرفوع غير موجودة على الخادم.",
  "Offset must be non-negative": "يجب أن يكون موضع البداية غير سالب.",
  "Chunk exceeds declared total upload size or system limit":
    "يتجاوز الجزء الحجم الكلي المعلن أو الحد الأقصى للنظام.",
  "Upload not found or unauthorized": "عملية الرفع غير موجودة أو غير مصرح بها.",
  "Invalid media path": "مسار ملف الوسائط غير صالح.",
  "Media file not found": "ملف الوسائط غير موجود.",
  "Requested file is outside allowed storage directories.":
    "الملف المطلوب خارج مجلدات التخزين المسموح بها.",
  "Dataset file not found on disk.": "ملف البيانات غير موجود على القرص.",
  "Field required": "حقل مطلوب.",
};

const PATTERN_TRANSLATORS = [
  [
    /^Input should be greater than (.+)$/i,
    (m) => `يجب أن تكون القيمة أكبر من ${isolateLtr(m[1])}.`,
  ],
  [
    /^Input should be greater than or equal to (.+)$/i,
    (m) => `يجب أن تكون القيمة أكبر من أو تساوي ${isolateLtr(m[1])}.`,
  ],
  [
    /^Input should be less than (.+)$/i,
    (m) => `يجب أن تكون القيمة أقل من ${isolateLtr(m[1])}.`,
  ],
  [
    /^Input should be less than or equal to (.+)$/i,
    (m) => `يجب أن تكون القيمة أقل من أو تساوي ${isolateLtr(m[1])}.`,
  ],
  [
    /^String should have at least (\d+) characters?$/i,
    (m) => `يجب أن لا يقل النص عن ${isolateLtr(m[1])} أحرف.`,
  ],
  [
    /^String should have at most (\d+) characters?$/i,
    (m) => `يجب أن لا يتجاوز النص ${isolateLtr(m[1])} حرفاً.`,
  ],
  [
    /^Device '([^']+)' not found$/i,
    (m) => `الجهاز ${isolateLtr(m[1])} غير موجود.`,
  ],
  [
    /^Session '([^']+)' not found$/i,
    (m) => `الجلسة ${isolateLtr(m[1])} غير موجودة.`,
  ],
  [
    /^(?:Data )?Schema '([^']+)'(?: v(\d+))? not found\.?$/i,
    (m) =>
      m[2]
        ? `بنية البيانات ${isolateLtr(m[1])} (${isolateLtr(`v${m[2]}`)}) غير موجودة.`
        : `بنية البيانات ${isolateLtr(m[1])} غير موجودة.`,
  ],
  [
    /^Experiment '([^']+)' not found$/i,
    (m) => `التجربة ${isolateLtr(m[1])} غير موجودة.`,
  ],
  [
    /^Config '([^']+)' not found$/i,
    (m) => `ملف الإعدادات ${isolateLtr(m[1])} غير موجود.`,
  ],
  [
    /^Dataset '([^']+)' not found$/i,
    (m) => `مجموعة البيانات ${isolateLtr(m[1])} غير موجودة.`,
  ],
  [
    /^Run '([^']+)' not found$/i,
    (m) => `عملية المعالجة ${isolateLtr(m[1])} غير موجودة.`,
  ],
  [
    /^Stage '([^']+)' not found in run '([^']+)'$/i,
    (m) => `المرحلة ${isolateLtr(m[1])} غير موجودة في العملية ${isolateLtr(m[2])}.`,
  ],
  [
    /^Receiver '([^']+)' is not registered\.?$/i,
    (m) => `جهاز الاستقبال ${isolateLtr(m[1])} غير مسجل.`,
  ],
  [
    /^Receiver '([^']+)' is administratively disabled\.?$/i,
    (m) => `جهاز الاستقبال ${isolateLtr(m[1])} معطّل إدارياً.`,
  ],
  [
    /^Receiver '([^']+)' is currently offline\.?$/i,
    (m) => `جهاز الاستقبال ${isolateLtr(m[1])} غير متصل حالياً.`,
  ],
  [
    /^Receiver '([^']+)' has no valid Wi-Fi adapter reported\.?$/i,
    (m) => `جهاز الاستقبال ${isolateLtr(m[1])} لم يبلّغ عن محول Wi-Fi صالح.`,
  ],
  [
    /^Receiver '([^']+)' has no selected Wi-Fi networks\.?$/i,
    (m) => `جهاز الاستقبال ${isolateLtr(m[1])} لا يحتوي على شبكات Wi-Fi محددة.`,
  ],
  [
    /^Receiver '([^']+)' is already active in session '([^']+)'\.?$/i,
    (m) => `جهاز الاستقبال ${isolateLtr(m[1])} نشط بالفعل في الجلسة ${isolateLtr(m[2])}.`,
  ],
  [
    /^Offline receivers selected: ([^.]+)\..*$/i,
    (m) => `تم تحديد أجهزة استقبال غير متصلة: ${isolateLtr(m[1])}. انتظر إعادة الاتصال أو استبعد غير المتصلة.`,
  ],
  [
    /^(?:Another )?Schema named '([^']+)' already exists\.?$/i,
    (m) => `توجد بنية بيانات أخرى بالاسم ${isolateLtr(m[1])} بالفعل.`,
  ],
  [
    /^Directory '([^']+)' is outside configured allowed storage roots:.*$/i,
    (m) => `المجلد ${isolateLtr(m[1])} خارج مسارات التخزين المسموح بها.`,
  ],
  [
    /^Destination root '([^']+)' is not inside allowed storage directories\.?$/i,
    (m) => `مسار الوجهة ${isolateLtr(m[1])} ليس ضمن مجلدات التخزين المسموح بها.`,
  ],
  [
    /^Invalid filename pattern '([^']+)': (.+)$/i,
    (m) => `نمط اسم الملف ${isolateLtr(m[1])} غير صالح: ${isolateLtr(m[2])}`,
  ],
  [
    /^Unsupported filename pattern placeholder\(s\): ([^.]+)\.(?: Supported placeholders: ([^.]+)\.)?$/i,
    (m) =>
      m[2]
        ? `عناصر نائبة غير مدعومة في نمط اسم الملف: ${isolateLtr(m[1])}. المتاح: ${isolateLtr(m[2])}.`
        : `عناصر نائبة غير مدعومة في نمط اسم الملف: ${isolateLtr(m[1])}.`,
  ],
  [
    /^Transmitter ID '([^']+)' on receiver '([^']+)' is already mapped to BSSID '([^']+)'\. Refusing to silently reassign to '([^']+)'\.?$/i,
    (m) =>
      `معرف المرسل ${isolateLtr(m[1])} على الجهاز ${isolateLtr(m[2])} مرتبط بالفعل بالعنوان ${isolateLtr(m[3])}؛ تعذّر إعادة ربطه تلقائياً بالعنوان ${isolateLtr(m[4])}.`,
  ],
  [
    /^Checksum mismatch \(expected ([^,]+), got ([^)]+)\)$/i,
    (m) => `عدم تطابق البصمة ${isolateLtr("SHA-256")} (المتوقع ${isolateLtr(m[1])}، الفعلي ${isolateLtr(m[2])}).`,
  ],
  [
    /^Upload size (\d+) exceeds maximum limit of (\d+) bytes\.?$/i,
    (m) => `يتجاوز حجم الرفع (${isolateLtr(m[1])}) الحد الأقصى المسموح به (${isolateLtr(m[2])} بايت).`,
  ],
  [
    /^Unknown pipeline_id: (.+)$/i,
    (m) => `معرّف مسار المعالجة غير معروف: ${isolateLtr(m[1])}.`,
  ],
  // Activity log patterns
  [
    /^Command '([^']+)' \(([^)]+)\) to '([^']+)' timed out\.?$/i,
    (m) => `انتهت مهلة الأمر ${isolateLtr(m[1])} (${isolateLtr(m[2])}) إلى الجهاز ${isolateLtr(m[3])}.`,
  ],
  [
    /^Command '([^']+)' failed on '([^']+)': (.+)$/i,
    (m) => `فشل تنفيذ الأمر ${isolateLtr(m[1])} على الجهاز ${isolateLtr(m[2])}: ${translateSingleClause(m[3])}`,
  ],
  [
    /^Recording started on '([^']+)' \(session ([^)]+)\)\.?$/i,
    (m) => `بدأ التسجيل على الجهاز ${isolateLtr(m[1])} (الجلسة ${isolateLtr(m[2])}).`,
  ],
  [
    /^Recording stopped on '([^']+)' \((\d+) measurements\)\.?$/i,
    (m) => `توقف التسجيل على الجهاز ${isolateLtr(m[1])} (${isolateLtr(m[2])} عينة).`,
  ],
  [
    /^Upload failed on '([^']+)': (.+)$/i,
    (m) => `فشل الرفع من الجهاز ${isolateLtr(m[1])}: ${translateSingleClause(m[2])}`,
  ],
  [
    /^Error on '([^']+)': (.+)$/i,
    (m) => `خطأ في الجهاز ${isolateLtr(m[1])}: ${translateSingleClause(m[2])}`,
  ],
  [
    /^Receiver '([^']+)' \(([^)]+)\) registered and connected\.?$/i,
    (m) => `تم تسجيل واتصال جهاز الاستقبال ${isolateLtr(m[1])} (${isolateLtr(m[2])}).`,
  ],
  [
    /^Receiver '([^']+)' is back online\.?$/i,
    (m) => `عاد جهاز الاستقبال ${isolateLtr(m[1])} للاتصال.`,
  ],
  [
    /^Receiver '([^']+)' disconnected \(([^)]+)\)\.?$/i,
    (m) => `انقطع اتصال جهاز الاستقبال ${isolateLtr(m[1])} (${isolateLtr(m[2])}).`,
  ],
  [
    /^Receiver '([^']+)' marked offline \(heartbeat timeout\)\.?$/i,
    (m) => `تم وسم جهاز الاستقبال ${isolateLtr(m[1])} كغير متصل (انتهت مهلة النبضة).`,
  ],
  [
    /^Receiver '([^']+)' was unregistered by administrator\.?$/i,
    (m) => `ألغى المسؤول تسجيل جهاز الاستقبال ${isolateLtr(m[1])}.`,
  ],
  [
    /^Wi-Fi scan completed on '([^']+)': (\d+) networks discovered\.?$/i,
    (m) => `اكتمل مسح Wi-Fi على الجهاز ${isolateLtr(m[1])}: تم اكتشاف ${isolateLtr(m[2])} شبكة.`,
  ],
  [
    /^Uploaded '([^']+)' from '([^']+)' \((\d+) bytes, SHA-256 verified\)\.?$/i,
    (m) => `تم رفع الملف ${isolateLtr(m[1])} من الجهاز ${isolateLtr(m[2])} (${isolateLtr(m[3])} بايت، متحقق من ${isolateLtr("SHA-256")}).`,
  ],
  [
    /^Upload failed for '([^']+)' from '([^']+)': staging file missing\.?$/i,
    (m) => `فشل رفع الملف ${isolateLtr(m[1])} من الجهاز ${isolateLtr(m[2])}: ملف التجهيز مفقود.`,
  ],
  [
    /^Upload checksum failed for '([^']+)' from '([^']+)'\.?$/i,
    (m) => `فشل التحقق من بصمة الملف ${isolateLtr(m[1])} من الجهاز ${isolateLtr(m[2])}.`,
  ],
  [
    /^Upload failed \(([^)]+)\): (.+)$/i,
    (m) => `فشل رفع ${isolateLtr(m[1])}: ${translateSingleClause(m[2])}`,
  ],
  [
    /^Authentication failed \(HTTP (\d+)\):.*$/i,
    (m) => `فشل مصادقة الرفع (${isolateLtr(`HTTP ${m[1]}`)}): تحقّق من بيانات اعتماد الجهاز.`,
  ],
  [
    /^Authorization denied \(HTTP (\d+)\):.*$/i,
    (m) => `تم رفض صلاحية الرفع (${isolateLtr(`HTTP ${m[1]}`)}).`,
  ],
  [
    /^Upload rejected by controller \(HTTP (\d+)\): (.+)$/i,
    (m) => `رفضت وحدة التحكم الرفع (${isolateLtr(`HTTP ${m[1]}`)}): ${translateSingleClause(m[2])}`,
  ],
  [
    /^Local file missing for upload: (.+)$/i,
    (m) => `الملف المحلي للرفع مفقود: ${isolateLtr(m[1])}`,
  ],
];

const HAS_ARABIC_RE = /[\u0600-\u06FF]/;

function translateSingleClause(rawClause) {
  const clause = String(rawClause || "").trim();
  if (!clause) return "";

  if (EXACT_MESSAGES[clause]) {
    return EXACT_MESSAGES[clause];
  }

  for (const [re, formatter] of PATTERN_TRANSLATORS) {
    const match = clause.match(re);
    if (match) {
      return formatter(match);
    }
  }

  // Pydantic "field.path: message" prefix
  const locMatch = clause.match(/^([A-Za-z0-9_.-]+):\s+(.+)$/);
  if (locMatch) {
    const [, fieldPath, innerMsg] = locMatch;
    const translatedInner = translateSingleClause(innerMsg);
    if (translatedInner !== innerMsg) {
      return `${isolateLtr(fieldPath)}: ${translatedInner}`;
    }
  }

  // Already Arabic -> isolate embedded LTR technical tokens cleanly
  if (HAS_ARABIC_RE.test(clause)) {
    return isolateTechnicalTokens(clause);
  }

  // Unknown non-Arabic message -> preserve verbatim as safe fallback
  return clause;
}

/**
 * Translate backend errors, status/activity messages, and validation strings
 * into natural Arabic while preserving technical identifiers with Unicode LTR
 * isolation (\u2066...\u2069) and falling back cleanly for unknown messages.
 */
export function translateBackendMessage(message) {
  if (message === null || message === undefined) return "";
  const raw = String(message);
  if (!raw.trim()) return raw;

  const sep = raw.includes("؛ ") ? "؛ " : raw.includes("; ") ? "; " : null;
  if (sep) {
    const parts = raw.split(sep).map((p) => translateSingleClause(p));
    return parts.join("؛ ");
  }

  return translateSingleClause(raw);
}
