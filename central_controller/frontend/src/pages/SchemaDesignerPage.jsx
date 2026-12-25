import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  Check,
  Copy,
  Database,
  Eye,
  History,
  Lock,
  Plus,
  Save,
  Trash2,
} from "lucide-react";
import { apiRequest } from "../api/client";
import { AlertBanner } from "../components/AlertBanner";
import { ConfirmModal } from "../components/ConfirmModal";
import { Modal } from "../components/Modal";
import { useNotice } from "../hooks/useNotice";
import { copyToClipboard, formatDateTime } from "../utils/formatters";

const DATA_TYPES = [
  { value: "String", label: "نص (String)" },
  { value: "Integer", label: "عدد صحيح (Integer)" },
  { value: "Float", label: "عدد عشري (Float)" },
  { value: "Boolean", label: "منطقي (Boolean)" },
  { value: "Date", label: "تاريخ (Date)" },
  { value: "DateTime", label: "تاريخ ووقت (DateTime)" },
  { value: "UUID", label: "معرف UUID" },
  { value: "JSON", label: "بيانات JSON" },
];

const SOURCE_TYPES = [
  { value: "system", label: "النظام (system)" },
  { value: "wifi", label: "الواي فاي (wifi)" },
  { value: "session", label: "الجلسة (session)" },
  { value: "custom", label: "مخصص (custom)" },
];

function buildSchemaSnapshot(name, description, fields, outputFormats) {
  return JSON.stringify({
    name: name || "",
    description: description || "",
    fields: fields || [],
    outputFormats: outputFormats || [],
  });
}

