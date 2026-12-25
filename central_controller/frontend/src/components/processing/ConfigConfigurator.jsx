import React, { useEffect, useMemo, useRef, useState } from "react";
import { Building2, CheckCircle2, ChevronDown, ChevronUp, Copy, GitCompare, Plus, RotateCcw, Save, SlidersHorizontal, Trash2, Upload, Wand2 } from "lucide-react";
import { translateBackendMessage, translatePipelineName, translateStageName } from "../../utils/arTranslator";
import { HeatmapCanvas } from "./HeatmapCanvas";
import { ConfirmModal } from "../ConfirmModal";
import { Modal } from "../Modal";
import { SignalTimelineSelector } from "./SignalTimelineSelector";
import {
  countModifiedRunConfigStages,
  getConfigModifiedSummary,
  getParamDefaultValue,
  isAdvancedParam,
  isParamModified,
  resetDevicesToDefaults,
} from "./configMetadata";

function isCompleteNumericDraft(raw, integer) {
  const trimmed = raw.trim();
  if (!trimmed) return false;
  if (integer) return /^-?\d+$/.test(trimmed);
  if (trimmed.endsWith(".")) return false;
  return /^-?(?:\d+(?:\.\d+)?|\.\d+)$/.test(trimmed);
}

export function DraftNumberInput({
  value,
  onCommit,
  nullable = false,
  integer = false,
  className = "input mono",
  style,
  placeholder,
  disabled = false,
}) {
  const [draft, setDraft] = useState(null);
  const lastPropRef = useRef(value);

  useEffect(() => {
    if (value !== lastPropRef.current) {
      lastPropRef.current = value;
      setDraft(null);
    }
  }, [value]);

  const displayValue =
    draft !== null ? draft : value === null || value === undefined ? "" : String(value);

  return (
    <input
      type="text"
      inputMode={integer ? "numeric" : "decimal"}
      dir="ltr"
      className={className}
      style={style}
      disabled={disabled}
      placeholder={placeholder}
      value={displayValue}
      onChange={(e) => {
        const raw = e.target.value;
        setDraft(raw);
        const trimmed = raw.trim();
        if (nullable && trimmed === "") {
          lastPropRef.current = null;
          onCommit(null);
          return;
        }
        if (isCompleteNumericDraft(raw, integer)) {
          const parsed = integer ? parseInt(trimmed, 10) : parseFloat(trimmed);
          if (Number.isFinite(parsed)) {
            lastPropRef.current = parsed;
            onCommit(parsed);
          }
        }
      }}
      onBlur={() => {
        if (draft === null) return;
        const trimmed = draft.trim();
        if (nullable && trimmed === "") {
          lastPropRef.current = null;
          onCommit(null);
        } else if (isCompleteNumericDraft(draft, integer) || (!integer && /^-?\d+\.$/.test(trimmed))) {
          const parsed = integer ? parseInt(trimmed, 10) : parseFloat(trimmed);
          if (Number.isFinite(parsed)) {
            lastPropRef.current = parsed;
            onCommit(parsed);
          }
        }
        setDraft(null);
      }}
    />
  );
}

function parsePositiveFloatList(raw) {
  return String(raw || "")
    .split(/[,،]+/)
    .map((s) => s.trim())
    .filter(Boolean)
    .map((s) => Number(s))
    .filter((n) => Number.isFinite(n) && n > 0);
}

function DraftFloatListInput({ value, onCommit, className = "input mono", style }) {
  const serializedProp = JSON.stringify(Array.isArray(value) ? value : []);
  const [draft, setDraft] = useState(null);
  const lastPropKeyRef = useRef(serializedProp);

  useEffect(() => {
    if (serializedProp !== lastPropKeyRef.current) {
      lastPropKeyRef.current = serializedProp;
      setDraft(null);
    }
  }, [serializedProp]);

  const displayValue = draft !== null ? draft : Array.isArray(value) ? value.join(", ") : "";

  return (
    <input
      type="text"
      dir="ltr"
      className={className}
      style={style}
      value={displayValue}
      onChange={(e) => {
        const raw = e.target.value;
        setDraft(raw);
        const trimmed = raw.trim();
        if (!trimmed || trimmed.endsWith(",") || trimmed.endsWith("،") || trimmed.endsWith(".")) {
          return;
        }
        const tokens = raw.split(/[,،]+/).map((s) => s.trim()).filter(Boolean);
        if (tokens.length === 0) return;
        const allValid = tokens.every((t) => /^(?:\d+(?:\.\d+)?|\.\d+)$/.test(t) && Number(t) > 0);
        if (allValid) {
          const parsed = tokens.map((t) => Number(t));
          lastPropKeyRef.current = JSON.stringify(parsed);
          onCommit(parsed);
        }
      }}
      onBlur={() => {
        if (draft === null) return;
        const parsed = parsePositiveFloatList(draft);
        if (parsed.length > 0) {
          lastPropKeyRef.current = JSON.stringify(parsed);
          onCommit(parsed);
        }
        setDraft(null);
      }}
    />
  );
}

const SECTION_LABELS = {
  experiment: "إعدادات التجربة والفترات الزمنية",
  geometry: "هندسة الغرفة ومواقع الأجهزة",
  signal: "معالجة الإشارة والنوافذ",
  detection: "كشف التغيّر والعتبات",
  localization: "التوطين المشترك (V5)",
  original_loc: "التوطين الأصلي (Original Method)",
  improved_loc: "التوطين المقترح متعدد المصادر (Improved Method)",
  tracking: "التتبع وإدارة الهوية (V5)",
  offline_tracking: "التتبع غير المتصل (Offline Tracking)",
  online_tracking: "التتبع اللحظي السببي (Online Kalman)",
  sonar: "العرض القطبي (Sonar)",
  execution: "وضع التنفيذ والمراحل (RUN_CONFIG)",
  auto: "معاملات محسوبة تلقائياً بواسطة الخوارزمية (للقراءة فقط)",
};

