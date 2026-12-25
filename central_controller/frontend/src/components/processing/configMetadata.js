export const ADVANCED_PARAM_KEYS = new Set([
  // Shared metadata & schema adaptation flags
  "tz",
  "auto_adapt_receiver_schema",
  "normalize_device_ids",
  "resolve_bssid_from_session",
  "page_size",
  "revision",
  "cell_size",
  // Pipeline A advanced parameters
  "rssi_max",
  "p1",
  "p0",
  "max_sources_limit",
  "generate_animation",
  // Pipeline B signal & detection advanced parameters
  "min_readings",
  "alpha",
  "sigma_floor",
  "z_floor",
  "attenuation_only",
  // Pipeline B Original Localization advanced parameters
  "support_weight",
  "local_radius",
  "peak_level",
  "peak_margin",
  "min_peak_floor",
  "cluster_radius",
  "min_separation",
  "suppress_gain",
  "min_relative_score",
  "den_reg",
  "min_cluster_windows",
  // Pipeline B Improved Localization advanced parameters
  "improved.soft_cap",
  "improved.gain",
  "improved.separation",
  "improved.prominence",
  "improved.radius",
  "improved.min_support",
  "improved.min_independent",
  "improved.angle_deg",
  "improved.cross_m",
  "improved.corr_limit",
  "improved.target_hz",
  "improved.adapt",
  "improved.sensitivity_floor",
  "improved.components",
  "improved.nmf_iterations",
  "improved.gt_gate_m",
  "improved.sigma_values",
  // Pipeline B Tracking & Sonar advanced parameters
  "max_gap",
  "smooth_window",
  "move_threshold",
  "meas_std",
  "accel_std",
  "vel_decay",
  "miss_limit",
  "trail_len",
  "arrow_seconds",
  "sonar_trail",
  "sonar_lead",
  "sonar_sweep_deg",
  "generate_animations",
]);

export function getNestedValue(obj, path) {
  return String(path || "")
    .split(".")
    .reduce((acc, k) => (acc && acc[k] !== undefined ? acc[k] : undefined), obj);
}

export function setNestedValue(obj, path, value) {
  const copy = structuredClone(obj || {});
  const parts = String(path || "").split(".");
  let cur = copy;
  for (let i = 0; i < parts.length - 1; i++) {
    if (!cur[parts[i]] || typeof cur[parts[i]] !== "object") cur[parts[i]] = {};
    cur = cur[parts[i]];
  }
  cur[parts[parts.length - 1]] = value;
  return copy;
}

export function isAdvancedParam(param) {
  return Boolean(param?.auto_calculated || ADVANCED_PARAM_KEYS.has(param?.key));
}

export function isConfigValueEqual(a, b) {
  if (a === b) return true;
  if (a === null || a === undefined || b === null || b === undefined) {
    return (a ?? null) === (b ?? null);
  }
  if (typeof a === "number" && typeof b === "number") {
    return Number.isNaN(a) && Number.isNaN(b) ? true : Math.abs(a - b) <= 1e-12;
  }
  if (Array.isArray(a) || Array.isArray(b)) {
    if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false;
    return a.every((item, idx) => isConfigValueEqual(item, b[idx]));
  }
  if (typeof a === "object" && typeof b === "object") {
    const ka = Object.keys(a).sort();
    const kb = Object.keys(b).sort();
    if (ka.length !== kb.length) return false;
    return ka.every((k, i) => k === kb[i] && isConfigValueEqual(a[k], b[k]));
  }
  return String(a) === String(b);
}

export function isDevicesMapModified(devicesVal, defaultDevices) {
  if (!devicesVal || typeof devicesVal !== "object") return false;
  const defaults = defaultDevices && typeof defaultDevices === "object" ? defaultDevices : {};
  for (const [devId, coords] of Object.entries(devicesVal)) {
    const defCoords = defaults[devId];
    if (!defCoords) {
      return true;
    }
    if (!isConfigValueEqual(coords, defCoords)) {
      return true;
    }
  }
  return false;
}

export function getParamDefaultValue(param, pipelineDefaults = {}) {
  if (param?.default !== undefined) return param.default;
  return getNestedValue(pipelineDefaults, param?.key);
}

export function isParamModified(param, config = {}, pipelineDefaults = {}) {
  if (!param || param.auto_calculated) return false;
  const val = getNestedValue(config, param.key);
  if (val === undefined) return false;
  const defVal = getParamDefaultValue(param, pipelineDefaults);
  if (param.type === "devices") {
    return isDevicesMapModified(val, defVal);
  }
  return !isConfigValueEqual(val, defVal);
}

export function countModifiedRunConfigStages(config = {}, pipelineDefaults = {}) {
  const cur = config?.run_config;
  const def = pipelineDefaults?.run_config;
  if (!cur || !def) return 0;
  let count = 0;
  for (const k of Object.keys(def)) {
    if (Boolean(cur[k]) !== Boolean(def[k])) count += 1;
  }
  return count;
}

export function getConfigModifiedSummary(pipeline, config = {}) {
  const schema = pipeline?.schema || [];
  const defaults = pipeline?.defaults || {};
  const modifiedBySection = {};
  const modifiedKeys = new Set();
  let totalModified = 0;

  for (const p of schema) {
    if (isParamModified(p, config, defaults)) {
      modifiedKeys.add(p.key);
      modifiedBySection[p.section] = (modifiedBySection[p.section] || 0) + 1;
      totalModified += 1;
    }
  }

  if (pipeline?.pipeline_id === "pipeline_b_comprehensive") {
    const rcDiff = countModifiedRunConfigStages(config, defaults);
    if (rcDiff > 0) {
      modifiedBySection.execution = (modifiedBySection.execution || 0) + rcDiff;
      totalModified += rcDiff;
    }
  }

  return { totalModified, modifiedBySection, modifiedKeys };
}

export function resetDevicesToDefaults(currentDevices = {}, defaultDevices = {}) {
  const next = {};
  const defs = defaultDevices && typeof defaultDevices === "object" ? defaultDevices : {};
  for (const devId of Object.keys(currentDevices || {})) {
    next[devId] = Array.isArray(defs[devId]) && defs[devId].length === 2 ? [...defs[devId]] : [0, 0];
  }
  return next;
}