export function SchemaDesignerPage({ schemas, onRefresh }) {
  const [selectedId, setSelectedId] = useState(schemas[0]?.schema_id || "");
  const [isNew, setIsNew] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [fields, setFields] = useState([]);
  const [outputFormats, setOutputFormats] = useState(["CSV"]);
  const [baselineSnapshot, setBaselineSnapshot] = useState("");
  const [pendingNav, setPendingNav] = useState(null);
  const [preview, setPreview] = useState(null);
  const [previewTab, setPreviewTab] = useState("CSV");
  const [versions, setVersions] = useState(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [busyAction, setBusyAction] = useState("");
  const [copiedPreview, setCopiedPreview] = useState(false);
  const loadedIdRef = useRef("");
  const loadedVersionRef = useRef(null);
  const { notice, clearNotice, showError, showSuccess } = useNotice();

  const currentSnapshot = useMemo(
    () => buildSchemaSnapshot(name, description, fields, outputFormats),
    [name, description, fields, outputFormats]
  );
  const isDirty = baselineSnapshot !== "" && currentSnapshot !== baselineSnapshot;

  useEffect(() => {
    if (!selectedId && schemas.length > 0 && !isNew) {
      setSelectedId(schemas[0].schema_id);
    }
  }, [schemas, selectedId, isNew]);

  useEffect(() => {
    if (isNew) return;
    const sc = schemas.find((s) => s.schema_id === selectedId);
    if (!sc) return;
    const selectionChanged = loadedIdRef.current !== sc.schema_id;
    const versionChanged = loadedVersionRef.current !== sc.version;
    if (!selectionChanged && (isDirty || !versionChanged)) {
      return;
    }
    const nextFields = JSON.parse(JSON.stringify(sc.fields));
    const nextFormats = [...sc.output_formats];
    const nextDesc = sc.description || "";
    loadedIdRef.current = sc.schema_id;
    loadedVersionRef.current = sc.version;
    setName(sc.name);
    setDescription(nextDesc);
    setFields(nextFields);
    setOutputFormats(nextFormats);
    setBaselineSnapshot(buildSchemaSnapshot(sc.name, nextDesc, nextFields, nextFormats));
    if (selectionChanged) {
      setPreview(null);
    }
  }, [selectedId, schemas, isNew, isDirty]);

  const applyNewSchemaDraft = () => {
    const defaultName = "بنية RSSI مخصصة";
    const defaultFormats = ["CSV"];
    const defaultFields = [
      { name: "Timestamp", label: "الطابع الزمني", data_type: "DateTime", required: true, default_value: null, description: "Measurement timestamp", format: "iso8601_ms", constraints: {}, source_type: "system", source_key: "timestamp", is_mandatory: true },
      { name: "Session_ID", label: "معرف الجلسة", data_type: "UUID", required: true, default_value: null, description: "Session ID", format: null, constraints: {}, source_type: "session", source_key: "session_id", is_mandatory: true },
      { name: "Recording_ID", label: "معرف التسجيل", data_type: "UUID", required: true, default_value: null, description: "Recording ID", format: null, constraints: {}, source_type: "session", source_key: "recording_id", is_mandatory: true },
      { name: "Receiver_ID", label: "معرف الاستقبال", data_type: "String", required: true, default_value: null, description: "Receiver ID", format: null, constraints: {}, source_type: "session", source_key: "receiver_id", is_mandatory: true },
      { name: "BSSID", label: "عنوان BSSID", data_type: "String", required: true, default_value: null, description: "AP BSSID", format: null, constraints: {}, source_type: "wifi", source_key: "bssid", is_mandatory: true },
      { name: "RSSI_dBm", label: "قوة الإشارة (dBm)", data_type: "Float", required: false, default_value: null, description: "Signal strength", format: null, constraints: {}, source_type: "wifi", source_key: "rssi_dbm", is_mandatory: true },
    ];
    loadedIdRef.current = "";
    loadedVersionRef.current = null;
    setIsNew(true);
    setSelectedId("");
    setName(defaultName);
    setDescription("");
    setOutputFormats(defaultFormats);
    setFields(defaultFields);
    setBaselineSnapshot(buildSchemaSnapshot(defaultName, "", defaultFields, defaultFormats));
    setPreview(null);
    clearNotice();
  };

  const startNewSchema = () => {
    if (isDirty) {
      setPendingNav({ type: "new" });
      return;
    }
    applyNewSchemaDraft();
  };

  const addField = () => {
    setFields((prev) => [
      ...prev,
      {
        name: `Custom_Field_${prev.length + 1}`,
        label: `حقل مخصص ${prev.length + 1}`,
        data_type: "String",
        required: false,
        default_value: "",
        description: "",
        format: null,
        constraints: {},
        source_type: "custom",
        source_key: "",
        is_mandatory: false,
      },
    ]);
  };

  const updateField = (idx, patch) => {
    setFields((prev) => prev.map((f, i) => (i === idx ? { ...f, ...patch } : f)));
  };

  const moveField = (idx, dir) => {
    const target = idx + dir;
    if (target < 0 || target >= fields.length) return;
    setFields((prev) => {
      const next = [...prev];
      const [item] = next.splice(idx, 1);
      next.splice(target, 0, item);
      return next;
    });
  };

  const removeField = (idx) => {
    if (fields[idx]?.is_mandatory) return;
    setFields((prev) => prev.filter((_, i) => i !== idx));
  };

  const toggleFormat = (fmt) => {
    setOutputFormats((prev) =>
      prev.includes(fmt) ? (prev.length > 1 ? prev.filter((f) => f !== fmt) : prev) : [...prev, fmt]
    );
  };

  const buildPayload = () => ({
    name: name.trim(),
    description,
    output_formats: outputFormats,
    fields: fields.map((f) => ({
      ...f,
      source_key: f.source_key || null,
      format: f.format || null,
      default_value: f.default_value === "" ? null : f.default_value,
    })),
  });

  const handlePreview = async () => {
    clearNotice();
    setBusyAction("preview");
    try {
      const res = await apiRequest("/api/schemas/preview", {
        method: "POST",
        body: JSON.stringify(buildPayload()),
      });
      setPreview(res);
    } catch (err) {
      showError(err.message);
    } finally {
      setBusyAction("");
    }
  };

  const handleSave = async () => {
    clearNotice();
    setBusyAction("save");
    try {
      let saved;
      if (isNew) {
        saved = await apiRequest("/api/schemas", {
          method: "POST",
          body: JSON.stringify(buildPayload()),
        });
        setIsNew(false);
        setSelectedId(saved.schema_id);
      } else {
        saved = await apiRequest(`/api/schemas/${selectedId}`, {
          method: "PUT",
          body: JSON.stringify(buildPayload()),
        });
      }
      loadedIdRef.current = saved.schema_id;
      loadedVersionRef.current = saved.version;
      const savedFields = JSON.parse(JSON.stringify(saved.fields || fields));
      const savedFormats = [...(saved.output_formats || outputFormats)];
      const savedDesc = saved.description || "";
      setName(saved.name);
      setDescription(savedDesc);
      setFields(savedFields);
      setOutputFormats(savedFormats);
      setBaselineSnapshot(buildSchemaSnapshot(saved.name, savedDesc, savedFields, savedFormats));
      showSuccess(`تم حفظ بنية البيانات «${saved.name}» (الإصدار ${saved.version}).`);
      onRefresh();
    } catch (err) {
      showError(err.message);
    } finally {
      setBusyAction("");
    }
  };

  const handleDuplicate = async () => {
    if (!selectedId) return;
    clearNotice();
    setBusyAction("duplicate");
    try {
      const dup = await apiRequest(`/api/schemas/${selectedId}/duplicate`, {
        method: "POST",
        body: JSON.stringify({}),
      });
      setIsNew(false);
      setSelectedId(dup.schema_id);
      showSuccess(`تم نسخ البنية باسم «${dup.name}».`);
      onRefresh();
    } catch (err) {
      showError(err.message);
    } finally {
      setBusyAction("");
    }
  };

  const handleConfirmDelete = async () => {
    if (!selectedId) return;
    clearNotice();
    setBusyAction("delete");
    try {
      await apiRequest(`/api/schemas/${selectedId}`, { method: "DELETE" });
      setConfirmDelete(false);
      loadedIdRef.current = "";
      loadedVersionRef.current = null;
      setBaselineSnapshot("");
      setSelectedId("");
      setPreview(null);
      showSuccess("تم حذف بنية البيانات.");
      onRefresh();
    } catch (err) {
      setConfirmDelete(false);
      showError(err.message);
    } finally {
      setBusyAction("");
    }
  };

  const loadVersions = async () => {
    if (!selectedId) return;
    clearNotice();
    setBusyAction("versions");
    try {
      const list = await apiRequest(`/api/schemas/${selectedId}/versions`);
      setVersions(list);
    } catch (err) {
      showError(err.message);
    } finally {
      setBusyAction("");
    }
  };

  const previewText = preview
    ? previewTab === "CSV"
      ? preview.sample_csv
      : previewTab === "JSON"
      ? JSON.stringify(preview.sample_json, null, 2)
      : preview.sample_jsonl
    : "";

  const handleCopyPreview = async () => {
    if (!previewText) return;
    try {
      await copyToClipboard(previewText);
      setCopiedPreview(true);
      setTimeout(() => setCopiedPreview(false), 1800);
    } catch (err) {
      showError(err.message);
    }
  };

  const activeSchema = schemas.find((s) => s.schema_id === selectedId);

  return (
    <>
      <div className="split-layout-sm">
        <div className="card">
          <div className="card-header">
            <h3 className="card-title">
              <Database size={16} /> بنى البيانات
            </h3>
            <button type="button" className="btn btn-primary btn-sm" onClick={startNewSchema}>
              <Plus size={14} /> جديد
            </button>
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {schemas.map((s) => (
              <button
                key={s.schema_id}
                type="button"
                onClick={() => {
                  if (!isNew && s.schema_id === selectedId) return;
                  if (isDirty) {
                    setPendingNav({ type: "select", schemaId: s.schema_id });
                    return;
                  }
                  clearNotice();
                  setIsNew(false);
                  setSelectedId(s.schema_id);
                }}
                style={{
                  padding: "10px 12px",
                  borderRadius: 8,
                  border: `1px solid ${!isNew && s.schema_id === selectedId ? "var(--accent)" : "var(--border-color)"}`,
                  background: !isNew && s.schema_id === selectedId ? "var(--accent-soft)" : "var(--bg-surface-2)",
                  cursor: "pointer",
                  textAlign: "start",
                  width: "100%",
                  color: "var(--text-primary)",
                }}
              >
                <div style={{ fontWeight: 600, fontSize: 13 }}>{s.name}</div>
                <div style={{ fontSize: 11.5, color: "var(--text-muted)", marginTop: 3 }}>
                  <span className="mono">v{s.version}</span> • {s.fields.length} حقل •{" "}
                  <span className="mono">{s.output_formats.join("/")}</span>
                  {s.is_system_default && " • افتراضي"}
                </div>
              </button>
            ))}
          </div>
        </div>

        <div className="card" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div className="card-header" style={{ marginBottom: 0 }}>
            <div>
              <h3 className="card-title">
                {isNew ? "إنشاء بنية بيانات جديدة" : `مصمم بنية البيانات — v${activeSchema?.version || 1}`}
              </h3>
              <div className="card-subtitle">
                الحقول الأساسية مقفلة لحماية سلامة القياس والتتبع؛ يمكنك إضافة حقول مخصصة وتعديل الترتيب
              </div>
            </div>
            <div className="row-actions">
              {isDirty && <span className="badge badge-warning">تغييرات غير محفوظة</span>}
              {!isNew && selectedId && (
                <>
                  <button type="button" className="btn btn-sm" disabled={busyAction === "versions"} onClick={loadVersions}>
                    <History size={13} /> الإصدارات
                  </button>
                  <button type="button" className="btn btn-sm" disabled={busyAction === "duplicate"} onClick={handleDuplicate}>
                    <Copy size={13} /> نسخ
                  </button>
                  {!activeSchema?.is_system_default && (
                    <button
                      type="button"
                      className="btn btn-sm btn-danger"
                      disabled={busyAction === "delete"}
                      onClick={() => setConfirmDelete(true)}
                    >
                      <Trash2 size={13} /> حذف
                    </button>
                  )}
                </>
              )}
              <button type="button" className="btn btn-sm" disabled={busyAction === "preview"} onClick={handlePreview}>
                <Eye size={13} /> {busyAction === "preview" ? "جاري الفحص..." : "فحص ومعاينة"}
              </button>
              <button type="button" className="btn btn-sm btn-primary" disabled={busyAction === "save"} onClick={handleSave}>
                <Save size={13} /> {busyAction === "save" ? "جاري الحفظ..." : isNew ? "إنشاء البنية" : "حفظ كإصدار جديد"}
              </button>
            </div>
          </div>

          <AlertBanner notice={notice} onClose={clearNotice} />

          <div className="form-grid">
            <div className="field-group">
              <label className="field-label" htmlFor="schema-name">اسم البنية</label>
              <input id="schema-name" className="input" value={name} onChange={(e) => setName(e.target.value)} />
            </div>
            <div className="field-group">
              <label className="field-label">صيغ الإخراج</label>
              <div className="row-actions" style={{ paddingTop: 6 }}>
                {["CSV", "JSON", "JSONL"].map((fmt) => (
                  <label key={fmt} style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
                    <input type="checkbox" checked={outputFormats.includes(fmt)} onChange={() => toggleFormat(fmt)} />
                    <span className="mono">{fmt}</span>
                  </label>
                ))}
              </div>
            </div>
          </div>

          <div className="field-group">
            <label className="field-label" htmlFor="schema-desc">الوصف</label>
            <input id="schema-desc" className="input" value={description} onChange={(e) => setDescription(e.target.value)} />
          </div>

          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
            <span className="field-label">حقول البنية ({fields.length})</span>
            <button type="button" className="btn btn-sm" onClick={addField}>
              <Plus size={13} /> إضافة حقل
            </button>
          </div>

          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>الترتيب</th>
                  <th>اسم الحقل</th>
                  <th>العنوان</th>
                  <th>نوع البيانات</th>
                  <th>المصدر</th>
                  <th>مفتاح المصدر</th>
                  <th>إلزامي</th>
                  <th>القيمة الافتراضية / الصيغة</th>
                  <th>إجراء</th>
                </tr>
              </thead>
              <tbody>
                {fields.map((fld, idx) => {
                  const isTemporal = fld.data_type === "DateTime" || fld.data_type === "Date";
                  return (
                    <tr key={idx}>
                      <td>
                        <div className="row-actions" style={{ flexWrap: "nowrap" }}>
                          <button
                            type="button"
                            className="btn btn-sm"
                            title="تحريك للأعلى"
                            disabled={idx === 0}
                            onClick={() => moveField(idx, -1)}
                          >
                            <ArrowUp size={12} />
                          </button>
                          <button
                            type="button"
                            className="btn btn-sm"
                            title="تحريك للأسفل"
                            disabled={idx === fields.length - 1}
                            onClick={() => moveField(idx, 1)}
                          >
                            <ArrowDown size={12} />
                          </button>
                        </div>
                      </td>
                      <td style={{ minWidth: 140 }}>
                        <input
                          className="input mono"
                          dir="ltr"
                          value={fld.name}
                          disabled={fld.is_mandatory}
                          onChange={(e) => updateField(idx, { name: e.target.value })}
                        />
                      </td>
                      <td style={{ minWidth: 140 }}>
                        <input
                          className="input"
                          value={fld.label}
                          onChange={(e) => updateField(idx, { label: e.target.value })}
                        />
                      </td>
                      <td style={{ minWidth: 135 }}>
                        <select
                          className="select"
                          value={fld.data_type}
                          disabled={fld.is_mandatory}
                          onChange={(e) => updateField(idx, { data_type: e.target.value })}
                        >
                          {DATA_TYPES.map((t) => (
                            <option key={t.value} value={t.value}>{t.label}</option>
                          ))}
                        </select>
                      </td>
                      <td style={{ minWidth: 125 }}>
                        <select
                          className="select"
                          value={fld.source_type}
                          disabled={fld.is_mandatory}
                          onChange={(e) => updateField(idx, { source_type: e.target.value })}
                        >
                          {SOURCE_TYPES.map((st) => (
                            <option key={st.value} value={st.value}>{st.label}</option>
                          ))}
                        </select>
                      </td>
                      <td style={{ minWidth: 125 }}>
                        <input
                          className="input mono"
                          dir="ltr"
                          placeholder="rssi_dbm..."
                          value={fld.source_key || ""}
                          disabled={fld.is_mandatory}
                          onChange={(e) => updateField(idx, { source_key: e.target.value })}
                        />
                      </td>
                      <td style={{ textAlign: "center" }}>
                        <input
                          type="checkbox"
                          checked={Boolean(fld.required)}
                          onChange={(e) => updateField(idx, { required: e.target.checked })}
                        />
                      </td>
                      <td style={{ minWidth: 145 }}>
                        {isTemporal ? (
                          <input
                            className="input mono"
                            dir="ltr"
                            placeholder="iso8601_ms"
                            title="صيغة التوقيت (Format)"
                            value={fld.format ?? ""}
                            onChange={(e) => updateField(idx, { format: e.target.value })}
                          />
                        ) : (
                          <input
                            className="input mono"
                            dir="ltr"
                            placeholder="قيمة افتراضية"
                            title="القيمة الافتراضية (Default Value)"
                            value={fld.default_value ?? ""}
                            onChange={(e) => updateField(idx, { default_value: e.target.value })}
                          />
                        )}
                      </td>
                      <td>
                        {fld.is_mandatory ? (
                          <span className="badge badge-neutral" title="حقل أساسي إلزامي">
                            <Lock size={11} /> أساسي
                          </span>
                        ) : (
                          <button
                            type="button"
                            className="btn btn-sm btn-danger"
                            title="حذف الحقل"
                            onClick={() => removeField(idx)}
                          >
                            <Trash2 size={12} />
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {preview && (
            <div className="section-block">
              {preview.valid ? (
                <AlertBanner type="success">تم اجتياز فحص البنية بنجاح. معاينة لعيّنة سجلات:</AlertBanner>
              ) : (
                <AlertBanner type="danger">{preview.errors.join("؛ ")}</AlertBanner>
              )}
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <div className="pill-tabs">
                  {["CSV", "JSON", "JSONL"].map((t) => (
                    <button
                      key={t}
                      type="button"
                      className={`pill-tab ${previewTab === t ? "active" : ""}`}
                      onClick={() => setPreviewTab(t)}
                    >
                      {t}
                    </button>
                  ))}
                </div>
                <button type="button" className="btn btn-sm" onClick={handleCopyPreview}>
                  {copiedPreview ? <Check size={13} /> : <Copy size={13} />}
                  {copiedPreview ? "تم النسخ" : "نسخ المعاينة"}
                </button>
              </div>
              <pre className="code-block">{previewText}</pre>
            </div>
          )}
        </div>
      </div>

      {versions && (
        <Modal title={`سجل الإصدارات — ${activeSchema?.name}`} onClose={() => setVersions(null)}>
          {versions.map((v) => (
            <div key={v.version} style={{ border: "1px solid var(--border-color)", borderRadius: 8, padding: 12 }}>
              <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
                <strong>الإصدار {v.version}</strong>
                <span className="mono" style={{ fontSize: 11.5 }}>{formatDateTime(v.created_at)}</span>
              </div>
              <div style={{ fontSize: 12 }}>
                الأعمدة: <span className="mono">{v.fields.map((f) => f.name).join(", ")}</span>
              </div>
            </div>
          ))}
        </Modal>
      )}

      <ConfirmModal
        open={confirmDelete}
        title="تأكيد حذف بنية البيانات"
        message={`هل تريد حذف بنية البيانات «${activeSchema?.name || selectedId}»؟ لا يمكن التراجع عن هذا الإجراء.`}
        confirmLabel="حذف البنية"
        busy={busyAction === "delete"}
        onConfirm={handleConfirmDelete}
        onCancel={() => setConfirmDelete(false)}
      />

      <ConfirmModal
        open={Boolean(pendingNav)}
        title="تجاهل التعديلات غير المحفوظة"
        message="لديك تعديلات غير محفوظة على بنية البيانات الحالية. هل تريد المتابعة وتجاهل التعديلات؟"
        confirmLabel="متابعة وتجاهل التعديلات"
        variant="warning"
        onConfirm={() => {
          const action = pendingNav;
          setPendingNav(null);
          if (action?.type === "new") {
            applyNewSchemaDraft();
          } else if (action?.type === "select" && action.schemaId) {
            clearNotice();
            setIsNew(false);
            setSelectedId(action.schemaId);
          }
        }}
        onCancel={() => setPendingNav(null)}
      />
    </>
  );
}
