import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock,
  Edit3,
  History,
  Play,
  Plus,
  Radar,
  Radio,
  RefreshCw,
  Search,
  Square,
} from "lucide-react";
import { apiRequest } from "../api/client";
import { AlertBanner } from "../components/AlertBanner";
import { ConfirmModal } from "../components/ConfirmModal";
import { EmptyState } from "../components/EmptyState";
import { LiveGroundTruthLogger } from "../components/LiveGroundTruthLogger";
import { Modal } from "../components/Modal";
import { PageToolbar } from "../components/PageToolbar";
import { QualityReportPanel } from "../components/QualityReportPanel";
import { SelectableCard } from "../components/SelectableCard";
import {
  ReceiverNetworksCard,
  SESSION_WIZARD_STEPS,
  SessionBasicsFields,
  SessionReviewStep,
  SessionStorageFields,
  SessionTimingFields,
  WizardReceiverSelector,
} from "../components/sessions/SessionFormSections";
import { StatusBadge } from "../components/StatusBadge";
import { useNotice } from "../hooks/useNotice";
import { isolateLtr, translateBackendMessage } from "../utils/arTranslator";
import { UNAVAILABLE_LABEL, extractDeviceHealth, summarizeRecordingUploadStatus } from "../utils/deviceHealth";
import { formatDateTime, formatTime, toLocalDateTimeInput } from "../utils/formatters";

const ACTIVE_REC_STATUSES = new Set(["Configuring", "Scheduled", "Recording", "Stopping"]);
const NON_OVERRIDABLE_REC_STATUSES = new Set(["Stopping", "Stopped", "Completed", "Error", "Failed", "Cancelled"]);

function buildSessionEditorSnapshot(fields) {
  return JSON.stringify(fields);
}