function getNested(obj, path) {
  return path.split(".").reduce((acc, k) => (acc && acc[k] !== undefined ? acc[k] : undefined), obj);
}

function setNested(obj, path, value) {
  const copy = structuredClone(obj);
  const parts = path.split(".");
  let cur = copy;
  for (let i = 0; i < parts.length - 1; i++) {
    if (!cur[parts[i]] || typeof cur[parts[i]] !== "object") cur[parts[i]] = {};
    cur = cur[parts[i]];
  }
  cur[parts[parts.length - 1]] = value;
  return copy;
}

function DeviceCoordinatesEditor({
  devices = {},
  roomLength = 5,
  roomWidth = 8,
  detectedTransmitters = [],
  detectedReceivers = [],
  onSyncFromData = null,
  onChange,
}) {
  const [newName, setNewName] = useState("");
  const safeDevices = devices || {};
  const entries = Object.entries(safeDevices);

  const isTxDevice = (name) =>
    (detectedTransmitters || []).includes(name) ||
    (!(detectedReceivers || []).includes(name) && /^tx/i.test(name));

  const updateCoord = (name, axisIdx, numVal) => {
    const next = structuredClone(safeDevices);
    const cur = Array.isArray(next[name]) ? [...next[name]] : [0, 0];
    cur[axisIdx] = numVal;
    next[name] = cur;
    onChange(next);
  };

  const removeDev = (name) => {
    const next = structuredClone(safeDevices);
    delete next[name];
    onChange(next);
  };

  const addDev = () => {
    const clean = newName.trim().toUpperCase();
    if (!clean || safeDevices[clean]) return;
    onChange({ ...safeDevices, [clean]: [0, 0] });
    setNewName("");
  };

  return (
    <div className="grid-2" style={{ alignItems: "start" }}>
      <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        <div className="table-wrap" style={{ maxHeight: 330, overflowY: "auto" }}>
          <table>
            <thead>
              <tr>
                <th>الجهاز</th>
                <th>النوع</th>
                <th>X (م)</th>
                <th>Y (م)</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {entries.length === 0 ? (
                <tr>
                  <td colSpan={5} className="field-hint" style={{ textAlign: "center", padding: 14 }}>
                    لا توجد أجهزة مستخلصة من البيانات المحددة حالياً. اختر تجربة أو حدد ملفات قياس أو أضف جهازاً يدوياً.
                  </td>
                </tr>
              ) : (
                entries.map(([name, coords]) => {
                  const tx = isTxDevice(name);
                  return (
                    <tr key={name}>
                      <td className="mono" dir="ltr" style={{ fontWeight: 700 }}>{name}</td>
                      <td>
                        <span className={`badge ${tx ? "badge-warning" : "badge-info"}`}>
                          {tx ? "مرسل TX" : "مستقبل RX"}
                        </span>
                      </td>
                      <td>
                        <DraftNumberInput
                          className="input mono"
                          style={{ width: 82, padding: "4px 6px" }}
                          value={coords?.[0] ?? 0}
                          onCommit={(v) => updateCoord(name, 0, v)}
                        />
                      </td>
                      <td>
                        <DraftNumberInput
                          className="input mono"
                          style={{ width: 82, padding: "4px 6px" }}
                          value={coords?.[1] ?? 0}
                          onCommit={(v) => updateCoord(name, 1, v)}
                        />
                      </td>
                      <td>
                        <button type="button" className="btn btn-sm btn-ghost" onClick={() => removeDev(name)} title="حذف" aria-label={`حذف ${name}`}>
                          <Trash2 size={13} />
                        </button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          <input
            className="input mono"
            dir="ltr"
            style={{ flex: "1 1 150px" }}
            placeholder="مثلاً TX1 أو RX1"
            aria-label="اسم الجهاز الجديد"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
          />
          <button type="button" className="btn btn-sm" onClick={addDev}>
            <Plus size={13} /> إضافة جهاز
          </button>
          {onSyncFromData && (
            <button
              type="button"
              className="btn btn-sm"
              onClick={onSyncFromData}
              title="استعادة قائمة الأجهزة المستخلصة من البيانات المرفوعة أو ملفات الاستقبال المحددة"
            >
              <RotateCcw size={13} /> مزامنة من البيانات
            </button>
          )}
        </div>
      </div>
      <HeatmapCanvas
        roomLength={Number(roomLength) || 5}
        roomWidth={Number(roomWidth) || 8}
        devices={devices}
        txDevices={detectedTransmitters}
        title="معاينة هندسة الغرفة والأجهزة"
        height={330}
      />
    </div>
  );
}

export function ConfigConfigurator({
  pipeline,
  config,
  onChange,
  savedConfigs,
  selectedConfigId,
  onSelectConfig,
  onSaveConfig,
  onRestoreDefaults,
  onValidate,
  validationResult,
  experiment,
  selectedFiles = null,
  detectedDeviceInfo,
  onSyncDevices,
  groundTruthInfo,
  savedGroundTruthFiles = [],
  onSelectSavedGroundTruth = null,
  onUploadGroundTruth,
  onClearGroundTruth,
  roomProfiles = [],
  selectedRoomProfileId = "",
  onSelectRoomProfile = null,
  onLoadRoomProfile = null,
  onSaveRoomProfile = null,
  onUpdateRoomProfile = null,
  onDuplicateRoomProfile = null,
  onDeleteRoomProfile = null,
  requestedSection = null,
}) {
  const [activeSection, setActiveSection] = useState("experiment");
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [saveModalOpen, setSaveModalOpen] = useState(false);
  const [compareModalOpen, setCompareModalOpen] = useState(false);
  const [compareIdA, setCompareIdA] = useState("");
  const [compareIdB, setCompareIdB] = useState("");
  const [presetName, setPresetName] = useState("");
  const [presetDesc, setPresetDesc] = useState("");
  const [presetExpScoped, setPresetExpScoped] = useState(true);
  const [roomSaveModalOpen, setRoomSaveModalOpen] = useState(false);
  const [roomProfileName, setRoomProfileName] = useState("");
  const [roomProfileDesc, setRoomProfileDesc] = useState("");
  const [roomIncludePresets, setRoomIncludePresets] = useState(true);
  const [applyRoomPresets, setApplyRoomPresets] = useState(true);
  const [confirmDeleteRoomOpen, setConfirmDeleteRoomOpen] = useState(false);
  const [roomActionBusy, setRoomActionBusy] = useState(false);

  const schema = pipeline?.schema || [];
  const stages = pipeline?.stages || [];

  const sections = useMemo(() => {
    const order = [];
    for (const p of schema) {
      if (!order.includes(p.section)) order.push(p.section);
    }
    return order;
  }, [schema]);

  const currentSection = sections.includes(activeSection) ? activeSection : sections[0] || "experiment";
  const sectionParams = schema.filter((p) => p.section === currentSection);
  const essentialSectionParams = useMemo(
    () => sectionParams.filter((p) => !isAdvancedParam(p)),
    [sectionParams]
  );
  const advancedSectionParams = useMemo(
    () => sectionParams.filter((p) => isAdvancedParam(p)),
    [sectionParams]
  );
  const modifiedSummary = useMemo(
    () => getConfigModifiedSummary(pipeline, config),
    [pipeline, config]
  );
  const runConfigModifiedCount = useMemo(
    () => (pipeline?.pipeline_id === "pipeline_b_comprehensive" ? countModifiedRunConfigStages(config, pipeline?.defaults) : 0),
    [pipeline, config]
  );
  const effectiveSelectedFiles = useMemo(
    () =>
      Array.isArray(selectedFiles)
        ? selectedFiles
        : (experiment?.files || []).filter((f) => f.row_count > 0).map((f) => f.file_path),
    [selectedFiles, experiment]
  );

  useEffect(() => {
    if (requestedSection?.section && sections.includes(requestedSection.section)) {
      setActiveSection(requestedSection.section);
    }
  }, [requestedSection?.section, requestedSection?.ts, sections]);

  const safeRoomProfiles = Array.isArray(roomProfiles) ? roomProfiles : [];
  const selectedRoomProfile = safeRoomProfiles.find((r) => r.profile_id === selectedRoomProfileId) || null;
  const hasRoomProfileActions = Boolean(onSaveRoomProfile || onLoadRoomProfile || safeRoomProfiles.length > 0);

  const autoFillFromExperiment = () => {
    if (!experiment?.time_min_local || !experiment?.time_max_local) return;
    const t0 = new Date(experiment.time_min_local.replace(" ", "T"));
    const t1 = new Date(experiment.time_max_local.replace(" ", "T"));
    const durMs = Math.max(1000, t1.getTime() - t0.getTime());
    const fmtDateTime = (ms) => {
      const d = new Date(ms);
      const pad = (n) => String(n).padStart(2, "0");
      return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
    };
    const fmtHMS = (ms) => fmtDateTime(ms).slice(11);
    const fmtDay = (ms) => fmtDateTime(ms).slice(0, 10);

    const statusOk = experiment.recommended_status_ok || config.status_ok;
    if (pipeline.pipeline_id === "pipeline_a_v5") {
      const splitMs = t0.getTime() + durMs * 0.5;
      onChange({
        ...config,
        status_ok: statusOk,
        reference_start: fmtDateTime(t0.getTime()),
        reference_end: fmtDateTime(splitMs),
        analyze_start: fmtDateTime(splitMs),
        analyze_end: fmtDateTime(t1.getTime() + 1000),
      });
    } else {
      const rEnd = t0.getTime() + durMs * 0.4;
      const eEnd = t0.getTime() + durMs * 0.55;
      onChange({
        ...config,
        status_ok: statusOk,
        day: fmtDay(t0.getTime()),
        ref_start: fmtHMS(t0.getTime()),
        ref_end: fmtHMS(rEnd),
        empty_start: fmtHMS(rEnd),
        empty_end: fmtHMS(eEnd),
        person_start: fmtHMS(eEnd),
        person_end: fmtHMS(t1.getTime() + 1000),
      });
    }
  };

  const resetSingleField = (p) => {
    const defVal = getParamDefaultValue(p, pipeline?.defaults);
    if (p.type === "devices") {
      const curDevs = getNested(config, p.key) || {};
      onChange(setNested(config, p.key, resetDevicesToDefaults(curDevs, defVal)));
      return;
    }
    onChange(setNested(config, p.key, structuredClone(defVal)));
  };

  const renderModifiedControls = (p, modified) => {
    if (!modified) return null;
    return (
      <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
        <span className="badge badge-info">معدّل</span>
        <button
          type="button"
          className="btn btn-sm btn-ghost field-reset-btn"
          onClick={() => resetSingleField(p)}
          title="إعادة هذا المعامل إلى القيمة الافتراضية"
          aria-label={`إعادة ${p.label} للافتراضي`}
        >
          <RotateCcw size={11} /> افتراضي
        </button>
      </span>
    );
  };

  const renderField = (p) => {
    const val = getNested(config, p.key);
    const modified = isParamModified(p, config, pipeline?.defaults);
    if (p.auto_calculated) {
      return (
        <div key={p.key} className="kv-item" style={{ borderStyle: "dashed" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
            <span className="field-label">{p.label}</span>
            <span className="badge badge-info">تلقائي</span>
          </div>
          <div className="field-hint">{p.description}</div>
          {p.unit && <div className="mono field-hint" dir="ltr">الوحدة: {p.unit}</div>}
        </div>
      );
    }

    if (p.type === "devices") {
      return (
        <div key={p.key} className={modified ? "field-modified" : undefined} style={{ gridColumn: "1 / -1" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 6 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <div className="field-label">{p.label}</div>
              {renderModifiedControls(p, modified)}
            </div>
            {detectedDeviceInfo && (
              <span className="badge badge-neutral mono">
                الأجهزة في البيانات المحددة: {detectedDeviceInfo.all?.length || 0} (TX: {detectedDeviceInfo.transmitters?.length || 0} · RX: {detectedDeviceInfo.receivers?.length || 0})
              </span>
            )}
          </div>
          <div className="field-hint" style={{ marginBottom: 8 }}>{p.description}</div>
          <DeviceCoordinatesEditor
            devices={val || {}}
            roomLength={config.room_length}
            roomWidth={config.room_width}
            detectedTransmitters={detectedDeviceInfo?.transmitters || []}
            detectedReceivers={detectedDeviceInfo?.receivers || []}
            onSyncFromData={onSyncDevices}
            onChange={(nextDevs) => onChange(setNested(config, p.key, nextDevs))}
          />
        </div>
      );
    }

    if (p.type === "point") {
      const pt = Array.isArray(val) ? val : [0, 0];
      return (
        <div key={p.key} className={`field-group ${modified ? "field-modified" : ""}`}>
          <div className="field-header-row">
            <label className="field-label">
              {p.label} {p.unit ? <span className="field-hint mono" dir="ltr">({p.unit})</span> : null}
            </label>
            {renderModifiedControls(p, modified)}
          </div>
          <div style={{ display: "flex", gap: 6 }}>
            <DraftNumberInput
              className="input mono"
              value={pt[0] ?? 0}
              onCommit={(v) => onChange(setNested(config, p.key, [v, pt[1] ?? 0]))}
            />
            <DraftNumberInput
              className="input mono"
              value={pt[1] ?? 0}
              onCommit={(v) => onChange(setNested(config, p.key, [pt[0] ?? 0, v]))}
            />
          </div>
          <div className="field-hint">{p.description} (الافتراضي: {JSON.stringify(p.default)})</div>
        </div>
      );
    }

    if (p.type === "boolean") {
      return (
        <div key={p.key} className={`kv-item ${modified ? "field-modified" : ""}`}>
          <div className="field-header-row">
            <label style={{ display: "flex", alignItems: "center", gap: 8, cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={Boolean(val)}
                onChange={(e) => onChange(setNested(config, p.key, e.target.checked))}
              />
              <span className="field-label">{p.label}</span>
            </label>
            {renderModifiedControls(p, modified)}
          </div>
          <div className="field-hint">{p.description}</div>
        </div>
      );
    }

    if (p.type === "select") {
      return (
        <div key={p.key} className={`field-group ${modified ? "field-modified" : ""}`}>
          <div className="field-header-row">
            <label className="field-label">{p.label}</label>
            {renderModifiedControls(p, modified)}
          </div>
          <select
            className="select mono"
            value={val ?? p.default}
            onChange={(e) => onChange(setNested(config, p.key, e.target.value))}
          >
            {(p.options || []).map((opt) => (
              <option key={opt} value={opt}>{opt}</option>
            ))}
          </select>
          <div className="field-hint">{p.description} (الافتراضي: {p.default})</div>
        </div>
      );
    }

    if (p.type === "float_list") {
      return (
        <div key={p.key} className={`field-group ${modified ? "field-modified" : ""}`}>
          <div className="field-header-row">
            <label className="field-label">{p.label}</label>
            {renderModifiedControls(p, modified)}
          </div>
          <DraftFloatListInput
            className="input mono"
            value={val}
            onCommit={(parsed) => onChange(setNested(config, p.key, parsed))}
          />
          <div className="field-hint">{p.description}</div>
        </div>
      );
    }

    const isNum = p.type === "integer" || p.type === "float" || p.type === "float_nullable";
    return (
      <div key={p.key} className={`field-group ${modified ? "field-modified" : ""}`}>
        <div className="field-header-row">
          <label className="field-label">
            {p.label}{" "}
            {p.unit ? <span className="field-hint mono" dir="ltr">[{p.unit}]</span> : null}{" "}
            {p.required && <span style={{ color: "var(--danger)" }}>*</span>}
          </label>
          {renderModifiedControls(p, modified)}
        </div>
        {isNum ? (
          <DraftNumberInput
            value={val}
            nullable={p.type === "float_nullable"}
            integer={p.type === "integer"}
            className="input mono"
            placeholder={p.type === "float_nullable" ? "اختياري (فارغ = None)" : ""}
            onCommit={(parsed) => onChange(setNested(config, p.key, parsed))}
          />
        ) : (
          <input
            type="text"
            dir={p.type === "datetime" ? "ltr" : undefined}
            className={`input ${p.type === "datetime" ? "mono" : ""}`}
            value={val === null || val === undefined ? "" : val}
            onChange={(e) => onChange(setNested(config, p.key, e.target.value))}
          />
        )}
        <div className="field-hint">
          {p.description} · الافتراضي: <span className="mono" dir="ltr">{p.default === null ? "None" : String(p.default)}</span>
          {p.min !== null && p.max !== null ? <> · النطاق <span className="mono" dir="ltr">[{p.min} .. {p.max}]</span></> : ""}
        </div>
      </div>
    );
  };

  // Config diff helper
  const diffRows = useMemo(() => {
    if (!compareModalOpen || !compareIdA || !compareIdB) return [];
    const cfgA = savedConfigs.find((c) => c.config_id === compareIdA)?.config || {};
    const cfgB = savedConfigs.find((c) => c.config_id === compareIdB)?.config || {};
    const flatten = (obj, prefix = "", out = {}) => {
      for (const [k, v] of Object.entries(obj || {})) {
        const key = prefix ? `${prefix}.${k}` : k;
        if (v && typeof v === "object" && !Array.isArray(v)) flatten(v, key, out);
        else out[key] = JSON.stringify(v);
      }
      return out;
    };
    const fa = flatten(cfgA);
    const fb = flatten(cfgB);
    const keys = Array.from(new Set([...Object.keys(fa), ...Object.keys(fb)])).sort();
    return keys.filter((k) => fa[k] !== fb[k]).map((k) => ({ key: k, a: fa[k] ?? "—", b: fb[k] ?? "—" }));
  }, [compareModalOpen, compareIdA, compareIdB, savedConfigs]);

  return (
    <div className="card" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div className="card-header" style={{ marginBottom: 0 }}>
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <h3 className="card-title">إعدادات الخوارزمية والثوابت — {translatePipelineName(pipeline?.pipeline_id, pipeline?.name)}</h3>
            <span className={`badge ${modifiedSummary.totalModified > 0 ? "badge-info" : "badge-neutral"}`}>
              {modifiedSummary.totalModified > 0
                ? `${modifiedSummary.totalModified} معامل معدّل عن الافتراضي`
                : "القيم الافتراضية"}
            </span>
          </div>
          <div className="card-subtitle">
            المصدر المرجعي: <span className="mono" dir="ltr">{pipeline?.notebook_source}</span> · تحكم كامل عبر الموقع دون تعديل الكود
          </div>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
          <select
            className="select"
            aria-label="اختيار إعداد محفوظ"
            style={{ width: 240 }}
            value={selectedConfigId || ""}
            onChange={(e) => onSelectConfig(e.target.value)}
          >
            <option value="">-- اختيار إعداد محفوظ --</option>
            {savedConfigs.map((c) => (
              <option key={c.config_id} value={c.config_id}>
                {c.name} {c.is_default ? "(افتراضي)" : ""}
              </option>
            ))}
          </select>
          <button type="button" className="btn btn-sm" onClick={() => setSaveModalOpen(true)}>
            <Save size={13} /> حفظ إعداد
          </button>
          <button
            type="button"
            className="btn btn-sm"
            disabled={savedConfigs.length < 2}
            onClick={() => {
              setCompareIdA(savedConfigs[0]?.config_id || "");
              setCompareIdB(savedConfigs[1]?.config_id || "");
              setCompareModalOpen(true);
            }}
          >
            <GitCompare size={13} /> مقارنة إعدادين
          </button>
          <button type="button" className="btn btn-sm" onClick={onRestoreDefaults}>
            <RotateCcw size={13} /> استعادة الافتراضي
          </button>
          <button type="button" className="btn btn-sm btn-primary" onClick={onValidate}>
            <CheckCircle2 size={13} /> فحص الإعدادات
          </button>
        </div>
      </div>

      {/* Quick Room Profile selector in Processing Config */}
      {hasRoomProfileActions && (
        <div className="section-block" style={{ flexDirection: "row", flexWrap: "wrap", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <span className="field-label" style={{ display: "inline-flex", alignItems: "center", gap: 6, margin: 0 }}>
              <Building2 size={14} /> ملفات تعريف الغرف:
            </span>
            <select
              className="select"
              aria-label="اختيار ملف تعريف غرفة"
              style={{ width: 220 }}
              value={selectedRoomProfileId}
              onChange={(e) => {
                const pid = e.target.value;
                onSelectRoomProfile?.(pid);
                if (pid && onLoadRoomProfile) {
                  onLoadRoomProfile(pid, applyRoomPresets);
                }
              }}
            >
              <option value="">-- اختيار ملف غرفة محفوظ --</option>
              {safeRoomProfiles.map((rp) => (
                <option key={rp.profile_id} value={rp.profile_id}>
                  {rp.name} ({rp.room_length}×{rp.room_width} م)
                </option>
              ))}
            </select>
            {selectedRoomProfile && onLoadRoomProfile && (
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => onLoadRoomProfile(selectedRoomProfile.profile_id, applyRoomPresets)}
              >
                تحميل الغرفة
              </button>
            )}
          </div>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
            {onSaveRoomProfile && (
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => {
                  setRoomProfileName("");
                  setRoomProfileDesc("");
                  setRoomSaveModalOpen(true);
                }}
              >
                <Save size={13} /> حفظ كملف غرفة
              </button>
            )}
            {selectedRoomProfile && onDuplicateRoomProfile && (
              <button
                type="button"
                className="btn btn-sm"
                disabled={roomActionBusy}
                onClick={async () => {
                  setRoomActionBusy(true);
                  try {
                    await onDuplicateRoomProfile(selectedRoomProfile.profile_id);
                  } finally {
                    setRoomActionBusy(false);
                  }
                }}
              >
                <Copy size={13} /> نسخ الغرفة
              </button>
            )}
            {selectedRoomProfile && onDeleteRoomProfile && (
              <button
                type="button"
                className="btn btn-sm btn-ghost"
                disabled={roomActionBusy}
                onClick={() => setConfirmDeleteRoomOpen(true)}
                title="حذف ملف الغرفة المحدد"
                aria-label="حذف ملف الغرفة المحدد"
              >
                <Trash2 size={13} /> حذف
              </button>
            )}
          </div>
        </div>
      )}

      {/* Experiment period quick-fill & Ground Truth upload */}
      <div className="section-block" style={{ flexDirection: "row", flexWrap: "wrap", justifyContent: "space-between", alignItems: "center" }}>
        <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
          <button
            type="button"
            className="btn btn-sm"
            disabled={!experiment?.time_min_local}
            onClick={autoFillFromExperiment}
            title="تعبئة أوقات الفترات تلقائياً من النطاق الزمني الفعلي لملفات التجربة"
          >
            <Wand2 size={13} /> مواءمة الفترات مع وقت التجربة الفعلي
          </button>
          {experiment?.time_min_local && (
            <span className="field-hint mono">
              النطاق الفعلي: {experiment.time_min_local} → {experiment.time_max_local} · Status مقترح: {experiment.recommended_status_ok}
            </span>
          )}
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          {Array.isArray(savedGroundTruthFiles) && savedGroundTruthFiles.length > 0 && onSelectSavedGroundTruth && (
            <select
              className="select"
              aria-label="ملفات Ground Truth المحفوظة"
              style={{ width: 220 }}
              value={groundTruthInfo?.ground_truth_path || ""}
              onChange={(e) => onSelectSavedGroundTruth(e.target.value)}
            >
              <option value="">-- اختيار مرجع محفوظ ({savedGroundTruthFiles.length}) --</option>
              {savedGroundTruthFiles.map((gt) => (
                <option key={gt.ground_truth_path} value={gt.ground_truth_path}>
                  {gt.filename} ({gt.rows} صف)
                </option>
              ))}
            </select>
          )}
          <label className="btn btn-sm" style={{ cursor: "pointer" }}>
            <Upload size={13} /> {groundTruthInfo ? `مرجع: ${groundTruthInfo.filename}` : "رفع ملف Ground Truth (اختياري)"}
            <input
              type="file"
              accept=".csv"
              style={{ display: "none" }}
              onChange={(e) => {
                if (e.target.files?.[0]) onUploadGroundTruth(e.target.files[0]);
                e.target.value = "";
              }}
            />
          </label>
          {groundTruthInfo && (
            <button type="button" className="btn btn-sm btn-ghost" onClick={onClearGroundTruth}>
              إزالة
            </button>
          )}
        </div>
      </div>

      {validationResult && (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          {validationResult.errors?.map((err, i) => (
            <div key={i} className="alert alert-danger">{translateBackendMessage(err)}</div>
          ))}
          {validationResult.warnings?.map((w, i) => (
            <div key={i} className="alert alert-warning">{translateBackendMessage(w)}</div>
          ))}
          {validationResult.valid && !validationResult.warnings?.length && (
            <div className="alert alert-success">الإعدادات صالحة ومتوافقة مع التجربة المختارة.</div>
          )}
        </div>
      )}

      {/* Section tabs */}
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap", borderBottom: "1px solid var(--border-color)", paddingBottom: 10 }}>
        {sections.map((sec) => {
          const secModCount = modifiedSummary.modifiedBySection[sec] || 0;
          return (
            <button
              key={sec}
              type="button"
              className={`btn btn-sm ${currentSection === sec ? "btn-primary" : ""}`}
              onClick={() => setActiveSection(sec)}
            >
              <span>{SECTION_LABELS[sec] || sec}</span>
              {secModCount > 0 && (
                <span className="badge badge-info mono" style={{ padding: "1px 6px", fontSize: 10.5 }}>
                  {secModCount}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* Execution mode + stage toggles for Pipeline B when in execution section */}
      {currentSection === "execution" && pipeline?.pipeline_id === "pipeline_b_comprehensive" && (
        <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <div className="form-grid">{sectionParams.map(renderField)}</div>
          <div className={`section-block ${runConfigModifiedCount > 0 ? "field-modified" : ""}`}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
              <div className="section-title">
                المراحل المفعّلة (RUN_CONFIG)
                {config.mode !== "custom" && <span className="badge badge-info">يتبع الوضع: {config.mode}</span>}
                {runConfigModifiedCount > 0 && <span className="badge badge-info">{runConfigModifiedCount} معدّل</span>}
              </div>
              {runConfigModifiedCount > 0 && (
                <button
                  type="button"
                  className="btn btn-sm btn-ghost field-reset-btn"
                  onClick={() => onChange({ ...config, run_config: structuredClone(pipeline?.defaults?.run_config || {}) })}
                >
                  <RotateCcw size={11} /> استعادة المراحل الافتراضية
                </button>
              )}
            </div>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))", gap: 8 }}>
              {stages
                .filter((st) => st.id !== "final_report")
                .map((st) => {
                  const checked = Boolean(config.run_config?.[st.id]);
                  const defChecked = Boolean(pipeline?.defaults?.run_config?.[st.id]);
                  const stageModified = checked !== defChecked;
                  return (
                    <label
                      key={st.id}
                      style={{
                        display: "flex",
                        alignItems: "center",
                        gap: 8,
                        fontSize: 12.5,
                        cursor: config.mode === "custom" ? "pointer" : "not-allowed",
                        opacity: config.mode === "custom" ? 1 : 0.65,
                        fontWeight: stageModified ? 600 : 400,
                      }}
                    >
                      <input
                        type="checkbox"
                        disabled={config.mode !== "custom"}
                        checked={checked}
                        onChange={(e) => {
                          const nextRc = { ...(config.run_config || {}), [st.id]: e.target.checked };
                          onChange({ ...config, run_config: nextRc });
                        }}
                      />
                      <span>
                        {st.order}. {translateStageName(st.id, st.name)}
                      </span>
                    </label>
                  );
                })}
            </div>
          </div>
        </div>
      )}

      {currentSection !== "execution" && (
        <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          {currentSection === "experiment" && (
            <SignalTimelineSelector
              experiment={experiment}
              selectedFiles={effectiveSelectedFiles}
              pipelineId={pipeline?.pipeline_id}
              config={config}
              onCommitIntervals={(patch) => onChange({ ...config, ...patch })}
            />
          )}
          {currentSection === "geometry" && hasRoomProfileActions && (
            <div className="section-block" style={{ gap: 10 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
                <div>
                  <div className="section-title" style={{ marginBottom: 2 }}>إدارة ملفات تعريف الغرف في محرر الهندسة</div>
                  <div className="field-hint">
                    احفظ أبعاد الغرفة ومواقع أجهزة TX/RX (والمعاملات الاختيارية) لإعادة استخدامها عبر الجلسات والتشغيلات.
                  </div>
                </div>
                <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12.5, cursor: "pointer" }}>
                  <input
                    type="checkbox"
                    checked={applyRoomPresets}
                    onChange={(e) => setApplyRoomPresets(e.target.checked)}
                  />
                  <span>تطبيق المعاملات الاختيارية المرفقة عند التحميل</span>
                </label>
              </div>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                <select
                  className="select"
                  aria-label="ملف الغرفة في محرر الهندسة"
                  style={{ minWidth: 230 }}
                  value={selectedRoomProfileId}
                  onChange={(e) => onSelectRoomProfile?.(e.target.value)}
                >
                  <option value="">-- اختر ملف غرفة --</option>
                  {safeRoomProfiles.map((rp) => (
                    <option key={rp.profile_id} value={rp.profile_id}>
                      {rp.name} ({rp.room_length}×{rp.room_width} م · {Object.keys(rp.devices || {}).length} أجهزة)
                    </option>
                  ))}
                </select>
                {selectedRoomProfile && onLoadRoomProfile && (
                  <button
                    type="button"
                    className="btn btn-sm btn-primary"
                    onClick={() => onLoadRoomProfile(selectedRoomProfile.profile_id, applyRoomPresets)}
                  >
                    تطبيق على الغرفة الحالية
                  </button>
                )}
                {selectedRoomProfile && onUpdateRoomProfile && (
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={roomActionBusy}
                    onClick={async () => {
                      setRoomActionBusy(true);
                      try {
                        await onUpdateRoomProfile(selectedRoomProfile.profile_id, roomIncludePresets);
                      } finally {
                        setRoomActionBusy(false);
                      }
                    }}
                  >
                    <Save size={13} /> تحديث الملف المحدد
                  </button>
                )}
                {onSaveRoomProfile && (
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => {
                      setRoomProfileName("");
                      setRoomProfileDesc("");
                      setRoomSaveModalOpen(true);
                    }}
                  >
                    <Plus size={13} /> حفظ كملف جديد
                  </button>
                )}
              </div>
              {selectedRoomProfile && (
                <div className="field-hint" style={{ fontSize: 12 }}>
                  الملف المحدد: <strong>{selectedRoomProfile.name}</strong>
                  {selectedRoomProfile.description ? ` — ${selectedRoomProfile.description}` : ""}
                  {" · "}
                  <span className="mono" dir="ltr">
                    {selectedRoomProfile.room_length}×{selectedRoomProfile.room_width}m (cell={selectedRoomProfile.cell_size}m)
                  </span>
                </div>
              )}
            </div>
          )}
          {essentialSectionParams.length > 0 ? (
            <>
              <div className="form-grid">{essentialSectionParams.map(renderField)}</div>
              {advancedSectionParams.length > 0 && (() => {
                const advModCount = advancedSectionParams.filter((p) => modifiedSummary.modifiedKeys.has(p.key)).length;
                return (
                  <>
                    <div className="advanced-toggle-bar">
                      <button
                        type="button"
                        className="btn btn-sm"
                        aria-expanded={showAdvanced}
                        onClick={() => setShowAdvanced((v) => !v)}
                      >
                        <SlidersHorizontal size={13} />
                        <span>{showAdvanced ? "إخفاء الإعدادات المتقدمة" : "إعدادات متقدمة"}</span>
                        <span className="badge badge-neutral mono">{advancedSectionParams.length}</span>
                        {advModCount > 0 && <span className="badge badge-info">{advModCount} معدّل</span>}
                        {showAdvanced ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                      </button>
                    </div>
                    {showAdvanced && (
                      <div className="advanced-params-panel">
                        <div className="field-hint">معاملات متقدمة — تعديلها اختياري ويُحفظ مع لقطة التشغيل</div>
                        <div className="form-grid">{advancedSectionParams.map(renderField)}</div>
                      </div>
                    )}
                  </>
                );
              })()}
            </>
          ) : (
            <div className="form-grid">{sectionParams.map(renderField)}</div>
          )}
        </div>
      )}

      {saveModalOpen && (
        <Modal
          title="حفظ إعدادات المعالجة"
          onClose={() => setSaveModalOpen(false)}
          footer={
            <>
              <button type="button" className="btn" onClick={() => setSaveModalOpen(false)}>إلغاء</button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={!presetName.trim()}
                onClick={async () => {
                  await onSaveConfig({
                    name: presetName.trim(),
                    description: presetDesc.trim(),
                    experiment_id: presetExpScoped ? experiment?.experiment_id || null : null,
                  });
                  setSaveModalOpen(false);
                  setPresetName("");
                  setPresetDesc("");
                }}
              >
                <Save size={14} /> حفظ
              </button>
            </>
          }
        >
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <div className="field-group">
              <label className="field-label">اسم الإعداد</label>
              <input className="input" value={presetName} onChange={(e) => setPresetName(e.target.value)} placeholder="مثلاً: إعداد الغرفة الصغيرة 5×8" />
            </div>
            <div className="field-group">
              <label className="field-label">وصف (اختياري)</label>
              <input className="input" value={presetDesc} onChange={(e) => setPresetDesc(e.target.value)} />
            </div>
            {experiment && (
              <label style={{ display: "flex", alignItems: "center", gap: 8, cursor: "pointer" }}>
                <input type="checkbox" checked={presetExpScoped} onChange={(e) => setPresetExpScoped(e.target.checked)} />
                <span>ربط هذا الإعداد بالتجربة الحالية ({experiment.name})</span>
              </label>
            )}
          </div>
        </Modal>
      )}

      {compareModalOpen && (
        <Modal title="مقارنة إعدادين محفوظين" onClose={() => setCompareModalOpen(false)} maxWidth={760}>
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <div className="grid-2">
              <select className="select" aria-label="الإعداد الأول للمقارنة" value={compareIdA} onChange={(e) => setCompareIdA(e.target.value)}>
                {savedConfigs.map((c) => (
                  <option key={c.config_id} value={c.config_id}>{c.name}</option>
                ))}
              </select>
              <select className="select" aria-label="الإعداد الثاني للمقارنة" value={compareIdB} onChange={(e) => setCompareIdB(e.target.value)}>
                {savedConfigs.map((c) => (
                  <option key={c.config_id} value={c.config_id}>{c.name}</option>
                ))}
              </select>
            </div>
            {diffRows.length === 0 ? (
              <div className="field-hint">لا توجد فروق بين الإعدادين المختارين.</div>
            ) : (
              <div className="table-wrap" style={{ maxHeight: 360, overflowY: "auto" }}>
                <table>
                  <thead>
                    <tr>
                      <th>المعامل</th>
                      <th>الإعداد الأول</th>
                      <th>الإعداد الثاني</th>
                    </tr>
                  </thead>
                  <tbody>
                    {diffRows.map((d) => (
                      <tr key={d.key}>
                        <td className="mono" dir="ltr">{d.key}</td>
                        <td className="mono" dir="ltr">{d.a}</td>
                        <td className="mono" dir="ltr">{d.b}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </Modal>
      )}

      {roomSaveModalOpen && (
        <Modal
          title="حفظ ملف تعريف غرفة جديد"
          onClose={() => setRoomSaveModalOpen(false)}
          footer={
            <>
              <button type="button" className="btn" onClick={() => setRoomSaveModalOpen(false)}>إلغاء</button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={!roomProfileName.trim() || roomActionBusy}
                onClick={async () => {
                  setRoomActionBusy(true);
                  try {
                    const ok = await onSaveRoomProfile?.({
                      name: roomProfileName.trim(),
                      description: roomProfileDesc.trim(),
                      includePresets: roomIncludePresets,
                    });
                    if (ok !== false) {
                      setRoomSaveModalOpen(false);
                      setRoomProfileName("");
                      setRoomProfileDesc("");
                    }
                  } finally {
                    setRoomActionBusy(false);
                  }
                }}
              >
                <Save size={14} /> حفظ ملف الغرفة
              </button>
            </>
          }
        >
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <div className="field-group">
              <label className="field-label" htmlFor="room-profile-name-input">اسم ملف الغرفة</label>
              <input
                id="room-profile-name-input"
                className="input"
                value={roomProfileName}
                onChange={(e) => setRoomProfileName(e.target.value)}
                placeholder="مثلاً: قاعة المختبر 5×8"
              />
            </div>
            <div className="field-group">
              <label className="field-label" htmlFor="room-profile-desc-input">وصف (اختياري)</label>
              <input
                id="room-profile-desc-input"
                className="input"
                value={roomProfileDesc}
                onChange={(e) => setRoomProfileDesc(e.target.value)}
                placeholder="توزيع المرسلات والمستقبلات على الجدران"
              />
            </div>
            <div className="field-hint mono" dir="ltr">
              الأبعاد الحالية: {config?.room_length ?? 5}×{config?.room_width ?? 8}m · cell={config?.cell_size ?? 1}m · أجهزة: {Object.keys(config?.devices || {}).length}
            </div>
            <label style={{ display: "flex", alignItems: "center", gap: 8, cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={roomIncludePresets}
                onChange={(e) => setRoomIncludePresets(e.target.checked)}
              />
              <span>تضمين المعاملات الاختيارية المرفقة (pixel, spatial_sigma, min_valid_links, sonar_origin)</span>
            </label>
          </div>
        </Modal>
      )}

      <ConfirmModal
        open={confirmDeleteRoomOpen}
        title="حذف ملف تعريف الغرفة"
        message={
          selectedRoomProfile
            ? `هل تريد حذف ملف الغرفة «${selectedRoomProfile.name}» نهائياً؟ لن تتأثر التشغيلات السابقة.`
            : ""
        }
        confirmLabel="حذف نهائياً"
        variant="danger"
        busy={roomActionBusy}
        onConfirm={async () => {
          if (!selectedRoomProfile) return;
          setRoomActionBusy(true);
          try {
            await onDeleteRoomProfile?.(selectedRoomProfile.profile_id);
            setConfirmDeleteRoomOpen(false);
          } finally {
            setRoomActionBusy(false);
          }
        }}
        onCancel={() => setConfirmDeleteRoomOpen(false)}
      />
    </div>
  );
}
