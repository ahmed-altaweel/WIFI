import React from "react";
import { AlertTriangle, CheckCircle2, Radar } from "lucide-react";
import { AlertBanner } from "../AlertBanner";
import { StatusBadge } from "../StatusBadge";
import { isolateLtr } from "../../utils/arTranslator";

export const TEMPLATE_LABELS = {
  template_a: "قالب أ: معرف الجلسة / معرف الاستقبال / الملف",
  template_b: "قالب ب: معرف الجلسة / معرف الاستقبال / معرف التسجيل / الملف",
  template_c: "قالب ج: معرف الجلسة / معرف الاستقبال / التاريخ / الملف",
};

export const SESSION_WIZARD_STEPS = [
  { id: 1, title: "البيانات والأجهزة" },
  { id: 2, title: "الشبكات والمسح" },
  { id: 3, title: "التوقيت والتخزين" },
  { id: 4, title: "المراجعة والإنشاء" },
];

export function SessionBasicsFields({
  name,
  onNameChange,
  schemaId,
  onSchemaChange,
  schemas,
  description,
  onDescriptionChange,
  outputFormats,
  onToggleFormat,
}) {
  return (
    <>
      <div className="form-grid">
        <div className="field-group">
          <label className="field-label" htmlFor="sess-name">
            اسم الجلسة
          </label>
          <input
            id="sess-name"
            className="input"
            value={name}
            onChange={(e) => onNameChange(e.target.value)}
            required
          />
        </div>
        <div className="field-group">
          <label className="field-label" htmlFor="sess-schema">
            بنية البيانات
          </label>
          <select
            id="sess-schema"
            className="select"
            value={schemaId}
            onChange={(e) => onSchemaChange(e.target.value)}
            required
          >
            {schemas.map((sc) => (
              <option key={sc.schema_id} value={sc.schema_id}>
                {sc.name} (v{sc.version})
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="form-grid">
        <div className="field-group">
          <label className="field-label" htmlFor="sess-desc">
            الوصف
          </label>
          <input
            id="sess-desc"
            className="input"
            value={description}
            onChange={(e) => onDescriptionChange(e.target.value)}
            placeholder="ملاحظات اختيارية حول التجربة أو البيئة"
          />
        </div>
        <div className="field-group">
          <label className="field-label">صيغ الإخراج</label>
          <div className="row-actions" style={{ paddingTop: 6 }}>
            {["CSV", "JSON", "JSONL"].map((fmt) => (
              <label key={fmt} style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
                <input type="checkbox" checked={outputFormats.includes(fmt)} onChange={() => onToggleFormat(fmt)} />
                <span className="mono">{fmt}</span>
              </label>
            ))}
          </div>
        </div>
      </div>
    </>
  );
}

export function WizardReceiverSelector({
  devices,
  selectedReceivers,
  networkSelections,
  onToggleReceiver,
}) {
  if (devices.length === 0) {
    return (
      <div style={{ color: "var(--text-muted)", fontSize: 12.5 }}>
        لا توجد أجهزة استقبال مهيأة. أضف جهازاً من صفحة إدارة الأجهزة أولاً.
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      {devices.map((d) => {
        const active = selectedReceivers.includes(d.device_id);
        const chosen = networkSelections[d.device_id] || [];
        return (
          <div
            key={d.device_id}
            style={{
              border: `1px solid ${active ? "var(--accent)" : "var(--border-color)"}`,
              borderRadius: 8,
              padding: 10,
              background: active ? "var(--accent-soft)" : "var(--bg-surface)",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
              <label style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 600, cursor: "pointer" }}>
                <input type="checkbox" checked={active} onChange={() => onToggleReceiver(d.device_id)} />
                <span className="mono">{d.device_id}</span>
                <span style={{ fontWeight: 400, color: "var(--text-muted)", fontSize: 12.5 }}>
                  ({d.hostname || "غير مسجل"})
                </span>
              </label>
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                {active && (
                  <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                    {chosen.length > 0 ? `${chosen.length} شبكة محددة تلقائياً` : "لم تُحدد شبكات بعد"}
                  </span>
                )}
                <StatusBadge status={d.online ? "Connected" : "Offline"} />
              </div>
            </div>
            {active && chosen.length > 0 && (
              <div style={{ marginTop: 6, paddingInlineStart: 24, display: "flex", flexWrap: "wrap", gap: 6 }}>
                {chosen.map((n) => (
                  <span
                    key={n.bssid}
                    style={{
                      fontSize: 11.5,
                      padding: "2px 8px",
                      borderRadius: 999,
                      border: "1px solid var(--border-color)",
                      background: "var(--bg-surface)",
                      color: "var(--text-primary)",
                    }}
                  >
                    <span dir="ltr">
                      {n.transmitter_id ? `[${n.transmitter_id}] ` : ""}
                      {n.ssid || n.bssid}
                    </span>
                  </span>
                ))}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

export function ReceiverNetworksCard({
  device,
  active,
  showReceiverCheckbox,
  nets,
  chosen,
  isScanning,
  onToggleReceiver,
  onApplySaved,
  onScanDevice,
  onToggleNetwork,
}) {
  return (
    <div
      style={{
        border: `1px solid ${active ? "var(--accent)" : "var(--border-color)"}`,
        borderRadius: 8,
        padding: 10,
        background: "var(--bg-surface)",
      }}
    >
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 600 }}>
          {showReceiverCheckbox ? (
            <label style={{ display: "flex", alignItems: "center", gap: 8, cursor: "pointer" }}>
              <input type="checkbox" checked={active} onChange={() => onToggleReceiver(device.device_id)} />
              <span className="mono">{device.device_id}</span>
              <span style={{ fontWeight: 400, color: "var(--text-muted)", fontSize: 12.5 }}>
                ({device.hostname || "غير مسجل"})
              </span>
            </label>
          ) : (
            <>
              <span className="mono">{device.device_id}</span>
              <span style={{ fontWeight: 400, color: "var(--text-muted)", fontSize: 12.5 }}>
                ({device.hostname || "غير مسجل"}) — المحدد: {chosen.length} / {nets.length}
              </span>
            </>
          )}
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          {active && (
            <button
              type="button"
              className="btn btn-sm"
              disabled={!device.online || isScanning}
              onClick={() => onScanDevice(device.device_id)}
              title={device.online ? "مسح الشبكات القريبة من هذا الجهاز الآن" : "الجهاز غير متصل"}
            >
              <Radar size={13} /> {isScanning ? "جاري المسح..." : "مسح الشبكات"}
            </button>
          )}
          {active && nets.some((n) => n.selected) && (
            <button type="button" className="btn btn-sm" onClick={() => onApplySaved(device.device_id)}>
              تطبيق المحدد مسبقاً
            </button>
          )}
          <StatusBadge status={device.online ? "Connected" : "Offline"} />
        </div>
      </div>

      {active && (
        <div style={{ marginTop: 8, paddingInlineStart: showReceiverCheckbox ? 22 : 4, display: "flex", flexWrap: "wrap", gap: 8 }}>
          {nets.length === 0 ? (
            <span style={{ color: "var(--text-muted)", fontSize: 12 }}>
              لا توجد شبكات ممسوحة لهذا الجهاز بعد. اضغط «مسح الشبكات» لتحديث القائمة.
            </span>
          ) : (
            nets.map((n) => {
              const checked = chosen.some((c) => c.bssid === n.bssid);
              return (
                <label
                  key={n.bssid}
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 6,
                    fontSize: 12,
                    padding: "4px 8px",
                    borderRadius: 6,
                    border: "1px solid var(--border-color)",
                    background: checked ? "var(--accent-soft)" : "var(--bg-surface-2)",
                    cursor: "pointer",
                  }}
                >
                  <input type="checkbox" checked={checked} onChange={() => onToggleNetwork(device.device_id, n)} />
                  <span dir="ltr">
                    {n.transmitter_id ? `[${n.transmitter_id}] ` : ""}
                    {n.ssid || "(شبكة مخفية)"} ({n.bssid})
                  </span>
                </label>
              );
            })
          )}
        </div>
      )}
    </div>
  );
}

export function SessionTimingFields({
  scanInterval,
  onScanIntervalChange,
  scanWait,
  onScanWaitChange,
  durationSeconds,
  onDurationSecondsChange,
  scheduledStart,
  onScheduledStartChange,
  autoStop,
  onAutoStopChange,
  recordMissing,
  onRecordMissingChange,
}) {
  return (
    <>
      <div className="form-grid">
        <div className="field-group">
          <label className="field-label" htmlFor="sess-interval">
            فاصل المسح (ثانية)
          </label>
          <input
            id="sess-interval"
            className="input ltr-input"
            dir="ltr"
            type="number"
            step="0.1"
            min="0.1"
            value={scanInterval}
            onChange={(e) => onScanIntervalChange(e.target.value)}
          />
        </div>
        <div className="field-group">
          <label className="field-label" htmlFor="sess-wait">
            زمن انتظار المسح (ثانية)
          </label>
          <input
            id="sess-wait"
            className="input ltr-input"
            dir="ltr"
            type="number"
            step="0.1"
            min="0.1"
            value={scanWait}
            onChange={(e) => onScanWaitChange(e.target.value)}
          />
        </div>
        <div className="field-group">
          <label className="field-label" htmlFor="sess-duration">
            المدة (ثانية، اختياري)
          </label>
          <input
            id="sess-duration"
            className="input ltr-input"
            dir="ltr"
            type="number"
            min="1"
            placeholder="مستمر حتى الإيقاف"
            value={durationSeconds}
            onChange={(e) => onDurationSecondsChange(e.target.value)}
          />
        </div>
        <div className="field-group">
          <label className="field-label" htmlFor="sess-scheduled">
            بدء مجدول (اختياري)
          </label>
          <input
            id="sess-scheduled"
            className="input ltr-input"
            dir="ltr"
            type="datetime-local"
            value={scheduledStart}
            onChange={(e) => onScheduledStartChange(e.target.value)}
          />
        </div>
      </div>

      <div className="row-actions" style={{ gap: 16 }}>
        <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
          <input type="checkbox" checked={autoStop} onChange={(e) => onAutoStopChange(e.target.checked)} />
          <span>إيقاف تلقائي عند انتهاء المدة</span>
        </label>
        <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
          <input type="checkbox" checked={recordMissing} onChange={(e) => onRecordMissingChange(e.target.checked)} />
          <span>تسجيل القراءات المفقودة كـ null/MISSING</span>
        </label>
      </div>
    </>
  );
}

export function SessionStorageFields({
  storageConfig,
  destRoot,
  onDestRootChange,
  dirTemplate,
  onDirTemplateChange,
  sessionFolder,
  onSessionFolderChange,
  filenamePattern,
  onFilenamePatternChange,
  storagePathPreview,
}) {
  return (
    <>
      <div className="form-grid">
        <div className="field-group">
          <label className="field-label">مجلد التخزين المركزي</label>
          <select className="select mono" dir="ltr" value={destRoot} onChange={(e) => onDestRootChange(e.target.value)}>
            {(storageConfig?.allowed_roots || [storageConfig?.default_root]).filter(Boolean).map((r) => (
              <option key={r} value={r}>
                {r}
              </option>
            ))}
          </select>
        </div>
        <div className="field-group">
          <label className="field-label">قالب بنية المجلدات</label>
          <select className="select" value={dirTemplate} onChange={(e) => onDirTemplateChange(e.target.value)}>
            {(storageConfig?.available_templates || []).map((t) => (
              <option key={t.id} value={t.id}>
                {TEMPLATE_LABELS[t.id] || t.label}
              </option>
            ))}
          </select>
        </div>
        <div className="field-group">
          <label className="field-label">اسم مجلد الجلسة (اختياري)</label>
          <input
            className="input ltr-input"
            dir="ltr"
            value={sessionFolder}
            onChange={(e) => onSessionFolderChange(e.target.value)}
            placeholder="افتراضياً معرف الجلسة"
          />
        </div>
        <div className="field-group">
          <label className="field-label">نمط اسم الملف</label>
          <input
            className="input mono"
            dir="ltr"
            value={filenamePattern}
            onChange={(e) => onFilenamePatternChange(e.target.value)}
          />
        </div>
      </div>
      <div className="field-hint">
        معاينة المسار الناتج: <span className="mono" dir="ltr">{storagePathPreview}</span>
      </div>
    </>
  );
}

export function SessionReviewStep({
  name,
  description,
  schemaName,
  outputFormats,
  selectedReceivers,
  networkSelections,
  scanInterval,
  scanWait,
  durationSeconds,
  scheduledStart,
  autoStop,
  recordMissing,
  destRoot,
  dirTemplate,
  storagePathPreview,
  onJumpStep,
}) {
  const devicesWithoutNetworks = selectedReceivers.filter(
    (id) => !(networkSelections[id] && networkSelections[id].length > 0)
  );
  const totalSelectedNetworks = selectedReceivers.reduce(
    (acc, id) => acc + (networkSelections[id]?.length || 0),
    0
  );

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      {devicesWithoutNetworks.length > 0 && (
        <AlertBanner type="warning">
          <AlertTriangle size={14} style={{ verticalAlign: "middle", marginInlineEnd: 6 }} />
          الأجهزة التالية لا تحتوي على شبكات محددة بعد:{" "}
          <span className="mono" dir="ltr">
            {devicesWithoutNetworks.map((id) => isolateLtr(id)).join(" , ")}
          </span>
          . يُنصح بالرجوع إلى خطوة «الشبكات والمسح» لتحديد شبكة واحدة على الأقل لكل جهاز.
        </AlertBanner>
      )}

      <div className="section-block">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
          <div className="section-title" style={{ marginBottom: 0 }}>ملخص الإعدادات قبل الإنشاء</div>
          <button type="button" className="btn btn-sm" onClick={() => onJumpStep(1)}>
            تعديل البيانات
          </button>
        </div>
        <div className="kv-grid">
          <div className="kv-item">
            <div className="kv-label">اسم الجلسة</div>
            <div className="kv-value">{name}</div>
          </div>
          <div className="kv-item">
            <div className="kv-label">بنية البيانات والصيغ</div>
            <div className="kv-value">
              {schemaName || "—"} (<span className="mono">{outputFormats.join(", ")}</span>)
            </div>
          </div>
          <div className="kv-item">
            <div className="kv-label">الأجهزة والشبكات</div>
            <div className="kv-value">
              {selectedReceivers.length} أجهزة · {totalSelectedNetworks} شبكة مستهدفة
            </div>
          </div>
          <div className="kv-item">
            <div className="kv-label">إعدادات التوقيت</div>
            <div className="kv-value">
              فاصل <span className="mono" dir="ltr">{scanInterval}s</span> · انتظار{" "}
              <span className="mono" dir="ltr">{scanWait}s</span> · المدة{" "}
              {durationSeconds ? <span className="mono" dir="ltr">{durationSeconds}s</span> : "مستمر"}
            </div>
          </div>
          <div className="kv-item">
            <div className="kv-label">خيارات التسجيل</div>
            <div className="kv-value">
              {autoStop ? "إيقاف تلقائي" : "إيقاف يدوي"} ·{" "}
              {recordMissing ? "تسجيل المفقودة" : "تجاهل المفقودة"}
              {scheduledStart ? ` · مجدول: ${scheduledStart}` : ""}
            </div>
          </div>
          <div className="kv-item">
            <div className="kv-label">التخزين المركزي</div>
            <div className="kv-value">
              <span className="mono" dir="ltr">{destRoot || "افتراضي"}</span> · {TEMPLATE_LABELS[dirTemplate] || dirTemplate}
            </div>
          </div>
        </div>
        {description && (
          <div className="field-hint" style={{ marginTop: 8 }}>
            الوصف: {description}
          </div>
        )}
        <div className="field-hint" style={{ marginTop: 6 }}>
          مسار الحفظ المتوقع: <span className="mono" dir="ltr">{storagePathPreview}</span>
        </div>
      </div>

      <div className="section-block">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
          <div className="section-title" style={{ marginBottom: 0 }}>الشبكات المحددة لكل جهاز</div>
          <button type="button" className="btn btn-sm" onClick={() => onJumpStep(2)}>
            تعديل الشبكات
          </button>
        </div>
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          {selectedReceivers.map((id) => {
            const list = networkSelections[id] || [];
            return (
              <div key={id} style={{ fontSize: 12.5, display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <CheckCircle2 size={14} style={{ color: list.length > 0 ? "var(--success)" : "var(--warning)" }} />
                <span className="mono" style={{ fontWeight: 600 }}>{id}</span>
                <span style={{ color: "var(--text-muted)" }}>
                  ({list.length} شبكة{list.length > 0 ? ": " : ""})
                </span>
                {list.length > 0 && (
                  <span dir="ltr" className="mono" style={{ fontSize: 11.5 }}>
                    {list.map((n) => n.ssid || n.bssid).join(", ")}
                  </span>
                )}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
