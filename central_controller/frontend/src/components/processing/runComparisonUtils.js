import { translatePipelineName, translateStageName } from "../../utils/arTranslator";
import { isConfigValueEqual } from "./configMetadata";

export function buildSchemaMap(pipelines = [], preferredPipelineId = "") {
  const map = {};
  const ordered = [...(pipelines || [])].sort((a, b) => {
    if (a.pipeline_id === preferredPipelineId) return 1;
    if (b.pipeline_id === preferredPipelineId) return -1;
    return 0;
  });
  for (const p of ordered) {
    for (const item of p?.schema || []) {
      if (item?.key) {
        map[item.key] = item;
      }
    }
  }
  return map;
}

export function getParamDisplayLabel(key, schemaMap = {}) {
  if (!key) return "";
  if (schemaMap[key]?.label) return schemaMap[key].label;
  if (key.startsWith("run_config.")) {
    const sid = key.slice("run_config.".length);
    return `تفعيل مرحلة: ${translateStageName(sid)}`;
  }
  if (key.startsWith("devices.")) {
    const dev = key.slice("devices.".length);
    return `إحداثيات الجهاز (${dev})`;
  }
  if (key.startsWith("cols.")) {
    const col = key.slice("cols.".length);
    return `تعيين عمود (${col})`;
  }
  return key;
}

export function flattenConfigObject(obj, prefix = "", out = {}) {
  if (!obj || typeof obj !== "object") return out;
  for (const [k, v] of Object.entries(obj)) {
    const fullKey = prefix ? `${prefix}.${k}` : k;
    if (v && typeof v === "object" && !Array.isArray(v)) {
      flattenConfigObject(v, fullKey, out);
    } else {
      out[fullKey] = v;
    }
  }
  return out;
}

export function formatConfigValue(val, present = true) {
  if (!present) return "غير مضمّن";
  if (val === null || val === undefined) return "None";
  if (typeof val === "boolean") return val ? "مفعّل (true)" : "معطّل (false)";
  if (typeof val === "number") {
    return Number.isFinite(val) ? Number(val).toFixed(4).replace(/\.?0+$/, "") : String(val);
  }
  if (Array.isArray(val)) return JSON.stringify(val);
  if (typeof val === "object") return JSON.stringify(val);
  return String(val);
}

export function computeConfigDiffRows(
  cfgA = {},
  cfgB = {},
  { pipelineAId = "", pipelineBId = "", pipelines = [], onlyDiffs = true } = {}
) {
  const flatA = flattenConfigObject(cfgA || {});
  const flatB = flattenConfigObject(cfgB || {});
  const schemaMapA = buildSchemaMap(pipelines, pipelineAId);
  const schemaMapB = buildSchemaMap(pipelines, pipelineBId);
  const mergedMap = { ...schemaMapB, ...schemaMapA };

  const allKeys = Array.from(new Set([...Object.keys(flatA), ...Object.keys(flatB)])).sort((a, b) => {
    const rank = (k) => {
      if (k.startsWith("devices.")) return 2;
      if (k.startsWith("run_config.")) return 3;
      return 1;
    };
    const ra = rank(a);
    const rb = rank(b);
    if (ra !== rb) return ra - rb;
    return a.localeCompare(b);
  });

  const rows = [];
  for (const key of allKeys) {
    const inA = Object.prototype.hasOwnProperty.call(flatA, key);
    const inB = Object.prototype.hasOwnProperty.call(flatB, key);
    const valA = inA ? flatA[key] : undefined;
    const valB = inB ? flatB[key] : undefined;
    const differs = !inA || !inB || !isConfigValueEqual(valA, valB);
    if (onlyDiffs && !differs) continue;
    rows.push({
      key,
      label: getParamDisplayLabel(key, mergedMap),
      unit: mergedMap[key]?.unit || "",
      inA,
      inB,
      valA,
      valB,
      formattedA: formatConfigValue(valA, inA),
      formattedB: formatConfigValue(valB, inB),
      differs,
    });
  }
  return rows;
}

