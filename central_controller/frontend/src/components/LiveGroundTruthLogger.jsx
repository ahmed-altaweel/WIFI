import React, { useCallback, useEffect, useRef, useState } from "react";
import { Building2, Clock, Download, MapPin, RefreshCw, Save, Trash2, Undo2 } from "lucide-react";
import { apiRequest } from "../api/client";
import { AlertBanner } from "./AlertBanner";
import { ConfirmModal } from "./ConfirmModal";
import { HeatmapCanvas } from "./processing/HeatmapCanvas";

const DRAFT_STORAGE_PREFIX = "vtw_gt_draft_";

function readDraft(sessionId) {
  if (!sessionId || typeof localStorage === "undefined") return null;
  try {
    const raw = localStorage.getItem(`${DRAFT_STORAGE_PREFIX}${sessionId}`);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

function writeDraft(sessionId, draft) {
  if (!sessionId || typeof localStorage === "undefined") return;
  try {
    localStorage.setItem(`${DRAFT_STORAGE_PREFIX}${sessionId}`, JSON.stringify(draft));
  } catch {
    // ignore quota errors
  }
}

function formatUtcClock(ms) {
  try {
    return new Date(ms).toISOString().slice(0, 19).replace("T", " ") + " UTC";
  } catch {
    return "";
  }
}

export function LiveGroundTruthLogger({
  session,
  isRecording = false,
  reconnectCount = 0,
  onSaved = null,
}) {
  const sessionId = session?.session_id || "";
  const [roomProfiles, setRoomProfiles] = useState([]);
  const [selectedProfileId, setSelectedProfileId] = useState("");
  const [roomLength, setRoomLength] = useState(5);
  const [roomWidth, setRoomWidth] = useState(8);
  const [cellSize, setCellSize] = useState(1);
  const [devices, setDevices] = useState({});
  const [markers, setMarkers] = useState([]);
  const [personLabel, setPersonLabel] = useState("1");
  const [exportFormat, setExportFormat] = useState("both");
  const [alignStep, setAlignStep] = useState("5");
  const [alignOffset, setAlignOffset] = useState("");
  const [clockState, setClockState] = useState({ synced: false, offsetMs: 0, error: "" });
  const [nowTick, setNowTick] = useState(() => Date.now());
  const [saving, setSaving] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [confirmClearOpen, setConfirmClearOpen] = useState(false);
  const [notice, setNotice] = useState(null);
  const [savedResult, setSavedResult] = useState(null);

  const offsetRef = useRef(0);
  offsetRef.current = clockState.offsetMs;

  // Restore session draft when switching sessions
  useEffect(() => {
    if (!sessionId) return;
    const saved = readDraft(sessionId);
    if (saved) {
      setRoomLength(Number(saved.roomLength) || 5);
      setRoomWidth(Number(saved.roomWidth) || 8);
      setCellSize(Number(saved.cellSize) || 1);
      setSelectedProfileId(saved.selectedProfileId || "");
      setDevices(saved.devices && typeof saved.devices === "object" ? saved.devices : {});
      setMarkers(Array.isArray(saved.markers) ? saved.markers : []);
    } else {
      setRoomLength(5);
      setRoomWidth(8);
      setCellSize(1);
      setSelectedProfileId("");
      setDevices({});
      setMarkers([]);
    }
    setSavedResult(null);
    setNotice(null);
  }, [sessionId]);

  // Persist draft per session
  useEffect(() => {
    if (!sessionId) return;
    writeDraft(sessionId, {
      roomLength,
      roomWidth,
      cellSize,
      selectedProfileId,
      devices,
      markers,
    });
  }, [sessionId, roomLength, roomWidth, cellSize, selectedProfileId, devices, markers]);

  // Load room profiles for quick map geometry (refresh on reconnect)
  useEffect(() => {
    let active = true;
    apiRequest("/api/room-profiles")
      .then((list) => {
        if (active && Array.isArray(list)) setRoomProfiles(list);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [reconnectCount]);

  const syncServerClock = useCallback(async () => {
    try {
      const t0 = typeof performance !== "undefined" ? performance.now() : Date.now();
      const res = await apiRequest("/api/time");
      const t1 = typeof performance !== "undefined" ? performance.now() : Date.now();
      const rtt = Math.max(0, t1 - t0);
      if (typeof res?.epoch_seconds === "number") {
        const nowMs = Date.now();
        const serverEpochMs = res.epoch_seconds * 1000 + rtt / 2;
        const offsetMs = Math.round(serverEpochMs - nowMs);
        offsetRef.current = offsetMs;
        setNowTick(nowMs);
        setClockState({ synced: true, offsetMs, error: "" });
      }
    } catch (err) {
      setClockState((prev) => ({ ...prev, error: err?.message || "تعذرت مزامنة ساعة الخادم." }));
    }
  }, []);

  useEffect(() => {
    if (sessionId) {
      syncServerClock();
    }
  }, [sessionId, reconnectCount, syncServerClock]);

  useEffect(() => {
    if (!isRecording) return undefined;
    const timer = setInterval(() => setNowTick(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [isRecording]);

  const handleSelectProfile = (pid) => {
    setSelectedProfileId(pid);
    const prof = roomProfiles.find((r) => r.profile_id === pid);
    if (!prof) return;
    setRoomLength(prof.room_length);
    setRoomWidth(prof.room_width);
    setCellSize(prof.cell_size || 1);
    setDevices(prof.devices || {});
  };

  const handleMapClick = ({ x, y }) => {
    if (!isRecording) return;
    const person = String(personLabel || "").trim();
    if (!person) {
      setNotice({ type: "danger", text: "يرجى تحديد رقم أو معرّف الشخص قبل تسجيل العلامة." });
      return;
    }
    const syncedMs = Date.now() + offsetRef.current;
    const marker = {
      id: `gt-${syncedMs}-${Math.random().toString(36).slice(2, 7)}`,
      timestamp_utc: new Date(syncedMs).toISOString(),
      person,
      x,
      y,
    };
    setMarkers((prev) => [...prev, marker]);
    setNotice(null);
  };

  const handleUndoLast = () => {
    setMarkers((prev) => prev.slice(0, -1));
  };

  const handleDeleteMarker = (id) => {
    setMarkers((prev) => prev.filter((m) => m.id !== id));
  };

  const handleExportOrSave = async ({ saveToServer }) => {
    if (!sessionId || markers.length === 0) return;
    setNotice(null);
    if (saveToServer) setSaving(true);
    else setExporting(true);
    try {
      const payload = {
        markers: markers.map((m) => ({
          timestamp_utc: m.timestamp_utc,
          person: m.person,
          x: m.x,
          y: m.y,
        })),
        room_length: Number(roomLength) || 5,
        room_width: Number(roomWidth) || 8,
        format: exportFormat,
        align_step_seconds: exportFormat === "pipeline_a" || !alignStep ? null : Number(alignStep),
        filename: `gt_${sessionId}.csv`,
        save_to_server: saveToServer,
      };
      if (exportFormat !== "pipeline_a" && alignStep && alignOffset !== "") {
        payload.align_offset_seconds = Number(alignOffset);
      }
      const res = await apiRequest(`/api/sessions/${encodeURIComponent(sessionId)}/ground-truth`, {
        method: "POST",
        body: JSON.stringify(payload),
      });
      if (saveToServer) {
        setSavedResult(res);
        setNotice({
          type: "success",
          text: `تم حفظ ملف Ground Truth للجلسة (${res.filename} · ${res.rows} صفاً).`,
        });
        onSaved?.(res);
      } else if (res?.csv_content) {
        const blob = new Blob([res.csv_content], { type: "text/csv;charset=utf-8" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = res.filename || `gt_${sessionId}.csv`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
        setNotice({ type: "success", text: `تم تنزيل ملف ${res.filename || "Ground Truth"}.` });
      }
    } catch (err) {
      setNotice({ type: "danger", text: err.message });
    } finally {
      setSaving(false);
      setExporting(false);
    }
  };

  if (!session) return null;

  const effectiveLength = Number(roomLength) || 5;
  const effectiveWidth = Number(roomWidth) || 8;
  const outOfBoundsMarkers = markers.filter(
    (m) => Number(m.x) < 0 || Number(m.x) > effectiveLength || Number(m.y) < 0 || Number(m.y) > effectiveWidth
  );
  const syncedClockDisplay = formatUtcClock(nowTick + clockState.offsetMs);

  return (
    <div className="section-block" style={{ gap: 12 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
        <div>
          <strong style={{ fontSize: 13.5, display: "inline-flex", alignItems: "center", gap: 6 }}>
            <MapPin size={15} /> تسجيل الحقيقة المرجعية المباشر (Ground Truth)
          </strong>
          <div className="field-hint">
            انقر على خريطة الغرفة لتسجيل موضع الشخص بتوقيت الخادم المتزامن (UTC) أثناء التسجيل النشط.
          </div>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <span className={`badge ${clockState.synced ? "badge-success" : "badge-warning"}`} title="مزامنة توقيت UTC مع الخادم">
            <Clock size={12} />
            <span className="mono" dir="ltr">{syncedClockDisplay}</span>
            {clockState.synced && (
              <span className="mono" dir="ltr">
                ({clockState.offsetMs >= 0 ? `+${clockState.offsetMs}` : clockState.offsetMs}ms)
              </span>
            )}
          </span>
          <button type="button" className="btn btn-sm" onClick={syncServerClock}>
            <RefreshCw size={13} /> مزامنة الساعة
          </button>
        </div>
      </div>

      <AlertBanner notice={notice} onClose={() => setNotice(null)} />

      {!isRecording && (
        <div className="alert alert-info">
          وضع المعاينة: النقر المباشر على خريطة الغرفة يُفعّل تلقائياً أثناء التسجيل النشط للجلسة (مع إمكانية مراجعة وتصدير العلامات المسجلة).
        </div>
      )}

      {outOfBoundsMarkers.length > 0 && (
        <div className="alert alert-warning">
          تنبيه: يوجد {outOfBoundsMarkers.length} علامة خارج أبعاد الغرفة الحالية ({effectiveLength}×{effectiveWidth} م)؛ عدّل الأبعاد أو احذف العلامات الخارجة قبل الحفظ.
        </div>
      )}

      {/* Room profile + dimensions + person controls */}
      <div className="form-grid">
        <div className="field-group">
          <label className="field-label" htmlFor="gt-room-profile">
            <Building2 size={13} style={{ verticalAlign: "middle" }} /> ملف تعريف الغرفة
          </label>
          <select
            id="gt-room-profile"
            className="select"
            value={selectedProfileId}
            onChange={(e) => handleSelectProfile(e.target.value)}
          >
            <option value="">-- أبعاد مخصصة --</option>
            {roomProfiles.map((rp) => (
              <option key={rp.profile_id} value={rp.profile_id}>
                {rp.name} ({rp.room_length}×{rp.room_width} م)
              </option>
            ))}
          </select>
        </div>
        <div className="field-group">
          <label className="field-label" htmlFor="gt-room-length">طول الغرفة X (م)</label>
          <input
            id="gt-room-length"
            type="number"
            step="0.1"
            min="0.5"
            dir="ltr"
            className="input mono"
            value={roomLength}
            onChange={(e) => setRoomLength(Number(e.target.value) || 5)}
          />
        </div>
        <div className="field-group">
          <label className="field-label" htmlFor="gt-room-width">عرض الغرفة Y (م)</label>
          <input
            id="gt-room-width"
            type="number"
            step="0.1"
            min="0.5"
            dir="ltr"
            className="input mono"
            value={roomWidth}
            onChange={(e) => setRoomWidth(Number(e.target.value) || 8)}
          />
        </div>
        <div className="field-group">
          <label className="field-label" htmlFor="gt-person-input">رقم / معرّف الشخص</label>
          <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
            {["1", "2", "3", "4"].map((pid) => (
              <button
                key={pid}
                type="button"
                className={`btn btn-sm ${personLabel === pid ? "btn-primary" : ""}`}
                onClick={() => setPersonLabel(pid)}
              >
                P{pid}
              </button>
            ))}
            <input
              id="gt-person-input"
              className="input mono"
              dir="ltr"
              style={{ width: 82 }}
              value={personLabel}
              onChange={(e) => setPersonLabel(e.target.value)}
              aria-label="معرّف الشخص"
            />
          </div>
        </div>
      </div>

      <div className="grid-2" style={{ alignItems: "start" }}>
        <HeatmapCanvas
          roomLength={Number(roomLength) || 5}
          roomWidth={Number(roomWidth) || 8}
          cellSize={Number(cellSize) || 1}
          devices={devices}
          groundTruthMarkers={markers}
          interactive={isRecording}
          onMapClick={handleMapClick}
          title={isRecording ? "خريطة الغرفة — انقر لتسجيل موضع الشخص" : "معاينة خريطة الغرفة والعلامات"}
          height={340}
        />

        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center", justifyContent: "space-between" }}>
            <strong style={{ fontSize: 13 }}>العلامات المسجلة ({markers.length})</strong>
            <div style={{ display: "flex", gap: 6 }}>
              <button
                type="button"
                className="btn btn-sm"
                disabled={markers.length === 0}
                onClick={handleUndoLast}
              >
                <Undo2 size={13} /> تراجع عن آخر علامة
              </button>
              <button
                type="button"
                className="btn btn-sm btn-ghost"
                disabled={markers.length === 0}
                onClick={() => setConfirmClearOpen(true)}
              >
                <Trash2 size={13} /> مسح الكل
              </button>
            </div>
          </div>

          <div className="table-wrap" style={{ maxHeight: 220, overflowY: "auto" }}>
            <table>
              <thead>
                <tr>
                  <th>#</th>
                  <th>الشخص</th>
                  <th>X (م)</th>
                  <th>Y (م)</th>
                  <th>التوقيت (UTC)</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {markers.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="field-hint" style={{ textAlign: "center", padding: 14 }}>
                      لا توجد علامات مرجعية مسجلة بعد.
                    </td>
                  </tr>
                ) : (
                  markers.map((m, idx) => (
                    <tr key={m.id}>
                      <td className="mono" dir="ltr">{idx + 1}</td>
                      <td className="mono" dir="ltr" style={{ fontWeight: 700 }}>{m.person}</td>
                      <td className="mono" dir="ltr">{m.x}</td>
                      <td className="mono" dir="ltr">{m.y}</td>
                      <td className="mono" dir="ltr" style={{ fontSize: 11 }}>{m.timestamp_utc}</td>
                      <td>
                        <button
                          type="button"
                          className="btn btn-sm btn-ghost"
                          onClick={() => handleDeleteMarker(m.id)}
                          aria-label={`حذف العلامة ${idx + 1}`}
                        >
                          <Trash2 size={12} />
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          {/* Export format + Save / Download actions */}
          <div className="form-grid">
            <div className="field-group">
              <label className="field-label" htmlFor="gt-export-format">صيغة التصدير</label>
              <select
                id="gt-export-format"
                className="select"
                value={exportFormat}
                onChange={(e) => setExportFormat(e.target.value)}
              >
                <option value="both">مشترك (المسار أ وب معاً)</option>
                <option value="pipeline_a">المسار أ (V5): time,person,x,y</option>
                <option value="pipeline_b">المسار ب (الشامل): Start,ID,X,Y</option>
              </select>
            </div>
            {exportFormat !== "pipeline_a" && (
              <>
                <div className="field-group">
                  <label className="field-label" htmlFor="gt-align-step">محاذاة المسار ب (Start)</label>
                  <select
                    id="gt-align-step"
                    className="select"
                    value={alignStep}
                    onChange={(e) => setAlignStep(e.target.value)}
                  >
                    <option value="">ثانية كاملة (بدون تقريب خطوة)</option>
                    <option value="1">كل 1 ثانية</option>
                    <option value="5">كل 5 ثوانٍ (افتراضي)</option>
                  </select>
                </div>
                {alignStep && (
                  <div className="field-group">
                    <label className="field-label" htmlFor="gt-align-offset">إزاحة نافذة المسار ب (ث · اختياري)</label>
                    <input
                      id="gt-align-offset"
                      type="number"
                      min="0"
                      max="59"
                      step="1"
                      dir="ltr"
                      className="input mono"
                      placeholder="0 (افتراضي)"
                      value={alignOffset}
                      onChange={(e) => setAlignOffset(e.target.value)}
                    />
                  </div>
                )}
              </>
            )}
          </div>

          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button
              type="button"
              className="btn btn-sm btn-primary"
              disabled={markers.length === 0 || saving}
              onClick={() => handleExportOrSave({ saveToServer: true })}
            >
              <Save size={13} /> {saving ? "جاري الحفظ..." : "حفظ ملف المرجع للجلسة"}
            </button>
            <button
              type="button"
              className="btn btn-sm"
              disabled={markers.length === 0 || exporting}
              onClick={() => handleExportOrSave({ saveToServer: false })}
            >
              <Download size={13} /> {exporting ? "جاري التصدير..." : "تنزيل CSV"}
            </button>
          </div>

          {savedResult?.ground_truth_path && (
            <div className="field-hint">
              محفوظ على الخادم: <span className="mono" dir="ltr">{savedResult.filename}</span> · متوافق مع:{" "}
              <span className="mono" dir="ltr">{(savedResult.compatible_pipelines || []).join(", ")}</span>
            </div>
          )}
        </div>
      </div>

      <ConfirmModal
        open={confirmClearOpen}
        title="مسح علامات الحقيقة المرجعية"
        message="هل تريد مسح جميع العلامات المرجعية المسجلة لهذه الجلسة؟"
        confirmLabel="مسح الكل"
        variant="danger"
        onConfirm={() => {
          setMarkers([]);
          setConfirmClearOpen(false);
        }}
        onCancel={() => setConfirmClearOpen(false)}
      />
    </div>
  );
}