export function SessionsPage({
  devices,
  schemas,
  storageConfig,
  liveProgress,
  lastScanEvent = null,
  lastCommandEvent = null,
  liveUploadEvent = null,
  onRefreshAll,
  reconnectCount = 0,
}) {
  const [sessions, setSessions] = useState([]);
  const [sessionSearch, setSessionSearch] = useState("");
  const [selectedSessionId, setSelectedSessionId] = useState("");
  const [recordings, setRecordings] = useState([]);
  const [sessionUploads, setSessionUploads] = useState([]);
  const [validation, setValidation] = useState(null);
  const [showEditor, setShowEditor] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [wizardStep, setWizardStep] = useState(1);
  const [modalError, setModalError] = useState("");
  const [busyAction, setBusyAction] = useState("");
  const [savingSession, setSavingSession] = useState(false);
  const [scanningByDevice, setScanningByDevice] = useState({});
  const [pendingScanCmdByDevice, setPendingScanCmdByDevice] = useState({});
  const [scanNotice, setScanNotice] = useState(null);
  const [qualityReport, setQualityReport] = useState(null);
  const [qualityLoading, setQualityLoading] = useState(false);
  const [qualityError, setQualityError] = useState("");
  const [qualityTargetPipeline, setQualityTargetPipeline] = useState("");
  const [editorBaseline, setEditorBaseline] = useState("");
  const [confirmDiscardEditor, setConfirmDiscardEditor] = useState(false);
  const selectedSessionIdRef = useRef(selectedSessionId);
  selectedSessionIdRef.current = selectedSessionId;
  const recordingsReqRef = useRef(0);
  const uploadsReqRef = useRef(0);
  const networksReqSeqRef = useRef({});
  const editorOpenSeqRef = useRef(0);
  const scanTimersRef = useRef({});
  const showEditorRef = useRef(showEditor);
  showEditorRef.current = showEditor;
  const pendingScanCmdRef = useRef({});
  const lastHandledScanRef = useRef(lastScanEvent);
  const lastHandledCmdRef = useRef(lastCommandEvent);
  const { notice, clearNotice, showError, showSuccess, showInfo } = useNotice();

  // Session form state
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [selectedReceivers, setSelectedReceivers] = useState([]);
  const [deviceNetworks, setDeviceNetworks] = useState({});
  const [networkSelections, setNetworkSelections] = useState({});
  const deviceNetworksRef = useRef(deviceNetworks);
  deviceNetworksRef.current = deviceNetworks;
  const [schemaId, setSchemaId] = useState("");
  const [outputFormats, setOutputFormats] = useState(["CSV"]);
  const [scanInterval, setScanInterval] = useState(0.5);
  const [scanWait, setScanWait] = useState(0.5);
  const [durationSeconds, setDurationSeconds] = useState("");
  const [autoStop, setAutoStop] = useState(true);
  const [recordMissing, setRecordMissing] = useState(true);
  const [scheduledStart, setScheduledStart] = useState("");
  const [destRoot, setDestRoot] = useState("");
  const [dirTemplate, setDirTemplate] = useState("template_b");
  const [sessionFolder, setSessionFolder] = useState("");
  const [filenamePattern, setFilenamePattern] = useState("RSSI_{receiver_id}_{recording_id}");

  const loadSessions = useCallback(
    async ({ preserveNotice = false } = {}) => {
      try {
        const list = await apiRequest("/api/sessions");
        setSessions(list);
        setSelectedSessionId((prev) => (!prev && list.length > 0 ? list[0].session_id : prev));
        if (!preserveNotice) clearNotice();
      } catch (err) {
        showError(err.message);
      }
    },
    [clearNotice, showError]
  );

  const loadRecordings = useCallback(async (sessId) => {
    if (!sessId) return;
    const reqId = ++recordingsReqRef.current;
    try {
      const recs = await apiRequest(`/api/sessions/${encodeURIComponent(sessId)}/recordings`);
      if (recordingsReqRef.current === reqId && selectedSessionIdRef.current === sessId) {
        setRecordings(recs);
      }
    } catch {
      if (recordingsReqRef.current === reqId && selectedSessionIdRef.current === sessId) {
        setRecordings([]);
      }
    }
  }, []);

  const loadSessionUploads = useCallback(async (sessId) => {
    if (!sessId) {
      setSessionUploads([]);
      return;
    }
    const reqId = ++uploadsReqRef.current;
    try {
      const rows = await apiRequest(`/api/uploads?session_id=${encodeURIComponent(sessId)}`);
      if (uploadsReqRef.current === reqId && selectedSessionIdRef.current === sessId) {
        setSessionUploads(Array.isArray(rows) ? rows : []);
      }
    } catch {
      if (uploadsReqRef.current === reqId && selectedSessionIdRef.current === sessId) {
        setSessionUploads([]);
      }
    }
  }, []);

  useEffect(() => {
    loadSessions({ preserveNotice: true });
  }, [loadSessions]);

  const lastReconnectRef = useRef(reconnectCount);
  useEffect(() => {
    if (reconnectCount > 0 && reconnectCount !== lastReconnectRef.current) {
      lastReconnectRef.current = reconnectCount;
      loadSessions({ preserveNotice: true });
      if (selectedSessionId) {
        loadRecordings(selectedSessionId);
        loadSessionUploads(selectedSessionId);
      }
    }
  }, [reconnectCount, selectedSessionId, loadSessions, loadRecordings, loadSessionUploads]);

  useEffect(() => {
    if (selectedSessionId) {
      loadRecordings(selectedSessionId);
      loadSessionUploads(selectedSessionId);
      setValidation(null);
      setQualityReport(null);
      setQualityError("");
    } else {
      setSessionUploads([]);
    }
  }, [selectedSessionId, loadRecordings, loadSessionUploads]);

  useEffect(() => {
    if (!liveUploadEvent || !selectedSessionId) return;
    if (liveUploadEvent.session_id && liveUploadEvent.session_id !== selectedSessionId) return;
    const { _ts, ...patch } = liveUploadEvent;
    if (patch.upload_id) {
      setSessionUploads((prev) => {
        const idx = prev.findIndex((u) => u.upload_id === patch.upload_id);
        if (idx === -1) return [patch, ...prev];
        const next = [...prev];
        next[idx] = { ...next[idx], ...patch };
        return next;
      });
    }
  }, [liveUploadEvent, selectedSessionId]);

  useEffect(() => {
    if (!liveProgress) return;

    if (liveProgress._event === "recording_progress") {
      if (liveProgress.session_id !== selectedSessionId) return;
      setRecordings((prev) => {
        const idx = prev.findIndex((r) => r.recording_id === liveProgress.recording_id);
        if (idx === -1) {
          loadRecordings(selectedSessionId);
          return prev;
        }
        const next = [...prev];
        const prevStatus = next[idx].status;
        next[idx] = {
          ...next[idx],
          status: NON_OVERRIDABLE_REC_STATUSES.has(prevStatus) ? prevStatus : "Recording",
          measurement_count: liveProgress.measurement_count ?? next[idx].measurement_count,
          last_rssi_dbm: liveProgress.last_rssi_dbm ?? next[idx].last_rssi_dbm,
          last_reading_at: liveProgress.last_reading_at ?? next[idx].last_reading_at,
        };
        return next;
      });
      return;
    }

    if (liveProgress._event === "session_updated" || liveProgress._event === "recording_updated") {
      loadSessions({ preserveNotice: true });
      if (liveProgress.session_id === selectedSessionId) {
        loadRecordings(selectedSessionId);
        loadSessionUploads(selectedSessionId);
      }
    }
  }, [liveProgress, selectedSessionId, loadRecordings, loadSessionUploads, loadSessions]);

  const clearScanForDevice = useCallback((devId) => {
    if (scanTimersRef.current[devId]) {
      clearTimeout(scanTimersRef.current[devId]);
      delete scanTimersRef.current[devId];
    }
    if (devId in pendingScanCmdRef.current) {
      const nextRef = { ...pendingScanCmdRef.current };
      delete nextRef[devId];
      pendingScanCmdRef.current = nextRef;
    }
    setScanningByDevice((prev) => {
      if (!prev[devId]) return prev;
      return { ...prev, [devId]: false };
    });
    setPendingScanCmdByDevice((prev) => {
      if (!(devId in prev)) return prev;
      const next = { ...prev };
      delete next[devId];
      return next;
    });
  }, []);

  const clearAllScanState = useCallback(() => {
    Object.values(scanTimersRef.current).forEach((timerId) => clearTimeout(timerId));
    scanTimersRef.current = {};
    pendingScanCmdRef.current = {};
    setScanningByDevice({});
    setPendingScanCmdByDevice({});
    setScanNotice(null);
  }, []);

  useEffect(() => {
    return () => {
      Object.values(scanTimersRef.current).forEach((timerId) => clearTimeout(timerId));
      scanTimersRef.current = {};
    };
  }, []);

  const loadNetworksForDevices = useCallback(async (devIds, { force = true } = {}) => {
    const reqTokens = {};
    for (const id of devIds) {
      reqTokens[id] = (networksReqSeqRef.current[id] || 0) + 1;
      networksReqSeqRef.current[id] = reqTokens[id];
    }
    const accepted = {};
    await Promise.all(
      devIds.map(async (id) => {
        if (!force && deviceNetworksRef.current[id]) {
          if (networksReqSeqRef.current[id] === reqTokens[id]) {
            accepted[id] = deviceNetworksRef.current[id];
          }
          return;
        }
        try {
          const list = await apiRequest(`/api/devices/${encodeURIComponent(id)}/networks`);
          if (networksReqSeqRef.current[id] === reqTokens[id]) {
            accepted[id] = list;
          }
        } catch {
          if (networksReqSeqRef.current[id] === reqTokens[id]) {
            accepted[id] = [];
          }
        }
      })
    );
    if (Object.keys(accepted).length > 0) {
      setDeviceNetworks((prev) => {
        const merged = { ...prev, ...accepted };
        deviceNetworksRef.current = merged;
        return merged;
      });
    }
    return { ...deviceNetworksRef.current, ...accepted };
  }, []);

  useEffect(() => {
    if (!lastScanEvent || lastScanEvent === lastHandledScanRef.current) return;
    lastHandledScanRef.current = lastScanEvent;
    if (!showEditorRef.current || !lastScanEvent.device_id) return;
    const devId = lastScanEvent.device_id;
    clearScanForDevice(devId);
    loadNetworksForDevices([devId], { force: true });
    setScanNotice({
      type: "success",
      text: `اكتمل مسح Wi-Fi للجهاز ${isolateLtr(devId)} (${lastScanEvent.networks?.length ?? 0} شبكة). تم الحفاظ على اختياراتك الحالية.`,
    });
  }, [lastScanEvent, clearScanForDevice, loadNetworksForDevices]);

  useEffect(() => {
    if (!lastCommandEvent || lastCommandEvent === lastHandledCmdRef.current) return;
    if (!showEditorRef.current || !lastCommandEvent.command_id) return;
    if (lastCommandEvent.status !== "failed" && lastCommandEvent.status !== "timed_out") return;
    const matchedEntry = Object.entries(pendingScanCmdRef.current).find(
      ([, cmdId]) => cmdId === lastCommandEvent.command_id
    );
    if (!matchedEntry) return;
    lastHandledCmdRef.current = lastCommandEvent;
    const [devId] = matchedEntry;
    clearScanForDevice(devId);
    setScanNotice({
      type: "danger",
      text:
        translateBackendMessage(lastCommandEvent.error_message) ||
        `فشل تنفيذ أمر مسح Wi-Fi للجهاز ${isolateLtr(devId)}.`,
    });
  }, [lastCommandEvent, pendingScanCmdByDevice, clearScanForDevice]);

  const handleScanDeviceNetworks = async (devId) => {
    if (!devId) return;
    if (scanTimersRef.current[devId]) {
      clearTimeout(scanTimersRef.current[devId]);
      delete scanTimersRef.current[devId];
    }
    setScanningByDevice((prev) => ({ ...prev, [devId]: true }));
    setScanNotice({
      type: "info",
      text: `تم إرسال أمر مسح Wi-Fi للجهاز ${isolateLtr(devId)}. بانتظار نتائج جهاز الاستقبال...`,
    });
    try {
      const cmd = await apiRequest(`/api/devices/${encodeURIComponent(devId)}/scan`, { method: "POST" });
      if (!showEditorRef.current) return;
      const cmdId = cmd?.command_id || "";
      pendingScanCmdRef.current = { ...pendingScanCmdRef.current, [devId]: cmdId };
      setPendingScanCmdByDevice((prev) => ({ ...prev, [devId]: cmdId }));
      scanTimersRef.current[devId] = setTimeout(() => {
        delete scanTimersRef.current[devId];
        if (!showEditorRef.current) return;
        const nextRef = { ...pendingScanCmdRef.current };
        delete nextRef[devId];
        pendingScanCmdRef.current = nextRef;
        setScanningByDevice((prev) => ({ ...prev, [devId]: false }));
        setPendingScanCmdByDevice((prev) => {
          const next = { ...prev };
          delete next[devId];
          return next;
        });
        setScanNotice({
          type: "danger",
          text: `انتهت مهلة انتظار نتائج مسح Wi-Fi للجهاز ${isolateLtr(devId)} (15 ثانية) دون استجابة.`,
        });
      }, 15000);
    } catch (err) {
      if (!showEditorRef.current) return;
      setScanningByDevice((prev) => ({ ...prev, [devId]: false }));
      setScanNotice({
        type: "danger",
        text: translateBackendMessage(err.message) || err.message,
      });
    }
  };

  const handleScanAllSelected = () => {
    const onlineTargets = selectedReceivers.filter(
      (id) => devices.find((d) => d.device_id === id)?.online
    );
    if (onlineTargets.length === 0) {
      setScanNotice({
        type: "danger",
        text: "لا توجد أجهزة استقبال متصلة حالياً من بين الأجهزة المختارة.",
      });
      return;
    }
    onlineTargets.forEach((id) => handleScanDeviceNetworks(id));
  };

  const openCreateModal = async () => {
    const openSeq = ++editorOpenSeqRef.current;
    clearNotice();
    clearAllScanState();
    lastHandledScanRef.current = lastScanEvent;
    lastHandledCmdRef.current = lastCommandEvent;
    setModalError("");
    setEditingId(null);
    setWizardStep(1);
    const nextName = `تجربة ${formatTime(new Date().toISOString())}`;
    const enabledIds = devices.filter((d) => d.enabled).map((d) => d.device_id);
    const nextSchemaId = schemas[0]?.schema_id || "";
    const nextFormats = schemas[0]?.output_formats || ["CSV"];
    const nextDestRoot = storageConfig?.default_root || "";
    const nextPattern = "RSSI_{receiver_id}_{recording_id}";

    setName(nextName);
    setDescription("");
    setSelectedReceivers(enabledIds);
    setSchemaId(nextSchemaId);
    setOutputFormats(nextFormats);
    setScanInterval(0.5);
    setScanWait(0.5);
    setDurationSeconds("");
    setAutoStop(true);
    setRecordMissing(true);
    setScheduledStart("");
    setDestRoot(nextDestRoot);
    setDirTemplate("template_b");
    setSessionFolder("");
    setFilenamePattern(nextPattern);

    const netsMap = await loadNetworksForDevices(devices.map((d) => d.device_id), { force: true });
    if (editorOpenSeqRef.current !== openSeq) return;
    const initSel = {};
    for (const id of enabledIds) {
      initSel[id] = (netsMap[id] || [])
        .filter((n) => n.selected)
        .map((n) => ({ bssid: n.bssid, ssid: n.ssid, transmitter_id: n.transmitter_id }));
    }
    setNetworkSelections(initSel);
    setEditorBaseline(
      buildSessionEditorSnapshot({
        name: nextName,
        description: "",
        selectedReceivers: enabledIds,
        networkSelections: initSel,
        schemaId: nextSchemaId,
        outputFormats: nextFormats,
        scanInterval: 0.5,
        scanWait: 0.5,
        durationSeconds: "",
        autoStop: true,
        recordMissing: true,
        scheduledStart: "",
        destRoot: nextDestRoot,
        dirTemplate: "template_b",
        sessionFolder: "",
        filenamePattern: nextPattern,
      })
    );
    setShowEditor(true);
  };

  const openEditModal = async (sess) => {
    const openSeq = ++editorOpenSeqRef.current;
    clearNotice();
    clearAllScanState();
    lastHandledScanRef.current = lastScanEvent;
    lastHandledCmdRef.current = lastCommandEvent;
    setModalError("");
    setEditingId(sess.session_id);
    setWizardStep(1);
    const rc = sess.recording_config || {};
    const sc = sess.storage_config || {};
    const nextName = sess.name;
    const nextDesc = sess.description || "";
    const nextReceivers = sess.selected_receivers || [];
    const nextNetSel = sess.network_selections || {};
    const nextSchemaId = sess.schema_id;
    const nextFormats = sess.output_formats || ["CSV"];
    const nextInterval = rc.scan_interval_seconds ?? 0.5;
    const nextWait = rc.scan_wait_seconds ?? 0.5;
    const nextDuration = rc.duration_seconds ?? "";
    const nextAutoStop = rc.auto_stop ?? true;
    const nextRecordMissing = rc.record_missing_networks ?? true;
    const nextScheduled = toLocalDateTimeInput(rc.scheduled_start_at);
    const nextDestRoot = sc.destination_root || storageConfig?.default_root || "";
    const nextTemplate = sc.directory_template || "template_b";
    const nextFolder = sc.session_folder_name || "";
    const nextPattern = sc.filename_pattern || "RSSI_{receiver_id}_{recording_id}";

    setName(nextName);
    setDescription(nextDesc);
    setSelectedReceivers(nextReceivers);
    setNetworkSelections(nextNetSel);
    setSchemaId(nextSchemaId);
    setOutputFormats(nextFormats);
    setScanInterval(nextInterval);
    setScanWait(nextWait);
    setDurationSeconds(nextDuration);
    setAutoStop(nextAutoStop);
    setRecordMissing(nextRecordMissing);
    setScheduledStart(nextScheduled);
    setDestRoot(nextDestRoot);
    setDirTemplate(nextTemplate);
    setSessionFolder(nextFolder);
    setFilenamePattern(nextPattern);

    setEditorBaseline(
      buildSessionEditorSnapshot({
        name: nextName,
        description: nextDesc,
        selectedReceivers: nextReceivers,
        networkSelections: nextNetSel,
        schemaId: nextSchemaId,
        outputFormats: nextFormats,
        scanInterval: nextInterval,
        scanWait: nextWait,
        durationSeconds: nextDuration,
        autoStop: nextAutoStop,
        recordMissing: nextRecordMissing,
        scheduledStart: nextScheduled,
        destRoot: nextDestRoot,
        dirTemplate: nextTemplate,
        sessionFolder: nextFolder,
        filenamePattern: nextPattern,
      })
    );
    await loadNetworksForDevices(devices.map((d) => d.device_id), { force: true });
    if (editorOpenSeqRef.current !== openSeq) return;
    setShowEditor(true);
  };

  const toggleReceiver = async (devId) => {
    if (selectedReceivers.includes(devId)) {
      setSelectedReceivers((prev) => prev.filter((id) => id !== devId));
    } else {
      setSelectedReceivers((prev) => [...prev, devId]);
      const netsMap = await loadNetworksForDevices([devId], { force: true });
      setNetworkSelections((prev) => {
        if (prev[devId]) return prev;
        return {
          ...prev,
          [devId]: (netsMap[devId] || [])
            .filter((n) => n.selected)
            .map((n) => ({ bssid: n.bssid, ssid: n.ssid, transmitter_id: n.transmitter_id })),
        };
      });
    }
  };

  const toggleSessionNetwork = (devId, net) => {
    setNetworkSelections((prev) => {
      const current = prev[devId] || [];
      const exists = current.some((x) => x.bssid === net.bssid);
      const next = exists
        ? current.filter((x) => x.bssid !== net.bssid)
        : [...current, { bssid: net.bssid, ssid: net.ssid, transmitter_id: net.transmitter_id }];
      return { ...prev, [devId]: next };
    });
  };

  const applySavedDeviceSelections = (devId) => {
    const nets = deviceNetworks[devId] || [];
    setNetworkSelections((prev) => ({
      ...prev,
      [devId]: nets
        .filter((n) => n.selected)
        .map((n) => ({ bssid: n.bssid, ssid: n.ssid, transmitter_id: n.transmitter_id })),
    }));
  };

  const toggleFormat = (fmt) => {
    setOutputFormats((prev) =>
      prev.includes(fmt) ? (prev.length > 1 ? prev.filter((f) => f !== fmt) : prev) : [...prev, fmt]
    );
  };

  const selectedSchemaObj = useMemo(
    () => schemas.find((item) => item.schema_id === schemaId) || null,
    [schemas, schemaId]
  );

  const handleSchemaChange = (nextId) => {
    setSchemaId(nextId);
    const sc = schemas.find((item) => item.schema_id === nextId);
    if (sc?.output_formats?.length && !editingId) {
      setOutputFormats([...sc.output_formats]);
    }
  };

  const validateWizardStep = (stepToCheck) => {
    if (stepToCheck === 1) {
      if (!name.trim()) {
        setModalError("يرجى إدخال اسم الجلسة قبل المتابعة.");
        return false;
      }
      if (!schemaId) {
        setModalError("يرجى اختيار بنية البيانات.");
        return false;
      }
      if (selectedReceivers.length === 0) {
        setModalError("يرجى اختيار جهاز استقبال واحد على الأقل.");
        return false;
      }
    }
    if (stepToCheck === 3) {
      if (!(Number(scanInterval) > 0) || !(Number(scanWait) > 0)) {
        setModalError("يجب أن يكون فاصل المسح وزمن الانتظار أكبر من صفر.");
        return false;
      }
    }
    return true;
  };

  const goToWizardStep = (targetStep) => {
    setModalError("");
    if (targetStep > wizardStep && !validateWizardStep(wizardStep)) {
      return;
    }
    setWizardStep(targetStep);
  };

  const handleSaveSession = async (e) => {
    e.preventDefault();
    if (!editingId && wizardStep < 4) {
      goToWizardStep(wizardStep + 1);
      return;
    }
    setModalError("");
    clearNotice();
    setSavingSession(true);
    const payload = {
      name: name.trim(),
      description,
      selected_receivers: selectedReceivers,
      network_selections: networkSelections,
      schema_id: schemaId,
      output_formats: outputFormats,
      recording_config: {
        scan_interval_seconds: Number(scanInterval),
        scan_wait_seconds: Number(scanWait),
        duration_seconds: durationSeconds ? Number(durationSeconds) : null,
        auto_stop: Boolean(autoStop),
        record_missing_networks: Boolean(recordMissing),
        scheduled_start_at: scheduledStart ? new Date(scheduledStart).toISOString() : null,
      },
      storage_config: {
        destination_root: destRoot || null,
        directory_template: dirTemplate,
        session_folder_name: sessionFolder.trim() || null,
        filename_pattern: filenamePattern.trim() || "RSSI_{receiver_id}_{recording_id}",
      },
    };
    try {
      let saved;
      if (editingId) {
        saved = await apiRequest(`/api/sessions/${editingId}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
      } else {
        saved = await apiRequest("/api/sessions", {
          method: "POST",
          body: JSON.stringify(payload),
        });
      }
      setShowEditor(false);
      setValidation(null);
      await loadSessions({ preserveNotice: true });
      setSelectedSessionId(saved.session_id);
      showSuccess(`تم حفظ الجلسة «${saved.name}».`);
    } catch (err) {
      setModalError(err.message);
    } finally {
      setSavingSession(false);
    }
  };

  const fetchValidation = async () => {
    if (!selectedSessionId) return;
    try {
      const res = await apiRequest(`/api/sessions/${selectedSessionId}/validate`, { method: "POST" });
      setValidation(res);
    } catch {
      // Keep main error if validation request itself failed
    }
  };

  const handleValidate = async () => {
    if (!selectedSessionId) return;
    clearNotice();
    setBusyAction("validate");
    try {
      const res = await apiRequest(`/api/sessions/${selectedSessionId}/validate`, { method: "POST" });
      setValidation(res);
    } catch (err) {
      showError(err.message);
    } finally {
      setBusyAction("");
    }
  };

  const handleStart = async (deviceIds = null, excludeOffline = false) => {
    if (!selectedSessionId) return;
    clearNotice();
    setBusyAction(deviceIds ? `start:${deviceIds.join(",")}` : "start_all");
    try {
      const res = await apiRequest(`/api/sessions/${selectedSessionId}/start`, {
        method: "POST",
        body: JSON.stringify({ device_ids: deviceIds, exclude_offline: excludeOffline }),
      });
      setValidation(null);
      showSuccess(`تم إرسال أمر بدء التسجيل إلى ${res.recordings?.length || 0} جهاز استقبال.`);
      loadSessions({ preserveNotice: true });
      loadRecordings(selectedSessionId);
      onRefreshAll();
    } catch (err) {
      showError(err.message);
      fetchValidation();
    } finally {
      setBusyAction("");
    }
  };

  const handleStop = async (deviceIds = null) => {
    if (!selectedSessionId) return;
    clearNotice();
    setBusyAction(deviceIds ? `stop:${deviceIds.join(",")}` : "stop_all");
    try {
      await apiRequest(`/api/sessions/${selectedSessionId}/stop`, {
        method: "POST",
        body: JSON.stringify({ device_ids: deviceIds }),
      });
      setValidation(null);
      showInfo("تم إرسال أمر إيقاف التسجيل.");
      loadSessions({ preserveNotice: true });
      loadRecordings(selectedSessionId);
      onRefreshAll();
    } catch (err) {
      showError(err.message);
    } finally {
      setBusyAction("");
    }
  };

  const handleRefreshSession = async () => {
    if (!selectedSessionId) return;
    clearNotice();
    setBusyAction("refresh");
    try {
      await Promise.all([loadSessions({ preserveNotice: true }), loadRecordings(selectedSessionId)]);
    } finally {
      setBusyAction("");
    }
  };

  const handleRunQualityCheck = async (pipelineOverride = qualityTargetPipeline) => {
    if (!selectedSessionId) return;
    const reqSessionId = selectedSessionId;
    setQualityLoading(true);
    setQualityError("");
    try {
      const q = pipelineOverride
        ? `?target_pipeline=${encodeURIComponent(pipelineOverride)}`
        : "";
      const res = await apiRequest(`/api/sessions/${encodeURIComponent(reqSessionId)}/quality-check${q}`);
      if (selectedSessionIdRef.current === reqSessionId) {
        setQualityReport(res);
      }
    } catch (err) {
      if (selectedSessionIdRef.current === reqSessionId) {
        setQualityError(err.message);
      }
    } finally {
      setQualityLoading(false);
    }
  };

  const filteredSessions = useMemo(() => {
    const q = sessionSearch.trim().toLowerCase();
    if (!q) return sessions;
    return sessions.filter(
      (s) => s.name.toLowerCase().includes(q) || s.session_id.toLowerCase().includes(q)
    );
  }, [sessions, sessionSearch]);

  const currentSession = sessions.find((s) => s.session_id === selectedSessionId);

  const latestRecordingByDevice = useMemo(() => {
    const map = {};
    for (const r of recordings) {
      if (!map[r.device_id]) {
        map[r.device_id] = r;
      }
    }
    return map;
  }, [recordings]);

  const hasActiveRecordings = useMemo(
    () => recordings.some((r) => ACTIVE_REC_STATUSES.has(r.status)),
    [recordings]
  );

  const totalMeasurements = useMemo(
    () => Object.values(latestRecordingByDevice).reduce((acc, r) => acc + (r.measurement_count || 0), 0),
    [latestRecordingByDevice]
  );

  const storagePathPreview = useMemo(() => {
    const folder = sessionFolder.trim() || "{session_id}";
    const stem = filenamePattern.trim() || "RSSI_{receiver_id}_{recording_id}";
    const ext = (outputFormats[0] || "CSV").toLowerCase();
    if (dirTemplate === "template_a") return `${folder}/rx-01/${stem}.${ext}`;
    if (dirTemplate === "template_c") return `${folder}/rx-01/YYYY-MM-DD/${stem}.${ext}`;
    return `${folder}/rx-01/rec-xxxx/${stem}.${ext}`;
  }, [sessionFolder, filenamePattern, dirTemplate, outputFormats]);

  const currentEditorSnapshot = useMemo(
    () =>
      buildSessionEditorSnapshot({
        name,
        description,
        selectedReceivers,
        networkSelections,
        schemaId,
        outputFormats,
        scanInterval,
        scanWait,
        durationSeconds,
        autoStop,
        recordMissing,
        scheduledStart,
        destRoot,
        dirTemplate,
        sessionFolder,
        filenamePattern,
      }),
    [
      name,
      description,
      selectedReceivers,
      networkSelections,
      schemaId,
      outputFormats,
      scanInterval,
      scanWait,
      durationSeconds,
      autoStop,
      recordMissing,
      scheduledStart,
      destRoot,
      dirTemplate,
      sessionFolder,
      filenamePattern,
    ]
  );

  const isEditorDirty = showEditor && editorBaseline !== "" && currentEditorSnapshot !== editorBaseline;

  const closeEditorDirectly = () => {
    clearAllScanState();
    setModalError("");
    setShowEditor(false);
  };

  const requestCloseEditor = () => {
    if (isEditorDirty) {
      setConfirmDiscardEditor(true);
      return;
    }
    closeEditorDirectly();
  };

  return (
    <>
      <div className="split-layout">
        <div className="card">
          <div className="card-header">
            <h3 className="card-title">
              <Radio size={16} /> جلسات التسجيل
            </h3>
            <button type="button" className="btn btn-primary btn-sm" onClick={openCreateModal}>
              <Plus size={14} /> جلسة جديدة
            </button>
          </div>

          {sessions.length > 0 && (
            <PageToolbar
              search={sessionSearch}
              onSearchChange={setSessionSearch}
              searchPlaceholder="بحث عن جلسة..."
              searchLabel="البحث في جلسات التسجيل"
            />
          )}

          <div style={{ display: "flex", flexDirection: "column", gap: 8, maxHeight: 540, overflowY: "auto" }}>
            {sessions.length === 0 ? (
              <EmptyState
                compact
                icon={Radio}
                title="لا توجد جلسات تسجيل بعد"
                description="أنشئ جلسة جديدة لاختيار أجهزة الاستقبال والشبكات وبدء تسجيل قياسات RSSI."
              />
            ) : filteredSessions.length === 0 ? (
              <EmptyState compact icon={Search} title="لا توجد جلسات مطابقة" />
            ) : (
              filteredSessions.map((s) => (
                <SelectableCard
                  key={s.session_id}
                  active={s.session_id === selectedSessionId}
                  onClick={() => {
                    clearNotice();
                    setSelectedSessionId(s.session_id);
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                    <strong style={{ fontSize: 13.5 }}>{s.name}</strong>
                    <StatusBadge status={s.status} />
                  </div>
                  <div style={{ fontSize: 11.5, color: "var(--text-muted)", marginTop: 2 }}>
                    <span className="mono" dir="ltr">{s.session_id}</span> • {s.selected_receivers.length} أجهزة •{" "}
                    <span className="mono" dir="ltr">v{s.schema_version}</span>
                  </div>
                </SelectableCard>
              ))
            )}
          </div>
        </div>

        <div className="card">
          {!currentSession ? (
            <EmptyState
              icon={Radio}
              title="اختر جلسة أو أنشئ جلسة جديدة"
              description="من هنا يمكنك فحص جاهزية الأجهزة، بدء التسجيل المتزامن، ومراقبة عدد القياسات وآخر RSSI مباشرة."
              action={
                <button type="button" className="btn btn-primary" onClick={openCreateModal}>
                  <Plus size={15} /> إنشاء جلسة جديدة
                </button>
              }
            />
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
              <div className="card-header action-bar-sticky" style={{ marginBottom: 0 }}>
                <div>
                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                    <h3 className="card-title">{currentSession.name}</h3>
                    <StatusBadge status={currentSession.status} />
                  </div>
                  <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 3 }}>
                    <span className="mono" dir="ltr">{currentSession.session_id}</span> • البنية:{" "}
                    <span className="mono" dir="ltr">
                      {currentSession.schema_id} (v{currentSession.schema_version})
                    </span>{" "}
                    • الصيغ: <span className="mono" dir="ltr">{currentSession.output_formats.join(", ")}</span>
                  </div>
                  {currentSession.description && (
                    <div style={{ fontSize: 12.5, color: "var(--text-secondary)", marginTop: 4 }}>
                      {currentSession.description}
                    </div>
                  )}
                </div>
                <div className="row-actions">
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={currentSession.status === "Recording" || hasActiveRecordings}
                    onClick={() => openEditModal(currentSession)}
                  >
                    <Edit3 size={13} /> تعديل
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={busyAction === "validate"}
                    onClick={handleValidate}
                  >
                    <CheckCircle2 size={13} /> {busyAction === "validate" ? "جاري الفحص..." : "فحص الجاهزية"}
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm btn-success"
                    disabled={busyAction === "start_all"}
                    onClick={() => handleStart(null, false)}
                  >
                    <Play size={13} /> {busyAction === "start_all" ? "جاري البدء..." : "بدء الكل المحدد"}
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm btn-danger"
                    disabled={!hasActiveRecordings || busyAction === "stop_all"}
                    onClick={() => handleStop(null)}
                  >
                    <Square size={13} /> {busyAction === "stop_all" ? "جاري الإيقاف..." : "إيقاف الكل المحدد"}
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={qualityLoading}
                    onClick={() => handleRunQualityCheck(qualityTargetPipeline)}
                  >
                    <Activity size={13} /> {qualityLoading ? "جاري الفحص..." : "فحص جودة التسجيل"}
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm"
                    title="تحديث حالة التسجيل"
                    disabled={busyAction === "refresh"}
                    onClick={handleRefreshSession}
                  >
                    <RefreshCw size={13} className={busyAction === "refresh" ? "spin" : ""} />
                  </button>
                </div>
              </div>

              <div className="kv-grid">
                <div className="kv-item">
                  <div className="kv-label">فاصل المسح / الانتظار</div>
                  <div className="kv-value mono" dir="ltr">
                    {currentSession.recording_config?.scan_interval_seconds ?? 0.5}s /{" "}
                    {currentSession.recording_config?.scan_wait_seconds ?? 0.5}s
                  </div>
                </div>
                <div className="kv-item">
                  <div className="kv-label">المدة المحددة</div>
                  <div className="kv-value mono" dir="ltr">
                    {currentSession.recording_config?.duration_seconds
                      ? `${currentSession.recording_config.duration_seconds}s`
                      : "مستمر حتى الإيقاف"}
                  </div>
                </div>
                <div className="kv-item">
                  <div className="kv-label">إجمالي العينات (آخر تشغيل)</div>
                  <div className="kv-value mono" dir="ltr">{totalMeasurements}</div>
                </div>
                <div className="kv-item">
                  <div className="kv-label">تاريخ الإنشاء / البدء المجدول</div>
                  <div className="kv-value mono" dir="ltr" style={{ fontSize: 12 }}>
                    {currentSession.scheduled_start_at ? (
                      <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                        <Clock size={12} /> {formatDateTime(currentSession.scheduled_start_at)}
                      </span>
                    ) : (
                      formatDateTime(currentSession.created_at)
                    )}
                  </div>
                </div>
              </div>

              <AlertBanner notice={notice} onClose={clearNotice} />

              <QualityReportPanel
                report={qualityReport}
                loading={qualityLoading}
                error={qualityError}
                targetPipeline={qualityTargetPipeline}
                onChangeTargetPipeline={(nextPipeline) => {
                  setQualityTargetPipeline(nextPipeline);
                  handleRunQualityCheck(nextPipeline);
                }}
                onRunCheck={(p) => handleRunQualityCheck(p)}
                onClose={() => {
                  setQualityReport(null);
                  setQualityError("");
                }}
              />

              <LiveGroundTruthLogger
                session={currentSession}
                isRecording={currentSession.status === "Recording" || recordings.some((r) => r.status === "Recording")}
                reconnectCount={reconnectCount}
              />

              {validation && (
                <div
                  className={`alert ${validation.valid ? "alert-success" : "alert-warning"}`}
                  style={{ flexDirection: "column" }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", width: "100%", gap: 8 }}>
                    <div style={{ fontWeight: 600 }}>
                      {validation.valid
                        ? "تم اجتياز فحص الجاهزية قبل البدء بنجاح."
                        : "اكتشف فحص الجاهزية الملاحظات التالية:"}
                    </div>
                    <button
                      type="button"
                      className="alert-close"
                      onClick={() => setValidation(null)}
                      aria-label="إغلاق"
                    >
                      ×
                    </button>
                  </div>
                  {validation.issues.map((iss, idx) => (
                    <div key={idx} style={{ fontSize: 12.5 }}>
                      [{iss.severity === "error" ? "خطأ" : "تنبيه"}] {iss.device_id ? `${isolateLtr(iss.device_id)}: ` : ""}
                      {translateBackendMessage(iss.message)}
                    </div>
                  ))}
                  {validation.offline_devices.length > 0 && (
                    <div style={{ marginTop: 6 }}>
                      <button
                        type="button"
                        className="btn btn-sm btn-primary"
                        onClick={() => handleStart(null, true)}
                      >
                        <AlertTriangle size={13} /> استبعاد غير المتصلة ({validation.offline_devices.join("، ")}) والبدء بالمتصلة فقط
                      </button>
                    </div>
                  )}
                </div>
              )}

              <div>
                <div className="field-label" style={{ marginBottom: 8 }}>
                  أجهزة الاستقبال المشاركة ({currentSession.selected_receivers.length})
                </div>
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>جهاز الاستقبال</th>
                        <th>الشبكات المختارة</th>
                        <th>آخر تسجيل</th>
                        <th>الحالة</th>
                        <th>حالة الرفع</th>
                        <th>عدد القياسات</th>
                        <th>آخر RSSI</th>
                        <th>التحكم</th>
                      </tr>
                    </thead>
                    <tbody>
                      {currentSession.selected_receivers.map((devId) => {
                        const dev = devices.find((d) => d.device_id === devId);
                        const devHealth = extractDeviceHealth(dev);
                        const targets = currentSession.network_selections?.[devId] || [];
                        const rec = latestRecordingByDevice[devId];
                        const recUpload = summarizeRecordingUploadStatus(rec, sessionUploads, dev);
                        const isRecActive = rec && ACTIVE_REC_STATUSES.has(rec.status);
                        return (
                          <tr key={devId}>
                            <td>
                              <div className="mono" dir="ltr" style={{ fontWeight: 600, marginBottom: 3 }}>
                                {devId}
                              </div>
                              <StatusBadge status={dev?.online ? "Connected" : "Offline"} />
                              <div style={{ fontSize: 11, color: "var(--text-muted)", marginTop: 4 }}>
                                الطابور:{" "}
                                {devHealth.hasUploadQueue
                                  ? `انتظار ${devHealth.queuedTotal} • مكتمل ${devHealth.queue.completed}${devHealth.queue.failed > 0 ? ` • فشل ${devHealth.queue.failed}` : ""}`
                                  : UNAVAILABLE_LABEL}
                              </div>
                              <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
                                الساعة: {devHealth.clockLabel} • القرص:{" "}
                                <span
                                  className="mono"
                                  dir="ltr"
                                  style={devHealth.diskLow ? { color: "var(--warning)", fontWeight: 600 } : undefined}
                                >
                                  {devHealth.diskLabel}
                                </span>
                              </div>
                              {devHealth.uploadErrorText && (
                                <div style={{ color: "var(--danger)", fontSize: 11, marginTop: 2 }} title={devHealth.uploadErrorText}>
                                  {devHealth.uploadErrorText.length > 40
                                    ? `${devHealth.uploadErrorText.slice(0, 40)}...`
                                    : devHealth.uploadErrorText}
                                </div>
                              )}
                            </td>
                            <td className="mono" dir="ltr" style={{ fontSize: 11.5 }}>
                              {targets.length === 0
                                ? "لا يوجد"
                                : targets.map((t) => `${t.transmitter_id || t.ssid || t.bssid}`).join(", ")}
                            </td>
                            <td className="mono" dir="ltr" style={{ fontSize: 11.5 }}>
                              {rec?.recording_id || "—"}
                            </td>
                            <td>
                              <StatusBadge status={rec?.status || "Idle"} />
                              {rec?.error_message && (
                                <div style={{ color: "var(--danger)", fontSize: 11, marginTop: 3 }}>
                                  {translateBackendMessage(rec.error_message)}
                                </div>
                              )}
                            </td>
                            <td style={{ fontSize: 11.5 }}>
                              {recUpload.badgeStatus ? (
                                <div style={{ display: "flex", flexDirection: "column", gap: 3, alignItems: "flex-start" }}>
                                  <StatusBadge status={recUpload.badgeStatus} />
                                  <span style={{ color: "var(--text-muted)", fontSize: 11 }}>{recUpload.label}</span>
                                </div>
                              ) : (
                                <span style={{ color: "var(--text-muted)" }}>{recUpload.label}</span>
                              )}
                              {recUpload.errorText && (
                                <div style={{ color: "var(--danger)", fontSize: 11, marginTop: 2 }} title={recUpload.errorText}>
                                  {recUpload.errorText.length > 40
                                    ? `${recUpload.errorText.slice(0, 40)}...`
                                    : recUpload.errorText}
                                </div>
                              )}
                            </td>
                            <td className="mono" dir="ltr">{rec?.measurement_count ?? 0}</td>
                            <td className="mono" dir="ltr">
                              {rec?.last_rssi_dbm != null ? `${rec.last_rssi_dbm} dBm` : "—"}
                            </td>
                            <td>
                              <div className="row-actions">
                                <button
                                  type="button"
                                  className="btn btn-sm btn-success"
                                  disabled={!dev?.online || isRecActive || busyAction === `start:${devId}`}
                                  onClick={() => handleStart([devId], false)}
                                >
                                  <Play size={12} /> بدء
                                </button>
                                <button
                                  type="button"
                                  className="btn btn-sm btn-danger"
                                  disabled={!isRecActive || busyAction === `stop:${devId}`}
                                  onClick={() => handleStop([devId])}
                                >
                                  <Square size={12} /> إيقاف
                                </button>
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>

              {recordings.length > 0 && (
                <div>
                  <div className="field-label" style={{ marginBottom: 8, display: "flex", alignItems: "center", gap: 6 }}>
                    <History size={14} /> سجل التشغيلات والتسجيلات ({recordings.length})
                  </div>
                  <div className="table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>معرف التسجيل</th>
                          <th>الجهاز</th>
                          <th>الحالة</th>
                          <th>حالة الرفع</th>
                          <th>العينات</th>
                          <th>بدء التسجيل</th>
                          <th>انتهاء التسجيل</th>
                          <th>ملاحظات</th>
                        </tr>
                      </thead>
                      <tbody>
                        {recordings.map((r) => {
                          const dev = devices.find((d) => d.device_id === r.device_id);
                          const recUpload = summarizeRecordingUploadStatus(r, sessionUploads, dev);
                          return (
                          <tr key={r.recording_id}>
                            <td className="mono" dir="ltr" style={{ fontSize: 11.5 }}>{r.recording_id}</td>
                            <td className="mono" dir="ltr">{r.device_id}</td>
                            <td><StatusBadge status={r.status} /></td>
                            <td style={{ fontSize: 11.5 }}>
                              {recUpload.badgeStatus ? (
                                <div style={{ display: "flex", flexDirection: "column", gap: 3, alignItems: "flex-start" }}>
                                  <StatusBadge status={recUpload.badgeStatus} />
                                  <span style={{ color: "var(--text-muted)", fontSize: 11 }}>{recUpload.label}</span>
                                </div>
                              ) : (
                                <span style={{ color: "var(--text-muted)" }}>{recUpload.label}</span>
                              )}
                              {recUpload.errorText && (
                                <div style={{ color: "var(--danger)", fontSize: 11, marginTop: 2 }} title={recUpload.errorText}>
                                  {recUpload.errorText.length > 40
                                    ? `${recUpload.errorText.slice(0, 40)}...`
                                    : recUpload.errorText}
                                </div>
                              )}
                            </td>
                            <td className="mono" dir="ltr">{r.measurement_count}</td>
                            <td className="mono" dir="ltr" style={{ fontSize: 11.5 }}>
                              {r.started_at ? formatDateTime(r.started_at) : "—"}
                            </td>
                            <td className="mono" dir="ltr" style={{ fontSize: 11.5 }}>
                              {r.stopped_at ? formatDateTime(r.stopped_at) : "—"}
                            </td>
                            <td style={{ color: "var(--danger)", fontSize: 11.5 }}>
                              {r.error_message ? translateBackendMessage(r.error_message) : "—"}
                            </td>
                          </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {showEditor && (
        <Modal
          title={editingId ? "تعديل جلسة التسجيل" : "إنشاء جلسة تسجيل جديدة"}
          closeOnBackdrop={false}
          dirty={isEditorDirty}
          onClose={closeEditorDirectly}
          maxWidth="900px"
        >
          <form onSubmit={handleSaveSession} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
            <AlertBanner type="danger" onClose={() => setModalError("")}>
              {modalError}
            </AlertBanner>

            {!editingId ? (
              <>
                <div className="wizard-stepper" role="tablist" aria-label="خطوات إنشاء جلسة التسجيل">
                  {SESSION_WIZARD_STEPS.map((st) => {
                    const isActive = wizardStep === st.id;
                    const isDone = wizardStep > st.id;
                    return (
                      <button
                        key={st.id}
                        type="button"
                        role="tab"
                        aria-selected={isActive}
                        className={`wizard-step-btn ${isActive ? "active" : ""} ${isDone ? "done" : ""}`.trim()}
                        onClick={() => goToWizardStep(st.id)}
                      >
                        <span className="mono" style={{ fontWeight: 700 }}>
                          {isDone ? "✓" : `${st.id}.`}
                        </span>
                        <span>{st.title}</span>
                      </button>
                    );
                  })}
                </div>

                {wizardStep === 1 && (
                  <div className="section-block" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                    <div className="section-title">1. البيانات الأساسية وبنية الإخراج</div>
                    <SessionBasicsFields
                      name={name}
                      onNameChange={setName}
                      schemaId={schemaId}
                      onSchemaChange={handleSchemaChange}
                      schemas={schemas}
                      description={description}
                      onDescriptionChange={setDescription}
                      outputFormats={outputFormats}
                      onToggleFormat={toggleFormat}
                    />
                    <div className="section-title" style={{ marginTop: 4 }}>أجهزة الاستقبال المشاركة</div>
                    <WizardReceiverSelector
                      devices={devices}
                      selectedReceivers={selectedReceivers}
                      networkSelections={networkSelections}
                      onToggleReceiver={toggleReceiver}
                    />
                  </div>
                )}

                {wizardStep === 2 && (
                  <div className="section-block" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
                      <div className="section-title" style={{ marginBottom: 0 }}>
                        2. الشبكات المستهدفة والمسح السريع
                      </div>
                      {selectedReceivers.length > 0 && (
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={handleScanAllSelected}
                          disabled={selectedReceivers.every((id) => scanningByDevice[id])}
                        >
                          <Radar size={14} /> مسح الشبكات المتصلة
                        </button>
                      )}
                    </div>
                    {scanNotice && (
                      <AlertBanner type={scanNotice.type} onClose={() => setScanNotice(null)}>
                        {scanNotice.text}
                      </AlertBanner>
                    )}
                    {selectedReceivers.length === 0 ? (
                      <div style={{ color: "var(--text-muted)", fontSize: 12.5 }}>
                        يرجى اختيار جهاز استقبال واحد على الأقل في الخطوة السابقة.
                      </div>
                    ) : (
                      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                        {devices
                          .filter((d) => selectedReceivers.includes(d.device_id))
                          .map((d) => (
                            <ReceiverNetworksCard
                              key={d.device_id}
                              device={d}
                              active
                              showReceiverCheckbox={false}
                              nets={deviceNetworks[d.device_id] || []}
                              chosen={networkSelections[d.device_id] || []}
                              isScanning={Boolean(scanningByDevice[d.device_id])}
                              onToggleReceiver={toggleReceiver}
                              onApplySaved={applySavedDeviceSelections}
                              onScanDevice={handleScanDeviceNetworks}
                              onToggleNetwork={toggleSessionNetwork}
                            />
                          ))}
                      </div>
                    )}
                  </div>
                )}

                {wizardStep === 3 && (
                  <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                    <div className="section-block">
                      <div className="section-title">3. توقيت القياس والمسح</div>
                      <SessionTimingFields
                        scanInterval={scanInterval}
                        onScanIntervalChange={setScanInterval}
                        scanWait={scanWait}
                        onScanWaitChange={setScanWait}
                        durationSeconds={durationSeconds}
                        onDurationSecondsChange={setDurationSeconds}
                        scheduledStart={scheduledStart}
                        onScheduledStartChange={setScheduledStart}
                        autoStop={autoStop}
                        onAutoStopChange={setAutoStop}
                        recordMissing={recordMissing}
                        onRecordMissingChange={setRecordMissing}
                      />
                    </div>
                    <div className="section-block">
                      <div className="section-title">4. تنظيم التخزين المركزي</div>
                      <SessionStorageFields
                        storageConfig={storageConfig}
                        destRoot={destRoot}
                        onDestRootChange={setDestRoot}
                        dirTemplate={dirTemplate}
                        onDirTemplateChange={setDirTemplate}
                        sessionFolder={sessionFolder}
                        onSessionFolderChange={setSessionFolder}
                        filenamePattern={filenamePattern}
                        onFilenamePatternChange={setFilenamePattern}
                        storagePathPreview={storagePathPreview}
                      />
                    </div>
                  </div>
                )}

                {wizardStep === 4 && (
                  <SessionReviewStep
                    name={name}
                    description={description}
                    schemaName={selectedSchemaObj ? `${selectedSchemaObj.name} (v${selectedSchemaObj.version})` : schemaId}
                    outputFormats={outputFormats}
                    selectedReceivers={selectedReceivers}
                    networkSelections={networkSelections}
                    scanInterval={scanInterval}
                    scanWait={scanWait}
                    durationSeconds={durationSeconds}
                    scheduledStart={scheduledStart}
                    autoStop={autoStop}
                    recordMissing={recordMissing}
                    destRoot={destRoot}
                    dirTemplate={dirTemplate}
                    storagePathPreview={storagePathPreview}
                    onJumpStep={(st) => {
                      setModalError("");
                      setWizardStep(st);
                    }}
                  />
                )}

                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <div style={{ display: "flex", gap: 8 }}>
                    <button type="button" className="btn" onClick={requestCloseEditor}>
                      إلغاء
                    </button>
                    {wizardStep > 1 && (
                      <button
                        type="button"
                        className="btn"
                        onClick={() => goToWizardStep(wizardStep - 1)}
                      >
                        <ChevronRight size={14} /> السابق
                      </button>
                    )}
                  </div>
                  <div style={{ display: "flex", gap: 8 }}>
                    {wizardStep < 4 ? (
                      <button
                        type="button"
                        className="btn btn-primary"
                        onClick={() => goToWizardStep(wizardStep + 1)}
                      >
                        التالي <ChevronLeft size={14} />
                      </button>
                    ) : (
                      <button
                        type="submit"
                        className="btn btn-primary"
                        disabled={selectedReceivers.length === 0 || savingSession}
                      >
                        {savingSession ? "جاري الإنشاء..." : "إنشاء الجلسة"}
                      </button>
                    )}
                  </div>
                </div>
              </>
            ) : (
              <>
                <div className="section-block">
                  <div className="section-title">1. البيانات الأساسية وبنية الإخراج</div>
                  <SessionBasicsFields
                    name={name}
                    onNameChange={setName}
                    schemaId={schemaId}
                    onSchemaChange={handleSchemaChange}
                    schemas={schemas}
                    description={description}
                    onDescriptionChange={setDescription}
                    outputFormats={outputFormats}
                    onToggleFormat={toggleFormat}
                  />
                </div>

                <div className="section-block">
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, marginBottom: 8, flexWrap: "wrap" }}>
                    <div className="section-title" style={{ marginBottom: 0 }}>2. أجهزة الاستقبال والشبكات المستهدفة</div>
                    {selectedReceivers.length > 0 && (
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={handleScanAllSelected}
                        disabled={selectedReceivers.every((id) => scanningByDevice[id])}
                      >
                        <Radar size={14} /> مسح الشبكات المتصلة
                      </button>
                    )}
                  </div>
                  {scanNotice && (
                    <AlertBanner type={scanNotice.type} onClose={() => setScanNotice(null)}>
                      {scanNotice.text}
                    </AlertBanner>
                  )}
                  {devices.length === 0 ? (
                    <div style={{ color: "var(--text-muted)", fontSize: 12.5 }}>
                      لا توجد أجهزة استقبال مهيأة. أضف جهازاً من صفحة إدارة الأجهزة أولاً.
                    </div>
                  ) : (
                    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                      {devices.map((d) => (
                        <ReceiverNetworksCard
                          key={d.device_id}
                          device={d}
                          active={selectedReceivers.includes(d.device_id)}
                          showReceiverCheckbox
                          nets={deviceNetworks[d.device_id] || []}
                          chosen={networkSelections[d.device_id] || []}
                          isScanning={Boolean(scanningByDevice[d.device_id])}
                          onToggleReceiver={toggleReceiver}
                          onApplySaved={applySavedDeviceSelections}
                          onScanDevice={handleScanDeviceNetworks}
                          onToggleNetwork={toggleSessionNetwork}
                        />
                      ))}
                    </div>
                  )}
                </div>

                <div className="section-block">
                  <div className="section-title">3. توقيت القياس والمسح</div>
                  <SessionTimingFields
                    scanInterval={scanInterval}
                    onScanIntervalChange={setScanInterval}
                    scanWait={scanWait}
                    onScanWaitChange={setScanWait}
                    durationSeconds={durationSeconds}
                    onDurationSecondsChange={setDurationSeconds}
                    scheduledStart={scheduledStart}
                    onScheduledStartChange={setScheduledStart}
                    autoStop={autoStop}
                    onAutoStopChange={setAutoStop}
                    recordMissing={recordMissing}
                    onRecordMissingChange={setRecordMissing}
                  />
                </div>

                <div className="section-block">
                  <div className="section-title">4. تنظيم التخزين المركزي</div>
                  <SessionStorageFields
                    storageConfig={storageConfig}
                    destRoot={destRoot}
                    onDestRootChange={setDestRoot}
                    dirTemplate={dirTemplate}
                    onDirTemplateChange={setDirTemplate}
                    sessionFolder={sessionFolder}
                    onSessionFolderChange={setSessionFolder}
                    filenamePattern={filenamePattern}
                    onFilenamePatternChange={setFilenamePattern}
                    storagePathPreview={storagePathPreview}
                  />
                </div>

                <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
                  <button type="button" className="btn" onClick={requestCloseEditor}>
                    إلغاء
                  </button>
                  <button type="submit" className="btn btn-primary" disabled={selectedReceivers.length === 0 || savingSession}>
                    {savingSession ? "جاري الحفظ..." : "حفظ الجلسة"}
                  </button>
                </div>
              </>
            )}
          </form>
        </Modal>
      )}

      <ConfirmModal
        open={confirmDiscardEditor}
        title="تجاهل التعديلات غير المحفوظة"
        message="لديك تعديلات غير محفوظة في نموذج الجلسة. هل تريد إغلاق النموذج وتجاهل التعديلات؟"
        confirmLabel="تجاهل التعديلات"
        variant="warning"
        onConfirm={() => {
          setConfirmDiscardEditor(false);
          closeEditorDirectly();
        }}
        onCancel={() => setConfirmDiscardEditor(false)}
      />
    </>
  );
}