export function computeNonDefaultOverrides(configSnapshot = {}, pipeline = null) {
  const defaults = pipeline?.defaults || {};
  const schemaMap = buildSchemaMap(pipeline ? [pipeline] : [], pipeline?.pipeline_id || "");
  const flatCfg = flattenConfigObject(configSnapshot || {});
  const flatDef = flattenConfigObject(defaults || {});

  const keys = Array.from(new Set([...Object.keys(flatCfg), ...Object.keys(flatDef)])).sort();
  const overrides = [];
  for (const key of keys) {
    // Skip default catalog devices that were intentionally excluded from scoped experiment devices
    if (key.startsWith("devices.") && !Object.prototype.hasOwnProperty.call(flatCfg, key)) {
      continue;
    }
    const inCfg = Object.prototype.hasOwnProperty.call(flatCfg, key);
    const inDef = Object.prototype.hasOwnProperty.call(flatDef, key);
    const curVal = inCfg ? flatCfg[key] : undefined;
    const defVal = inDef ? flatDef[key] : undefined;
    if (inCfg && (!inDef || !isConfigValueEqual(curVal, defVal))) {
      overrides.push({
        key,
        label: getParamDisplayLabel(key, schemaMap),
        unit: schemaMap[key]?.unit || "",
        currentFormatted: formatConfigValue(curVal, true),
        defaultFormatted: inDef ? formatConfigValue(defVal, true) : "غير معرف بالافتراضي",
      });
    }
  }
  return overrides;
}

export function computeInputFileParity(runA, runB) {
  if (!runA || !runB) return { sameExperiment: false, sameFiles: false, summaryAr: "" };
  const filesA = Array.isArray(runA.input_files) ? runA.input_files : [];
  const filesB = Array.isArray(runB.input_files) ? runB.input_files : [];
  const sig = (list) =>
    list
      .map((f) => `${f.filename || ""}::${f.sha256 || ""}::${f.row_count ?? ""}`)
      .sort()
      .join("|");
  const sameExp = runA.experiment_id === runB.experiment_id;
  const sameFiles = filesA.length === filesB.length && sig(filesA) === sig(filesB);
  let summaryAr = "";
  if (sameExp && sameFiles) {
    summaryAr = `نفس التجربة ونفس ملفات الإدخال (${filesA.length} ملفات متطابقة البصمة).`;
  } else if (sameExp) {
    summaryAr = `نفس التجربة لكن باختلاف مجموعة الملفات (${filesA.length} مقابل ${filesB.length}).`;
  } else {
    summaryAr = `تجربتان مختلفتان: ${runA.experiment_label || runA.experiment_id} مقابل ${runB.experiment_label || runB.experiment_id}.`;
  }
  return { sameExperiment: sameExp, sameFiles, summaryAr };
}

export function formatMetricNumber(val, { unit = "", decimals = 2, isPercent = false } = {}) {
  if (val === null || val === undefined || val === "") return "—";
  const num = Number(val);
  if (!Number.isFinite(num)) return String(val);
  const scaled = isPercent ? num * 100 : num;
  const str = Number.isInteger(scaled) && !isPercent ? String(scaled) : scaled.toFixed(decimals).replace(/\.?0+$/, "");
  if (isPercent) return `${str}%`;
  return unit ? `${str} ${unit}` : str;
}

export function formatMetricDelta(valA, valB, { unit = "", decimals = 2, isPercent = false } = {}) {
  if (valA === null || valA === undefined || valB === null || valB === undefined) {
    return { text: "—", sign: "na" };
  }
  const a = Number(valA);
  const b = Number(valB);
  if (!Number.isFinite(a) || !Number.isFinite(b)) {
    return { text: "—", sign: "na" };
  }
  const diff = (b - a) * (isPercent ? 100 : 1);
  if (Math.abs(diff) < 1e-9) {
    return { text: isPercent ? "0%" : unit ? `0 ${unit}` : "0", sign: "zero" };
  }
  const signPrefix = diff > 0 ? "+" : "";
  const formatted = Number.isInteger(diff) && !isPercent ? String(diff) : diff.toFixed(decimals).replace(/\.?0+$/, "");
  const suffix = isPercent ? "%" : unit ? ` ${unit}` : "";
  return {
    text: `${signPrefix}${formatted}${suffix}`,
    sign: diff > 0 ? "pos" : "neg",
  };
}

export function extractRunMetricsSnapshot(run, stagePayloads = {}) {
  if (!run) return {};
  const s = run.summary || {};
  const inputFiles = Array.isArray(run.input_files) ? run.input_files : [];
  const totalInputRows = inputFiles.reduce((acc, f) => acc + (Number(f.row_count) || 0), 0);

  if (run.pipeline_id === "pipeline_a_v5") {
    const autoParams = s.calibration?.auto_parameters || stagePayloads.calib?.auto_parameters || {};
    const gt = s.export?.ground_truth || stagePayloads.export?.ground_truth || null;
    return {
      pipeline_id: run.pipeline_id,
      duration_s: run.duration_seconds,
      input_files_count: inputFiles.length,
      raw_rows: s.load?.raw_rows ?? totalInputRows,
      prepared_rows: s.load?.prepared_rows ?? null,
      link_count: autoParams.link_count ?? null,
      blind_area_fraction: autoParams.blind_area_fraction ?? null,
      auto_W_s: autoParams.auto_W_s ?? null,
      max_z: s.z_scoring?.max_z ?? null,
      mean_total_evidence: s.z_scoring?.mean_total_evidence ?? null,
      total_frames: s.tracking?.total_frames ?? null,
      unique_persons: s.tracking?.unique_persons ?? null,
      median_people: s.tracking?.median_people ?? null,
      max_people: s.tracking?.max_people ?? null,
      gt_recall: gt?.within_1m_recall ?? null,
      gt_precision: gt?.within_1m_precision ?? null,
      gt_median_err: gt?.median_error_m ?? null,
    };
  }

  // Pipeline B
  const facts = s.summary || stagePayloads.finalReport?.facts || {};
  const assessment = s.assessment || {};
  const orig = assessment.Original || stagePayloads.orig?.metrics || {};
  const impr = assessment.Improved || stagePayloads.impr?.metrics || {};
  return {
    pipeline_id: run.pipeline_id,
    duration_s: run.duration_seconds,
    input_files_count: inputFiles.length,
    raw_rows: facts["الصفوف الخام"] ?? totalInputRows,
    clean_rows: facts["بعد التنظيف"] ?? null,
    valid_links: facts["روابط بمرجع وضوضاء صالحين"] ?? null,
    repeat_ratio: facts["نسبة التكرار في الخام"] ?? null,
    empty_false_alarm_rate: facts["إنذار كاذب · المعدل الأصلي"] ?? null,
    person_detection_rate: facts["كشف تغيّر · المعدل الأصلي"] ?? null,
    orig_sources: orig["Number of Sources"] ?? null,
    orig_peak_score: orig["Mean Peak Score"] ?? null,
    orig_sep_m: orig["Spatial Separation (m)"] ?? null,
    orig_false_positives: orig["False Positives"] ?? null,
    orig_person_rate: orig["Person Detection Rate"] ?? null,
    orig_multi_peak: orig["Multi-peak windows"] ?? null,
    orig_offline_tracks: orig["Offline tracks"] ?? null,
    orig_online_tracks: orig["Confirmed online tracks"] ?? null,
    impr_sources: impr["Number of Sources"] ?? null,
    impr_peak_score: impr["Mean Peak Score"] ?? null,
    impr_sep_m: impr["Spatial Separation (m)"] ?? null,
    impr_false_positives: impr["False Positives"] ?? null,
    impr_person_rate: impr["Person Detection Rate"] ?? null,
    impr_multi_peak: impr["Multi-peak windows"] ?? null,
    impr_offline_tracks: impr["Offline tracks"] ?? null,
    impr_online_tracks: impr["Confirmed online tracks"] ?? null,
  };
}

export function buildMetricsComparisonRows(runA, runB, stagePayloadsA = {}, stagePayloadsB = {}) {
  const mA = extractRunMetricsSnapshot(runA, stagePayloadsA);
  const mB = extractRunMetricsSnapshot(runB, stagePayloadsB);
  const samePipeline = runA?.pipeline_id && runA.pipeline_id === runB?.pipeline_id;

  const makeRow = (id, label, valA, valB, opts = {}) => {
    const delta = formatMetricDelta(valA, valB, opts);
    return {
      id,
      label,
      valA,
      valB,
      formattedA: formatMetricNumber(valA, opts),
      formattedB: formatMetricNumber(valB, opts),
      deltaText: delta.text,
      deltaSign: delta.sign,
    };
  };

  if (!samePipeline) {
    const linkA = mA.pipeline_id === "pipeline_a_v5" ? mA.link_count : mA.valid_links;
    const linkB = mB.pipeline_id === "pipeline_a_v5" ? mB.link_count : mB.valid_links;
    const tracksA =
      mA.pipeline_id === "pipeline_a_v5"
        ? mA.unique_persons
        : mA.impr_online_tracks ?? mA.orig_online_tracks ?? mA.impr_offline_tracks ?? mA.orig_offline_tracks;
    const tracksB =
      mB.pipeline_id === "pipeline_a_v5"
        ? mB.unique_persons
        : mB.impr_online_tracks ?? mB.orig_online_tracks ?? mB.impr_offline_tracks ?? mB.orig_offline_tracks;

    return {
      crossPipeline: true,
      pipelineALabel: translatePipelineName(runA?.pipeline_id),
      pipelineBLabel: translatePipelineName(runB?.pipeline_id),
      rows: [
        makeRow("duration_s", "زمن التنفيذ الإجمالي", mA.duration_s, mB.duration_s, { unit: "s", decimals: 2 }),
        makeRow("input_files", "عدد ملفات الإدخال", mA.input_files_count, mB.input_files_count, { decimals: 0 }),
        makeRow("raw_rows", "إجمالي الصفوف الخام", mA.raw_rows, mB.raw_rows, { decimals: 0 }),
        makeRow("links", "الروابط الفعالة / الصالحة", linkA, linkB, { decimals: 0 }),
        makeRow("tracks_or_persons", "الأشخاص / المسارات المؤكدة", tracksA, tracksB, { decimals: 0 }),
      ],
      metricsA: mA,
      metricsB: mB,
    };
  }

  if (runA.pipeline_id === "pipeline_a_v5") {
    return {
      crossPipeline: false,
      rows: [
        makeRow("duration_s", "زمن التنفيذ", mA.duration_s, mB.duration_s, { unit: "s", decimals: 2 }),
        makeRow("raw_rows", "الصفوف الخام", mA.raw_rows, mB.raw_rows, { decimals: 0 }),
        makeRow("prepared_rows", "الصفوف بعد التحضير", mA.prepared_rows, mB.prepared_rows, { decimals: 0 }),
        makeRow("link_count", "الروابط الفعالة", mA.link_count, mB.link_count, { decimals: 0 }),
        makeRow("blind_area", "المساحة العمياء (< رابطين)", mA.blind_area_fraction, mB.blind_area_fraction, { isPercent: true, decimals: 1 }),
        makeRow("max_z", "أقصى انحراف معياري (Max Z)", mA.max_z, mB.max_z, { decimals: 2 }),
        makeRow("mean_evidence", "متوسط الدليل الكلي", mA.mean_total_evidence, mB.mean_total_evidence, { decimals: 2 }),
        makeRow("total_frames", "عدد الإطارات", mA.total_frames, mB.total_frames, { decimals: 0 }),
        makeRow("unique_persons", "الأشخاص المؤكدون", mA.unique_persons, mB.unique_persons, { decimals: 0 }),
        makeRow("median_people", "وسيط الأشخاص المتزامنين", mA.median_people, mB.median_people, { decimals: 1 }),
        makeRow("max_people", "أقصى أشخاص متزامنين", mA.max_people, mB.max_people, { decimals: 0 }),
        makeRow("gt_recall", "الاسترجاع ضمن 1 م (GT)", mA.gt_recall, mB.gt_recall, { isPercent: true, decimals: 1 }),
        makeRow("gt_precision", "الدقة ضمن 1 م (GT)", mA.gt_precision, mB.gt_precision, { isPercent: true, decimals: 1 }),
        makeRow("gt_median_err", "وسيط الخطأ المكاني (GT)", mA.gt_median_err, mB.gt_median_err, { unit: "m", decimals: 3 }),
      ],
      metricsA: mA,
      metricsB: mB,
    };
  }

  return {
    crossPipeline: false,
    rows: [
      makeRow("duration_s", "زمن التنفيذ", mA.duration_s, mB.duration_s, { unit: "s", decimals: 2 }),
      makeRow("raw_rows", "الصفوف الخام", mA.raw_rows, mB.raw_rows, { decimals: 0 }),
      makeRow("clean_rows", "الصفوف بعد التنظيف", mA.clean_rows, mB.clean_rows, { decimals: 0 }),
      makeRow("valid_links", "روابط بمرجع وضوضاء صالحين", mA.valid_links, mB.valid_links, { decimals: 0 }),
      makeRow("repeat_ratio", "نسبة التكرار في الخام", mA.repeat_ratio, mB.repeat_ratio, { isPercent: true, decimals: 2 }),
      makeRow("empty_false_alarm", "إنذار كاذب (EMPTY)", mA.empty_false_alarm_rate, mB.empty_false_alarm_rate, { isPercent: true, decimals: 2 }),
      makeRow("person_det", "كشف تغيّر الإشارة (PERSON)", mA.person_detection_rate, mB.person_detection_rate, { isPercent: true, decimals: 2 }),
      makeRow("orig_sources", "Original · عدد المصادر", mA.orig_sources, mB.orig_sources, { decimals: 0 }),
      makeRow("orig_fp", "Original · إنذارات EMPTY الكاذبة", mA.orig_false_positives, mB.orig_false_positives, { decimals: 0 }),
      makeRow("orig_pdr", "Original · معدل كشف PERSON", mA.orig_person_rate, mB.orig_person_rate, { isPercent: true, decimals: 1 }),
      makeRow("orig_peak", "Original · متوسط درجة القمم", mA.orig_peak_score, mB.orig_peak_score, { decimals: 3 }),
      makeRow("impr_sources", "Improved · عدد المصادر", mA.impr_sources, mB.impr_sources, { decimals: 0 }),
      makeRow("impr_fp", "Improved · إنذارات EMPTY الكاذبة", mA.impr_false_positives, mB.impr_false_positives, { decimals: 0 }),
      makeRow("impr_pdr", "Improved · معدل كشف PERSON", mA.impr_person_rate, mB.impr_person_rate, { isPercent: true, decimals: 1 }),
      makeRow("impr_peak", "Improved · متوسط درجة القمم", mA.impr_peak_score, mB.impr_peak_score, { decimals: 3 }),
      makeRow("impr_sep", "Improved · الفصل المكاني", mA.impr_sep_m, mB.impr_sep_m, { unit: "m", decimals: 2 }),
      makeRow("impr_offline", "Improved · المسارات غير المتصلة", mA.impr_offline_tracks, mB.impr_offline_tracks, { decimals: 0 }),
      makeRow("impr_online", "Improved · المسارات اللحظية المؤكدة", mA.impr_online_tracks, mB.impr_online_tracks, { decimals: 0 }),
    ],
    metricsA: mA,
    metricsB: mB,
  };
}
