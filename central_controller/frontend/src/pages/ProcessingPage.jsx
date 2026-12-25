import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  Archive,
  CheckCircle2,
  Clock,
  Eye,
  FileCode2,
  FileSpreadsheet,
  FileText,
  FolderOpen,
  GitCompare,
  Play,
  Printer,
  RefreshCw,
  RotateCcw,
  Sliders,
  StopCircle,
  Trash2,
  Upload,
} from "lucide-react";
import { apiRequest, downloadAuthorizedFile } from "../api/client";
import { AlertBanner } from "../components/AlertBanner";
import { ConfirmModal } from "../components/ConfirmModal";
import { EmptyState } from "../components/EmptyState";
import { LoadingState } from "../components/LoadingState";
import { Modal } from "../components/Modal";
import { QualityReportPanel } from "../components/QualityReportPanel";
import { SelectableCard } from "../components/SelectableCard";
import { StatusBadge } from "../components/StatusBadge";
import { ConfigConfigurator } from "../components/processing/ConfigConfigurator";
import { DataTable } from "../components/processing/DataTable";
import { evaluateRunPreflight } from "../components/processing/preflight";
import { PipelineAResults } from "../components/processing/PipelineAResults";
import { PipelineBResults, PipelineBStageSelector } from "../components/processing/PipelineBResults";
import { ReportPrintView } from "../components/processing/ReportPrintView";
import { RunComparisonViewer } from "../components/processing/RunComparisonViewer";
import { useNotice } from "../hooks/useNotice";
import { translateBackendMessage, translatePipelineName, translateStageName } from "../utils/arTranslator";
import { formatBytes, formatDateTime } from "../utils/formatters";

function canonicalDeviceId(rawId) {
  const s = String(rawId || "").trim();
  if (!s) return "";
  const m = s.match(/^(rx|tx)[-_ ]?(\d+)$/i);
  if (m) return `${m[1].toUpperCase()}${m[2]}`;
  return s;
}

function sortDeviceIds(ids) {
  const rank = (id) => {
    const up = id.toUpperCase();
    if (up.startsWith("TX")) return 0;
    if (up.startsWith("RX")) return 1;
    return 2;
  };
  return Array.from(ids).sort((a, b) => {
    const ra = rank(a);
    const rb = rank(b);
    if (ra !== rb) return ra - rb;
    return a.localeCompare(b, undefined, { numeric: true, sensitivity: "base" });
  });
}

function extractExperimentDevices(experiment, selectedFiles) {
  if (!experiment) return { transmitters: [], receivers: [], all: [] };
  const files = experiment.files || [];
  const selectedSet = new Set(selectedFiles || []);
  const activeFiles = files.filter((f) => selectedSet.has(f.file_path));
  const bssidMap = experiment.bssid_tx_map || {};

  const txSet = new Set();
  const rxSet = new Set();

  for (const f of activeFiles) {
    const fRxs =
      Array.isArray(f.canonical_receivers) && f.canonical_receivers.length > 0
        ? f.canonical_receivers
        : f.receivers && f.receivers.length > 0
          ? f.receivers
          : f.uploading_device
            ? [f.uploading_device]
            : [];
    for (const r of fRxs) {
      const id = canonicalDeviceId(r);
      if (id) rxSet.add(id);
    }

    if (Array.isArray(f.canonical_transmitters)) {
      for (const t of f.canonical_transmitters) {
        const id = canonicalDeviceId(t);
        if (id) txSet.add(id);
      }
    } else {
      for (const t of f.transmitters || []) {
        const id = canonicalDeviceId(t);
        if (id) txSet.add(id);
      }
      for (const b of f.bssids || []) {
        const mapped = bssidMap[String(b).trim().toLowerCase()];
        if (mapped) txSet.add(canonicalDeviceId(mapped));
      }
    }
  }

  const transmitters = sortDeviceIds(txSet);
  const receivers = sortDeviceIds(rxSet);
  const all = sortDeviceIds(new Set([...transmitters, ...receivers]));
  return { transmitters, receivers, all };
}

function buildScopedDevices(deviceIds, currentDevices = {}, defaultDevices = {}) {
  const next = {};
  for (const id of deviceIds) {
    if (Array.isArray(currentDevices?.[id]) && currentDevices[id].length === 2) {
      next[id] = [...currentDevices[id]];
    } else if (Array.isArray(defaultDevices?.[id]) && defaultDevices[id].length === 2) {
      next[id] = [...defaultDevices[id]];
    } else {
      next[id] = [0, 0];
    }
  }
  return next;
}

export function ProcessingPage({
  lastProcessingEvent,
  liveUploadEvent,
  reconnectCount = 0,
  navigationIntent = null,
  onProcessingSnapshotChange = null,
  onWorkflowDataChanged = null,
}) {
  const [subTab, setSubTab] = useState(() => navigationIntent?.subTab || "setup"); // "setup" | "results"
  const [requestedConfigSection, setRequestedConfigSection] = useState(() =>
    navigationIntent?.section
      ? { section: navigationIntent.section, ts: navigationIntent.ts || Date.now() }
      : null
  );
  const lastNavIntentTsRef = useRef(navigationIntent?.ts || 0);
  const [experiments, setExperiments] = useState([]);
  const [pipelines, setPipelines] = useState([]);
  const [configs, setConfigs] = useState([]);
  const [runs, setRuns] = useState([]);

  const [selectedExpId, setSelectedExpId] = useState("");
  const [selectedFiles, setSelectedFiles] = useState([]);
  const [dataSourceMode, setDataSourceMode] = useState("stored"); // "stored" | "upload"
  const [datasetUploadName, setDatasetUploadName] = useState("");
  const [uploadingDataset, setUploadingDataset] = useState(false);
  const [dragOverUpload, setDragOverUpload] = useState(false);
  const [selectedPipelineId, setSelectedPipelineId] = useState("pipeline_a_v5");
  const [configDrafts, setConfigDrafts] = useState({});
  const [selectedConfigId, setSelectedConfigId] = useState("");
  const [roomProfiles, setRoomProfiles] = useState([]);
  const roomProfilesRef = useRef(roomProfiles);
  roomProfilesRef.current = roomProfiles;
  const [selectedRoomProfileId, setSelectedRoomProfileId] = useState("");
  const [validationResult, setValidationResult] = useState(null);
  const [groundTruthInfo, setGroundTruthInfo] = useState(null);
  const [savedGroundTruthFiles, setSavedGroundTruthFiles] = useState([]);
  const [expQualityReport, setExpQualityReport] = useState(null);
  const [expQualityLoading, setExpQualityLoading] = useState(false);
  const [expQualityError, setExpQualityError] = useState("");
  const [expQualityTarget, setExpQualityTarget] = useState("");

  const [previewModal, setPreviewModal] = useState(null);
  const [snapshotModalRun, setSnapshotModalRun] = useState(null);
  const [printReportRun, setPrintReportRun] = useState(null);
  const [compareInitialRunId, setCompareInitialRunId] = useState("");

  const [selectedRunId, setSelectedRunId] = useState("");
  const [runDetail, setRunDetail] = useState(null);
  const [activeStageId, setActiveStageId] = useState("");
  const [stageResult, setStageResult] = useState(null);
  const [loadingStage, setLoadingStage] = useState(false);
  const [stageRefreshTick, setStageRefreshTick] = useState(0);
  const [launching, setLaunching] = useState(false);
  const [preflightConfirmOpen, setPreflightConfirmOpen] = useState(false);
  const [loadingAll, setLoadingAll] = useState(true);

  const { notice, clearNotice, showError, showSuccess } = useNotice();

  const loadBootstrap = useCallback(async () => {
    setLoadingAll(true);
    try {
      const [exps, cats, cfgs, runList, profiles] = await Promise.all([
        apiRequest("/api/processing/experiments"),
        apiRequest("/api/processing/pipelines"),
        apiRequest("/api/processing/configs"),
        apiRequest("/api/processing/runs"),
        apiRequest("/api/room-profiles").catch(() => []),
      ]);
      setExperiments(exps);
      setPipelines(cats);
      setConfigs(cfgs);
      setRuns(runList);
      setRoomProfiles(Array.isArray(profiles) ? profiles : []);

      let initialExp = null;
      let initialFiles = [];
      if (!selectedExpId && exps.length > 0) {
        const storedList = exps.filter((e) => e.source_type !== "uploaded");
        const uploadedList = exps.filter((e) => e.source_type === "uploaded");
        const pool = storedList.length > 0 ? storedList : uploadedList;
        if (storedList.length === 0 && uploadedList.length > 0) {
          setDataSourceMode("upload");
        }
        const firstNonEmpty = pool.find((e) => e.total_rows > 0) || pool[0];
        if (firstNonEmpty) {
          initialExp = firstNonEmpty;
          initialFiles = firstNonEmpty.files.filter((f) => f.row_count > 0).map((f) => f.file_path);
          setSelectedExpId(firstNonEmpty.experiment_id);
          setSelectedFiles(initialFiles);
        }
      }

      const initialDevInfo = extractExperimentDevices(initialExp, initialFiles);
      setConfigDrafts((prev) => {
        const next = { ...prev };
        for (const p of cats) {
          if (!next[p.pipeline_id]) {
            const draft = structuredClone(p.defaults);
            draft.devices = buildScopedDevices(initialDevInfo.all, {}, p.defaults?.devices);
            next[p.pipeline_id] = draft;
          }
        }
        return next;
      });
      if (!selectedRunId && runList.length > 0) {
        setSelectedRunId(runList[0].run_id);
      }
      onWorkflowDataChanged?.({
        experiments: exps,
        configs: cfgs,
        runs: runList,
        roomProfiles: Array.isArray(profiles) ? profiles : [],
      });
    } catch (err) {
      showError(err.message);
    } finally {
      setLoadingAll(false);
    }
  }, [selectedExpId, selectedRunId, showError, onWorkflowDataChanged]);

  useEffect(() => {
    if (!navigationIntent) return;
    const ts = navigationIntent.ts || 0;
    if (ts && ts === lastNavIntentTsRef.current) return;
    lastNavIntentTsRef.current = ts;
    if (navigationIntent.subTab === "results" || navigationIntent.subTab === "setup") {
      setSubTab(navigationIntent.subTab);
    }
    if (navigationIntent.section) {
      setRequestedConfigSection({ section: navigationIntent.section, ts: ts || Date.now() });
    }
  }, [navigationIntent]);

  useEffect(() => {
    loadBootstrap();
  }, []);

  useEffect(() => {
    if (liveUploadEvent?.status === "Completed") {
      loadBootstrap();
    }
  }, [liveUploadEvent]);

  const storedExperiments = useMemo(
    () => experiments.filter((e) => e.source_type !== "uploaded"),
    [experiments]
  );

  const uploadedExperiments = useMemo(
    () => experiments.filter((e) => e.source_type === "uploaded"),
    [experiments]
  );

  const displayedExperiments = dataSourceMode === "upload" ? uploadedExperiments : storedExperiments;

  const selectedExperiment = useMemo(
    () => displayedExperiments.find((e) => e.experiment_id === selectedExpId) || null,
    [displayedExperiments, selectedExpId]
  );

  useEffect(() => {
    if (!selectedExpId) {
      setSavedGroundTruthFiles([]);
      return undefined;
    }
    let active = true;
    apiRequest(`/api/processing/truth-files?experiment_id=${encodeURIComponent(selectedExpId)}`)
      .then((list) => {
        if (active) setSavedGroundTruthFiles(Array.isArray(list) ? list : []);
      })
      .catch(() => {
        if (active) setSavedGroundTruthFiles([]);
      });
    return () => {
      active = false;
    };
  }, [selectedExpId]);

  const detectedDeviceInfo = useMemo(
    () => extractExperimentDevices(selectedExperiment, selectedFiles),
    [selectedExperiment, selectedFiles]
  );

  const lastDevicesScopeKeyRef = useRef("");
  const devicesScopeKey = `${selectedExpId || ""}::${detectedDeviceInfo.all.join(",")}`;

  useEffect(() => {
    if (loadingAll || pipelines.length === 0) return;
    if (lastDevicesScopeKeyRef.current === devicesScopeKey) return;
    lastDevicesScopeKeyRef.current = devicesScopeKey;

    setConfigDrafts((prev) => {
      const next = { ...prev };
      let changed = false;
      for (const p of pipelines) {
        const baseCfg = prev[p.pipeline_id] || structuredClone(p.defaults);
        const scopedDevices = buildScopedDevices(
          detectedDeviceInfo.all,
          baseCfg.devices,
          p.defaults?.devices
        );
        if (JSON.stringify(baseCfg.devices || {}) !== JSON.stringify(scopedDevices)) {
          next[p.pipeline_id] = { ...baseCfg, devices: scopedDevices };
          changed = true;
        } else if (!prev[p.pipeline_id]) {
          next[p.pipeline_id] = baseCfg;
          changed = true;
        }
      }
      return changed ? next : prev;
    });
  }, [loadingAll, pipelines, devicesScopeKey, detectedDeviceInfo]);

  const selectedPipeline = useMemo(
    () => pipelines.find((p) => p.pipeline_id === selectedPipelineId) || null,
    [pipelines, selectedPipelineId]
  );

  const handleSyncDevicesFromData = useCallback(() => {
    if (!selectedPipeline) return;
    setConfigDrafts((prev) => {
      const baseCfg = prev[selectedPipelineId] || structuredClone(selectedPipeline.defaults);
      const scopedDevices = buildScopedDevices(
        detectedDeviceInfo.all,
        baseCfg.devices,
        selectedPipeline.defaults?.devices
      );
      return {
        ...prev,
        [selectedPipelineId]: { ...baseCfg, devices: scopedDevices },
      };
    });
    setValidationResult(null);
  }, [selectedPipeline, selectedPipelineId, detectedDeviceInfo]);

  const pipelineConfigs = useMemo(
    () => configs.filter((c) => c.pipeline_id === selectedPipelineId),
    [configs, selectedPipelineId]
  );

  const currentConfig = configDrafts[selectedPipelineId] || selectedPipeline?.defaults || {};

  const preflight = useMemo(
    () =>
      evaluateRunPreflight({
        experiment: selectedExperiment,
        selectedFiles,
        config: currentConfig,
        pipeline: selectedPipeline,
        detectedDeviceInfo,
      }),
    [selectedExperiment, selectedFiles, currentConfig, selectedPipeline, detectedDeviceInfo]
  );

  useEffect(() => {
    if (!onProcessingSnapshotChange || loadingAll) return;
    const posItem = preflight.items.find((i) => i.id === "devices_positions");
    const roomDimsValid =
      selectedPipeline?.defaults?.room_length === undefined
        ? Number(currentConfig?.room_length ?? 1) > 0 && Number(currentConfig?.room_width ?? 1) > 0
        : Number(currentConfig?.room_length) > 0 && Number(currentConfig?.room_width) > 0;
    const hasConfiguredDevices =
      Object.keys(currentConfig?.devices || {}).length >= 2 ||
      (Array.isArray(currentConfig?.tx) && Array.isArray(currentConfig?.rx));
    const defaultsModified =
      JSON.stringify(currentConfig?.devices || {}) !== JSON.stringify(selectedPipeline?.defaults?.devices || {}) ||
      Number(currentConfig?.room_length) !== Number(selectedPipeline?.defaults?.room_length) ||
      Number(currentConfig?.room_width) !== Number(selectedPipeline?.defaults?.room_width);
    const hasBackingGeometry =
      detectedDeviceInfo.all.length > 0 ||
      Boolean(selectedRoomProfileId) ||
      Boolean(selectedConfigId) ||
      roomProfiles.length > 0 ||
      runs.some((r) => r.status === "Completed") ||
      defaultsModified;

    const geometryValid = Boolean(
      roomDimsValid && hasConfiguredDevices && hasBackingGeometry && posItem?.status === "ok"
    );

    onProcessingSnapshotChange({
      subTab,
      activeSection: requestedConfigSection?.section || null,
      hasExperiment: Boolean(selectedExperiment),
      roomDimsValid,
      geometryValid,
      geometryDetail:
        detectedDeviceInfo.all.length > 0
          ? `${detectedDeviceInfo.all.length} جهاز مهيأ`
          : selectedRoomProfileId
          ? "ملف غرفة مطبق"
          : "إحداثيات الغرفة مكتملة",
      geometryMissingDetail:
        posItem?.status === "warning"
          ? "أكمل إحداثيات TX/RX"
          : "حدد أبعاد الغرفة والمواقع",
    });
  }, [
    onProcessingSnapshotChange,
    loadingAll,
    preflight,
    currentConfig,
    selectedPipeline,
    detectedDeviceInfo,
    selectedRoomProfileId,
    selectedConfigId,
    roomProfiles.length,
    runs,
    selectedExperiment,
    subTab,
    requestedConfigSection,
  ]);

  // Sync runDetail when selectedRunId changes
  const fetchRunDetail = useCallback(async (runId) => {
    if (!runId) {
      setRunDetail(null);
      return;
    }
    try {
      const detail = await apiRequest(`/api/processing/runs/${encodeURIComponent(runId)}`);
      setRunDetail(detail);
      setActiveStageId((cur) => {
        if (cur && detail.stages?.some((s) => s.stage_id === cur)) return cur;
        const completed = detail.stages?.filter((s) => s.status === "Completed") || [];
        return (completed[completed.length - 1] || detail.stages?.[0])?.stage_id || "";
      });
    } catch (err) {
      showError(err.message);
    }
  }, [showError]);

  useEffect(() => {
    if (selectedRunId) fetchRunDetail(selectedRunId);
  }, [selectedRunId, fetchRunDetail]);

  // Fetch active stage JSON when activeStageId or stage status changes
  const activeStageMeta = useMemo(
    () => runDetail?.stages?.find((s) => s.stage_id === activeStageId) || null,
    [runDetail, activeStageId]
  );

  useEffect(() => {
    if (!selectedRunId || !activeStageId) {
      setStageResult(null);
      return;
    }
    if (activeStageMeta && activeStageMeta.status === "Pending") {
      setStageResult(null);
      return;
    }
    let cancelled = false;
    setLoadingStage(true);
    apiRequest(`/api/processing/runs/${encodeURIComponent(selectedRunId)}/stages/${encodeURIComponent(activeStageId)}`)
      .then((res) => {
        if (!cancelled) setStageResult(res);
      })
      .catch(() => {
        if (!cancelled) setStageResult(null);
      })
      .finally(() => {
        if (!cancelled) setLoadingStage(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedRunId, activeStageId, activeStageMeta?.status, stageRefreshTick]);

  const lastReconnectRef = useRef(reconnectCount);
  useEffect(() => {
    if (reconnectCount > 0 && reconnectCount !== lastReconnectRef.current) {
      lastReconnectRef.current = reconnectCount;
      loadBootstrap();
      if (selectedRunId) {
        fetchRunDetail(selectedRunId);
        setStageRefreshTick((t) => t + 1);
      }
    }
  }, [reconnectCount, loadBootstrap, selectedRunId, fetchRunDetail]);

  // Real-time WebSocket updates
  useEffect(() => {
    if (!lastProcessingEvent) return;
    const { _event, ...data } = lastProcessingEvent;
    if (_event === "processing_run_updated") {
      setRuns((prev) => {
        const exists = prev.some((r) => r.run_id === data.run_id);
        return exists ? prev.map((r) => (r.run_id === data.run_id ? { ...r, ...data } : r)) : [data, ...prev];
      });
      if (data.run_id === selectedRunId) {
        if (data.stages) setRunDetail(data);
        else fetchRunDetail(data.run_id);
      }
    } else if (_event === "processing_stage_updated" && data.run_id === selectedRunId) {
      setRunDetail((prev) => {
        if (!prev) return prev;
        const stages = (prev.stages || []).map((s) =>
          s.stage_id === data.stage_id ? { ...s, ...data } : s
        );
        return { ...prev, current_stage: data.stage_id, stages };
      });
    }
  }, [lastProcessingEvent, selectedRunId, fetchRunDetail]);

  const handleSelectExperiment = (expId) => {
    setSelectedExpId(expId);
    setValidationResult(null);
    setGroundTruthInfo(null);
    setExpQualityReport(null);
    setExpQualityError("");
    const exp = experiments.find((e) => e.experiment_id === expId);
    if (exp) {
      setSelectedFiles(exp.files.filter((f) => f.row_count > 0).map((f) => f.file_path));
    }
  };

  const handleSwitchSourceMode = (mode) => {
    setDataSourceMode(mode);
    setValidationResult(null);
    setGroundTruthInfo(null);
    setExpQualityReport(null);
    setExpQualityError("");
    const pool = mode === "upload" ? uploadedExperiments : storedExperiments;
    const currentInPool = pool.find((e) => e.experiment_id === selectedExpId);
    if (!currentInPool) {
      const next = pool.find((e) => e.total_rows > 0) || pool[0] || null;
      setSelectedExpId(next ? next.experiment_id : "");
      setSelectedFiles(next ? next.files.filter((f) => f.row_count > 0).map((f) => f.file_path) : []);
    }
  };

  const handleUploadDataset = async (fileList) => {
    const filesArr = Array.from(fileList || []).filter(Boolean);
    if (filesArr.length === 0) return;
    clearNotice();
    setUploadingDataset(true);
    try {
      const fd = new FormData();
      for (const f of filesArr) {
        fd.append("files", f);
      }
      if (datasetUploadName.trim()) {
        fd.append("name", datasetUploadName.trim());
      }
      const tz = encodeURIComponent(currentConfig?.tz || "Etc/GMT-3");
      const createdExp = await apiRequest(`/api/processing/datasets-upload?tz=${tz}`, {
        method: "POST",
        body: fd,
      });
      setExperiments((prev) => [createdExp, ...prev.filter((e) => e.experiment_id !== createdExp.experiment_id)]);
      setDataSourceMode("upload");
      setSelectedExpId(createdExp.experiment_id);
      setSelectedFiles(createdExp.files.filter((f) => f.row_count > 0).map((f) => f.file_path));
      setDatasetUploadName("");
      setValidationResult(null);
      setGroundTruthInfo(null);
      showSuccess(`تم رفع ملفات البيانات '${createdExp.name}' (${createdExp.total_rows} صفاً).`);
    } catch (err) {
      showError(err.message);
    } finally {
      setUploadingDataset(false);
    }
  };

  const handleDeleteUploadedDataset = async (expId, expName) => {
    clearNotice();
    try {
      await apiRequest(`/api/processing/datasets/${encodeURIComponent(expId)}`, { method: "DELETE" });
      const remaining = uploadedExperiments.filter((e) => e.experiment_id !== expId);
      setExperiments((prev) => prev.filter((e) => e.experiment_id !== expId));
      if (selectedExpId === expId) {
        const next = remaining[0] || null;
        setSelectedExpId(next ? next.experiment_id : "");
        setSelectedFiles(next ? next.files.filter((f) => f.row_count > 0).map((f) => f.file_path) : []);
        setValidationResult(null);
        setGroundTruthInfo(null);
      }
      showSuccess(`تم حذف البيانات المرفوعة '${expName}'.`);
    } catch (err) {
      showError(err.message);
    }
  };

  const handlePreviewExperiment = async () => {
    if (!selectedExpId) return;
    clearNotice();
    try {
      const res = await apiRequest(`/api/processing/experiments/${encodeURIComponent(selectedExpId)}/preview`);
      setPreviewModal(res);
    } catch (err) {
      showError(err.message);
    }
  };

  const handleCheckExperimentQuality = async (pipelineOverride = expQualityTarget) => {
    if (!selectedExpId) return;
    if ((selectedExperiment?.files || []).some((f) => f.row_count > 0) && (selectedFiles || []).length === 0) {
      setExpQualityError("يرجى تضمين ملف قياس واحد على الأقل لفحص الجودة.");
      return;
    }
    setExpQualityLoading(true);
    setExpQualityError("");
    try {
      const params = new URLSearchParams();
      if (pipelineOverride) params.set("target_pipeline", pipelineOverride);
      if (currentConfig?.tz) params.set("tz", currentConfig.tz);
      for (const fp of selectedFiles || []) {
        params.append("file_path", fp);
      }
      const qs = params.toString();
      const res = await apiRequest(
        `/api/processing/experiments/${encodeURIComponent(selectedExpId)}/quality-check${qs ? `?${qs}` : ""}`
      );
      setExpQualityReport(res);
    } catch (err) {
      setExpQualityError(err.message);
    } finally {
      setExpQualityLoading(false);
    }
  };

  const handleValidate = async () => {
    clearNotice();
    try {
      const res = await apiRequest("/api/processing/configs/validate", {
        method: "POST",
        body: JSON.stringify({
          pipeline_id: selectedPipelineId,
          experiment_id: selectedExpId || null,
          config: currentConfig,
        }),
      });
      setValidationResult(res);
      return res;
    } catch (err) {
      showError(err.message);
      return null;
    }
  };

  const handleSaveConfig = async ({ name, description, experiment_id }) => {
    clearNotice();
    try {
      const saved = await apiRequest("/api/processing/configs", {
        method: "POST",
        body: JSON.stringify({
          name,
          description,
          experiment_id,
          pipeline_id: selectedPipelineId,
          config: currentConfig,
        }),
      });
      setConfigs((prev) => [saved, ...prev]);
      setSelectedConfigId(saved.config_id);
      showSuccess(`تم حفظ الإعداد '${saved.name}'.`);
    } catch (err) {
      showError(err.message);
    }
  };

  const extractRoomPresetsFromConfig = (cfg, includePresets) => {
    if (!includePresets || !cfg) return {};
    const out = {};
    if (cfg.pixel !== undefined && cfg.pixel !== null) out.pixel = Number(cfg.pixel);
    if (cfg.spatial_sigma !== undefined && cfg.spatial_sigma !== null) out.spatial_sigma = Number(cfg.spatial_sigma);
    if (cfg.min_valid_links !== undefined && cfg.min_valid_links !== null) out.min_valid_links = Number(cfg.min_valid_links);
    if (Array.isArray(cfg.sonar_origin) && cfg.sonar_origin.length === 2) {
      out.sonar_origin = [Number(cfg.sonar_origin[0]), Number(cfg.sonar_origin[1])];
    }
    if (cfg.improved?.frequency_ghz !== undefined && cfg.improved?.frequency_ghz !== null) {
      out.frequency_ghz = Number(cfg.improved.frequency_ghz);
    }
    return out;
  };

  const handleLoadRoomProfile = (profileId, applyPresets = true) => {
    const prof = roomProfiles.find((r) => r.profile_id === profileId);
    if (!prof || !selectedPipeline) return;
    clearNotice();
    setSelectedRoomProfileId(profileId);
    setConfigDrafts((prev) => {
      const base = structuredClone(prev[selectedPipelineId] || selectedPipeline.defaults || {});
      base.room_length = prof.room_length;
      base.room_width = prof.room_width;
      base.cell_size = prof.cell_size;
      const mergedDevices = structuredClone(prof.devices || {});
      for (const devId of detectedDeviceInfo.all || []) {
        if (!mergedDevices[devId]) {
          mergedDevices[devId] = Array.isArray(base.devices?.[devId]) ? [...base.devices[devId]] : [0, 0];
        }
      }
      base.devices = mergedDevices;
      if (applyPresets && prof.presets) {
        const p = prof.presets;
        if (selectedPipelineId === "pipeline_b_comprehensive") {
          if (p.pixel !== undefined) base.pixel = p.pixel;
          if (p.spatial_sigma !== undefined) base.spatial_sigma = p.spatial_sigma;
          if (p.min_valid_links !== undefined) base.min_valid_links = p.min_valid_links;
          if (Array.isArray(p.sonar_origin) && p.sonar_origin.length === 2) {
            base.sonar_origin = [...p.sonar_origin];
          }
          if (p.frequency_ghz !== undefined && base.improved) {
            base.improved = { ...base.improved, frequency_ghz: p.frequency_ghz };
          }
        }
      }
      return { ...prev, [selectedPipelineId]: base };
    });
    setValidationResult(null);
    showSuccess(`تم تطبيق ملف الغرفة «${prof.name}» (${prof.room_length}×${prof.room_width} م).`);
  };

  const handleSaveRoomProfile = async ({ name, description, includePresets }) => {
    clearNotice();
    try {
      const saved = await apiRequest("/api/room-profiles", {
        method: "POST",
        body: JSON.stringify({
          name,
          description: description || "",
          room_length: Number(currentConfig?.room_length),
          room_width: Number(currentConfig?.room_width),
          cell_size: Number(currentConfig?.cell_size ?? 1.0),
          devices: currentConfig?.devices || {},
          presets: extractRoomPresetsFromConfig(currentConfig, includePresets),
        }),
      });
      const nextProfiles = [saved, ...roomProfilesRef.current.filter((r) => r.profile_id !== saved.profile_id)];
      roomProfilesRef.current = nextProfiles;
      setRoomProfiles(nextProfiles);
      onWorkflowDataChanged?.({ roomProfiles: nextProfiles });
      setSelectedRoomProfileId(saved.profile_id);
      showSuccess(`تم حفظ ملف الغرفة «${saved.name}».`);
      return true;
    } catch (err) {
      showError(err.message);
      return false;
    }
  };

  const handleUpdateRoomProfile = async (profileId, includePresets = true) => {
    clearNotice();
    try {
      const updated = await apiRequest(`/api/room-profiles/${encodeURIComponent(profileId)}`, {
        method: "PUT",
        body: JSON.stringify({
          room_length: Number(currentConfig?.room_length),
          room_width: Number(currentConfig?.room_width),
          cell_size: Number(currentConfig?.cell_size ?? 1.0),
          devices: currentConfig?.devices || {},
          presets: extractRoomPresetsFromConfig(currentConfig, includePresets),
        }),
      });
      const nextProfiles = roomProfilesRef.current.map((r) => (r.profile_id === profileId ? updated : r));
      roomProfilesRef.current = nextProfiles;
      setRoomProfiles(nextProfiles);
      onWorkflowDataChanged?.({ roomProfiles: nextProfiles });
      showSuccess(`تم تحديث ملف الغرفة «${updated.name}».`);
    } catch (err) {
      showError(err.message);
    }
  };

  const handleDuplicateRoomProfile = async (profileId) => {
    clearNotice();
    try {
      const dup = await apiRequest(`/api/room-profiles/${encodeURIComponent(profileId)}/duplicate`, {
        method: "POST",
        body: JSON.stringify({}),
      });
      const nextProfiles = [dup, ...roomProfilesRef.current.filter((r) => r.profile_id !== dup.profile_id)];
      roomProfilesRef.current = nextProfiles;
      setRoomProfiles(nextProfiles);
      onWorkflowDataChanged?.({ roomProfiles: nextProfiles });
      setSelectedRoomProfileId(dup.profile_id);
      showSuccess(`تم نسخ ملف الغرفة إلى «${dup.name}».`);
    } catch (err) {
      showError(err.message);
    }
  };

  const handleDeleteRoomProfile = async (profileId) => {
    clearNotice();
    try {
      await apiRequest(`/api/room-profiles/${encodeURIComponent(profileId)}`, { method: "DELETE" });
      const nextProfiles = roomProfilesRef.current.filter((r) => r.profile_id !== profileId);
      roomProfilesRef.current = nextProfiles;
      setRoomProfiles(nextProfiles);
      onWorkflowDataChanged?.({ roomProfiles: nextProfiles });
      setSelectedRoomProfileId((cur) => (cur === profileId ? "" : cur));
      showSuccess("تم حذف ملف تعريف الغرفة.");
    } catch (err) {
      showError(err.message);
    }
  };

  const handleUploadGroundTruth = async (file) => {
    if (!selectedExpId) {
      showError("اختر تجربة أولاً قبل رفع ملف Ground Truth.");
      return;
    }
    clearNotice();
    try {
      const fd = new FormData();
      fd.append("file", file);
      const res = await apiRequest(`/api/processing/truth-upload?experiment_id=${encodeURIComponent(selectedExpId)}`, {
        method: "POST",
        body: fd,
      });
      setGroundTruthInfo(res);
      setSavedGroundTruthFiles((prev) => [res, ...prev.filter((x) => x.ground_truth_path !== res.ground_truth_path)]);
      showSuccess(`تم تحميل ملف المرجع '${res.filename}' (${res.rows} صفاً).`);
    } catch (err) {
      showError(err.message);
    }
  };

  const executeStartRun = async () => {
    if (!selectedExpId) {
      showError("يرجى اختيار تجربة أولاً.");
      return;
    }
    clearNotice();
    setLaunching(true);
    try {
      const created = await apiRequest("/api/processing/runs", {
        method: "POST",
        body: JSON.stringify({
          experiment_id: selectedExpId,
          pipeline_id: selectedPipelineId,
          config: currentConfig,
          config_id: selectedConfigId || null,
          selected_files: selectedFiles,
          ground_truth_path: groundTruthInfo?.ground_truth_path || null,
        }),
      });
      setRuns((prev) => [created, ...prev]);
      setSelectedRunId(created.run_id);
      setRunDetail(created);
      setActiveStageId(created.stages?.[0]?.stage_id || "");
      setSubTab("results");
      showSuccess(`بدأ تنفيذ المعالجة (${created.run_id}).`);
    } catch (err) {
      showError(err.message);
    } finally {
      setLaunching(false);
    }
  };

  const handleStartRun = async () => {
    if (!selectedExpId) {
      showError("يرجى اختيار تجربة أولاً.");
      return;
    }
    if (preflight.hasErrors) {
      showError(preflight.errors.map((e) => e.detail).join("؛ "));
      return;
    }
    if (preflight.hasWarnings) {
      setPreflightConfirmOpen(true);
      return;
    }
    await executeStartRun();
  };

  const handleCancelRun = async () => {
    if (!selectedRunId) return;
    try {
      await apiRequest(`/api/processing/runs/${encodeURIComponent(selectedRunId)}/cancel`, { method: "POST" });
      showSuccess("تم إرسال طلب الإلغاء.");
    } catch (err) {
      showError(err.message);
    }
  };

  const handleRetryRun = async () => {
    if (!selectedRunId) return;
    try {
      const updated = await apiRequest(`/api/processing/runs/${encodeURIComponent(selectedRunId)}/retry`, { method: "POST" });
      setRunDetail(updated);
      showSuccess("أُعيد تشغيل التنفيذ بنجاح.");
    } catch (err) {
      showError(err.message);
    }
  };

  const handleExportDownload = async (url, filename) => {
    clearNotice();
    try {
      await downloadAuthorizedFile(url, filename);
    } catch (err) {
      showError(err?.message || "فشل تنزيل الملف.");
    }
  };

  const completedRunsCount = useMemo(
    () => runs.filter((r) => r.status === "Completed").length,
    [runs]
  );

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <AlertBanner notice={notice} onClose={clearNotice} />

      {/* Top Navigation & Launch Bar */}
      <div className="card action-bar-sticky">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
          <div className="row-actions">
            <button type="button" className={`btn ${subTab === "setup" ? "btn-primary" : ""}`} onClick={() => setSubTab("setup")}>
              <Sliders size={14} /> 1. اختيار التجربة والإعدادات
            </button>
            <button type="button" className={`btn ${subTab === "results" ? "btn-primary" : ""}`} onClick={() => setSubTab("results")}>
              <Activity size={14} /> 2. التنفيذ واستكشاف النتائج ({runs.length})
            </button>
            <button type="button" className={`btn ${subTab === "compare" ? "btn-primary" : ""}`} onClick={() => setSubTab("compare")}>
              <GitCompare size={14} /> 3. مقارنة تشغيلين ({completedRunsCount})
            </button>
          </div>
          <div className="row-actions">
            <button type="button" className="btn btn-sm" onClick={loadBootstrap} disabled={loadingAll}>
              <RefreshCw size={13} className={loadingAll ? "spin" : ""} /> تحديث الملفات والتشغيلات
            </button>
            {subTab === "setup" && (
              <button type="button" className="btn btn-success" disabled={launching || !selectedExpId} onClick={handleStartRun}>
                <Play size={14} /> {launching ? "جاري البدء..." : "تشغيل المعالجة العلمية"}
              </button>
            )}
          </div>
        </div>
      </div>

      {subTab === "setup" && (
        <>
          {/* Step 1: Experiment & File Discovery or Direct Dataset Upload */}
          <div className="card" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
            <div className="card-header" style={{ marginBottom: 0, flexWrap: "wrap", gap: 10 }}>
              <div>
                <h3 className="card-title"><FolderOpen size={16} /> مصدر بيانات القياس</h3>
                <div className="card-subtitle">
                  {dataSourceMode === "upload"
                    ? "رفع ملف أو عدة ملفات CSV من جهازك مباشرة للمعالجة العلمية بدلاً من الملفات المخزنة"
                    : "قراءة مباشرة من مسارات التخزين الفعلية لوكلاء الاستقبال وتجميعها حسب الجلسة والفترة الزمنية"}
                </div>
              </div>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                <button
                  type="button"
                  className={`btn btn-sm ${dataSourceMode === "stored" ? "btn-primary" : ""}`}
                  onClick={() => handleSwitchSourceMode("stored")}
                >
                  <FolderOpen size={13} /> الملفات المخزنة ({storedExperiments.length})
                </button>
                <button
                  type="button"
                  className={`btn btn-sm ${dataSourceMode === "upload" ? "btn-primary" : ""}`}
                  onClick={() => handleSwitchSourceMode("upload")}
                >
                  <Upload size={13} /> رفع ملف بيانات ({uploadedExperiments.length})
                </button>
                {selectedExperiment && (
                  <>
                    <button type="button" className="btn btn-sm" onClick={handlePreviewExperiment}>
                      <Eye size={13} /> معاينة عينة البيانات والجدول الزمني
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={expQualityLoading}
                      onClick={() => handleCheckExperimentQuality(expQualityTarget)}
                    >
                      <Activity size={13} /> {expQualityLoading ? "جاري فحص الجودة..." : "فحص جودة البيانات"}
                    </button>
                  </>
                )}
              </div>
            </div>

            {dataSourceMode === "upload" && (
              <div
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragOverUpload(true);
                }}
                onDragLeave={() => setDragOverUpload(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  setDragOverUpload(false);
                  if (e.dataTransfer?.files?.length) {
                    handleUploadDataset(e.dataTransfer.files);
                  }
                }}
                style={{
                  padding: 16,
                  borderRadius: 10,
                  border: `1.5px dashed ${dragOverUpload ? "var(--accent)" : "var(--border-color)"}`,
                  background: dragOverUpload ? "var(--accent-soft)" : "var(--bg-surface-2)",
                  display: "flex",
                  flexWrap: "wrap",
                  gap: 12,
                  alignItems: "center",
                  justifyContent: "space-between",
                }}
              >
                <div style={{ display: "flex", flexDirection: "column", gap: 4, flex: "1 1 260px" }}>
                  <strong style={{ fontSize: 13.5 }}>اسحب وأفلت ملف(ات) CSV هنا أو اخترها من جهازك</strong>
                  <span className="field-hint">
                    يدعم ملفاً واحداً أو عدة ملفات CSV (مثل ملفات متعددة لمستقبلات مختلفة في نفس التجربة).
                  </span>
                </div>
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                  <input
                    type="text"
                    className="input"
                    style={{ width: 210 }}
                    placeholder="اسم التجربة (اختياري)"
                    value={datasetUploadName}
                    onChange={(e) => setDatasetUploadName(e.target.value)}
                    disabled={uploadingDataset}
                  />
                  <label className={`btn btn-primary ${uploadingDataset ? "disabled" : ""}`} style={{ cursor: uploadingDataset ? "not-allowed" : "pointer" }}>
                    <Upload size={14} /> {uploadingDataset ? "جاري الرفع..." : "اختيار ورفع ملف CSV"}
                    <input
                      type="file"
                      accept=".csv,text/csv"
                      multiple
                      disabled={uploadingDataset}
                      style={{ display: "none" }}
                      onChange={(e) => {
                        if (e.target.files?.length) handleUploadDataset(e.target.files);
                        e.target.value = "";
                      }}
                    />
                  </label>
                </div>
              </div>
            )}

            {loadingAll ? (
              <LoadingState label="جاري مسح مجلد التخزين واكتشاف ملفات التجارب..." />
            ) : displayedExperiments.length === 0 ? (
              <EmptyState
                icon={dataSourceMode === "upload" ? Upload : FolderOpen}
                title={dataSourceMode === "upload" ? "لم يتم رفع ملفات بيانات بعد" : "لا توجد ملفات قياس مخزنة"}
                description={
                  dataSourceMode === "upload"
                    ? "اختر ملف CSV أو أكثر من جهازك أعلاه لتحليله وتشغيل المعالجة العلمية عليه مباشرة."
                    : "تأكد من وجود ملفات CSV مرفوعة من أجهزة الاستقبال، أو انتقل إلى «رفع ملف بيانات» لتحليل ملف من جهازك."
                }
              />
            ) : (
              <div className="split-layout">
                <div style={{ display: "flex", flexDirection: "column", gap: 8, maxHeight: 420, overflowY: "auto" }}>
                  {displayedExperiments.map((exp) => {
                    const active = exp.experiment_id === selectedExpId;
                    return (
                      <div
                        key={exp.experiment_id}
                        style={{
                          display: "flex",
                          alignItems: "stretch",
                          gap: 6,
                        }}
                      >
                        <SelectableCard
                          active={active}
                          onClick={() => handleSelectExperiment(exp.experiment_id)}
                          style={{ flex: 1 }}
                        >
                          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                            <strong style={{ fontSize: 13.5 }}>{exp.name}</strong>
                            <span className="badge badge-neutral mono" dir="ltr">{exp.non_empty_file_count}/{exp.file_count} ملف</span>
                          </div>
                          <div className="mono field-hint" dir="ltr" style={{ fontSize: 11 }}>{exp.experiment_id}</div>
                          <div className="field-hint" style={{ fontSize: 11.5 }}>
                            صفوف: <strong className="mono" dir="ltr">{exp.total_rows}</strong> · أجهزة: <span className="mono" dir="ltr">{exp.canonical_receivers.join(", ") || "—"}</span>
                          </div>
                          {exp.time_min_local && (
                            <div className="mono field-hint" dir="ltr" style={{ fontSize: 11 }}>
                              {exp.time_min_local} → {exp.time_max_local}
                            </div>
                          )}
                        </SelectableCard>
                        {exp.source_type === "uploaded" && (
                          <button
                            type="button"
                            className="btn btn-sm btn-ghost"
                            title="حذف الملفات المرفوعة"
                            onClick={() => handleDeleteUploadedDataset(exp.experiment_id, exp.name)}
                            style={{ alignSelf: "center" }}
                          >
                            <Trash2 size={14} />
                          </button>
                        )}
                      </div>
                    );
                  })}
                </div>

                {selectedExperiment && (
                  <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                    <div className="kv-grid">
                      <div className="kv-item"><span className="kv-label">إجمالي الصفوف</span><span className="kv-value mono" dir="ltr">{selectedExperiment.total_rows}</span></div>
                      <div className="kv-item"><span className="kv-label">المدة الكلية</span><span className="kv-value mono" dir="ltr">{selectedExperiment.duration_seconds} s</span></div>
                      <div className="kv-item"><span className="kv-label">المستقبلات</span><span className="kv-value mono" dir="ltr">{selectedExperiment.canonical_receivers.join(", ") || "—"}</span></div>
                      <div className="kv-item"><span className="kv-label">المرسلات المكتشفة</span><span className="kv-value mono" dir="ltr">{selectedExperiment.transmitters.join(", ") || "—"}</span></div>
                      <div className="kv-item"><span className="kv-label">قيم Status</span><span className="kv-value mono" dir="ltr" style={{ fontSize: 12 }}>{JSON.stringify(selectedExperiment.status_counts)}</span></div>
                    </div>

                    {selectedExperiment.warnings?.map((w, i) => (
                      <div key={i} className="alert alert-warning">{translateBackendMessage(w)}</div>
                    ))}

                    <QualityReportPanel
                      report={expQualityReport}
                      loading={expQualityLoading}
                      error={expQualityError}
                      targetPipeline={expQualityTarget}
                      onChangeTargetPipeline={(nextPipeline) => {
                        setExpQualityTarget(nextPipeline);
                        handleCheckExperimentQuality(nextPipeline);
                      }}
                      onRunCheck={(p) => handleCheckExperimentQuality(p)}
                      onClose={() => {
                        setExpQualityReport(null);
                        setExpQualityError("");
                      }}
                      title="فحص جودة ملفات التجربة"
                    />

                    {Object.keys(selectedExperiment.bssid_tx_map || {}).length > 0 && (
                      <div className="alert alert-info">
                        ربط BSSID → TX المتاح من الجلسة/الملفات: <span className="mono" dir="ltr">{JSON.stringify(selectedExperiment.bssid_tx_map)}</span>
                      </div>
                    )}

                    <div className="table-wrap" style={{ maxHeight: 240, overflowY: "auto" }}>
                      <table>
                        <thead>
                          <tr>
                            <th>تضمين</th>
                            <th>الملف</th>
                            <th>الجهاز</th>
                            <th>الصفوف</th>
                            <th>الحجم</th>
                            <th>النطاق الزمني</th>
                            <th>النوع</th>
                          </tr>
                        </thead>
                        <tbody>
                          {selectedExperiment.files.map((f) => {
                            const checked = selectedFiles.includes(f.file_path);
                            return (
                              <tr key={f.file_path}>
                                <td>
                                  <input
                                    type="checkbox"
                                    disabled={f.row_count === 0}
                                    checked={checked}
                                    onChange={(e) => {
                                      setSelectedFiles((prev) =>
                                        e.target.checked ? [...prev, f.file_path] : prev.filter((x) => x !== f.file_path)
                                      );
                                    }}
                                  />
                                </td>
                                <td className="mono" dir="ltr" style={{ fontSize: 11.5 }} title={f.file_path}>{f.filename}</td>
                                <td className="mono" dir="ltr">{f.uploading_device || f.receivers?.join(",") || "—"}</td>
                                <td className="mono" dir="ltr">{f.row_count}</td>
                                <td className="mono" dir="ltr">{formatBytes(f.file_size_bytes)}</td>
                                <td className="mono" dir="ltr" style={{ fontSize: 11 }}>
                                  {f.time_min_local
                                    ? `${f.time_min_local.slice(11, 19)}–${f.time_max_local.slice(11, 19)}`
                                    : f.time_min_utc
                                      ? `${f.time_min_utc.slice(11, 19)}–${f.time_max_utc.slice(11, 19)}`
                                      : "فارغ"}
                                </td>
                                <td><span className="badge badge-neutral mono" dir="ltr">{f.schema_type}</span></td>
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

          {/* Step 2: Independent Pipeline Selector */}
          <div className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <h3 className="card-title"><FileCode2 size={16} /> اختيار مسار المعالجة العلمية (Notebook Pipeline)</h3>
            <div className="grid-2">
              {pipelines.map((p) => {
                const active = p.pipeline_id === selectedPipelineId;
                return (
                  <SelectableCard
                    key={p.pipeline_id}
                    size="lg"
                    active={active}
                    onClick={() => {
                      setSelectedPipelineId(p.pipeline_id);
                      setSelectedConfigId("");
                      setValidationResult(null);
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                      <strong style={{ fontSize: 14.5 }}>{translatePipelineName(p.pipeline_id, p.name)}</strong>
                      <span className={`badge ${active ? "badge-info" : "badge-neutral"}`}>{p.stages.length} مراحل</span>
                    </div>
                    <div className="mono field-hint" dir="ltr">{p.notebook_source}</div>
                    <div style={{ fontSize: 12.5, color: "var(--text-secondary)" }}>{p.description}</div>
                  </SelectableCard>
                );
              })}
            </div>
          </div>

          {/* Step 3: Parameters Configurator */}
          {selectedPipeline && (
            <ConfigConfigurator
              pipeline={selectedPipeline}
              config={currentConfig}
              onChange={(nextCfg) => {
                setConfigDrafts((prev) => ({ ...prev, [selectedPipelineId]: nextCfg }));
                setValidationResult(null);
              }}
              savedConfigs={pipelineConfigs}
              selectedConfigId={selectedConfigId}
              onSelectConfig={(cid) => {
                setSelectedConfigId(cid);
                const found = pipelineConfigs.find((c) => c.config_id === cid);
                if (found) {
                  const cloned = structuredClone(found.config);
                  if (found.is_default || !found.experiment_id) {
                    cloned.devices = buildScopedDevices(
                      detectedDeviceInfo.all,
                      cloned.devices,
                      selectedPipeline.defaults?.devices
                    );
                  }
                  setConfigDrafts((prev) => ({ ...prev, [selectedPipelineId]: cloned }));
                }
              }}
              onSaveConfig={handleSaveConfig}
              onRestoreDefaults={() => {
                setSelectedConfigId("");
                const restored = structuredClone(selectedPipeline.defaults);
                restored.devices = buildScopedDevices(
                  detectedDeviceInfo.all,
                  {},
                  selectedPipeline.defaults?.devices
                );
                setConfigDrafts((prev) => ({
                  ...prev,
                  [selectedPipelineId]: restored,
                }));
                setValidationResult(null);
                showSuccess("تمت استعادة الإعدادات الافتراضية الأصلية للدفتر.");
              }}
              onValidate={handleValidate}
              validationResult={validationResult}
              experiment={selectedExperiment}
              selectedFiles={selectedFiles}
              requestedSection={requestedConfigSection}
              detectedDeviceInfo={detectedDeviceInfo}
              onSyncDevices={handleSyncDevicesFromData}
              groundTruthInfo={groundTruthInfo}
              savedGroundTruthFiles={savedGroundTruthFiles}
              onSelectSavedGroundTruth={(path) => {
                if (!path) {
                  setGroundTruthInfo(null);
                  return;
                }
                const found = savedGroundTruthFiles.find((gt) => gt.ground_truth_path === path);
                if (found) setGroundTruthInfo(found);
              }}
              onUploadGroundTruth={handleUploadGroundTruth}
              onClearGroundTruth={() => setGroundTruthInfo(null)}
              roomProfiles={roomProfiles}
              selectedRoomProfileId={selectedRoomProfileId}
              onSelectRoomProfile={setSelectedRoomProfileId}
              onLoadRoomProfile={handleLoadRoomProfile}
              onSaveRoomProfile={handleSaveRoomProfile}
              onUpdateRoomProfile={handleUpdateRoomProfile}
              onDuplicateRoomProfile={handleDuplicateRoomProfile}
              onDeleteRoomProfile={handleDeleteRoomProfile}
            />
          )}

          {/* Step 4: Preflight Readiness Checklist */}
          {selectedExperiment && (
            <div className="card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              <div className="card-header" style={{ marginBottom: 0 }}>
                <div>
                  <h3 className="card-title"><CheckCircle2 size={16} /> قائمة فحص الجاهزية قبل التشغيل</h3>
                  <div className="card-subtitle">
                    تحقق استباقي من الملفات والأعمدة وقيمة Status وإحداثيات الأجهزة دون أي تعديل تلقائي على القيم
                  </div>
                </div>
                <span
                  className={`badge ${
                    preflight.hasErrors
                      ? "badge-danger"
                      : preflight.hasWarnings
                      ? "badge-warning"
                      : "badge-success"
                  }`}
                >
                  {preflight.hasErrors
                    ? `${preflight.errors.length} عائق`
                    : preflight.hasWarnings
                    ? `${preflight.warnings.length} تنبيه`
                    : "جاهز للتشغيل"}
                </span>
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                {preflight.items.map((item) => (
                  <div
                    key={item.id}
                    className={`alert ${
                      item.status === "error"
                        ? "alert-danger"
                        : item.status === "warning"
                        ? "alert-warning"
                        : "alert-success"
                    }`}
                    style={{ justifyContent: "space-between", alignItems: "flex-start" }}
                  >
                    <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
                      <strong style={{ fontSize: 13 }}>{item.label}</strong>
                      <span style={{ fontSize: 12.5 }}>{item.detail}</span>
                    </div>
                    <span
                      className={`badge ${
                        item.status === "error"
                          ? "badge-danger"
                          : item.status === "warning"
                          ? "badge-warning"
                          : "badge-success"
                      }`}
                    >
                      {item.status === "error" ? "غير جاهز" : item.status === "warning" ? "تحقق" : "موافق"}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </>
      )}

      {subTab === "results" && (
        <div className="split-layout">
          {/* Left: Historical Executions */}
          <div className="card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <h3 className="card-title"><Clock size={15} /> سجل عمليات المعالجة</h3>
            {runs.length === 0 ? (
              <EmptyState compact icon={Activity} title="لا توجد عمليات بعد" description="اختر تجربة واضغط تشغيل المعالجة العلمية." />
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 8, maxHeight: 540, overflowY: "auto" }}>
                {runs.map((r) => {
                  const active = r.run_id === selectedRunId;
                  return (
                    <SelectableCard
                      key={r.run_id}
                      active={active}
                      onClick={() => setSelectedRunId(r.run_id)}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                        <span className="mono" dir="ltr" style={{ fontSize: 12, fontWeight: 700 }}>{r.run_id}</span>
                        <StatusBadge status={r.status} />
                      </div>
                      <div style={{ fontSize: 12.5, fontWeight: 600 }}>{r.experiment_label || r.experiment_id}</div>
                      <div className="field-hint mono" dir="ltr" style={{ fontSize: 11 }}>
                        {r.pipeline_id === "pipeline_a_v5" ? "Pipeline A · V5" : "Pipeline B · Comprehensive"}
                      </div>
                      <div
                        className="field-hint"
                        dir="ltr"
                        style={{ fontSize: 11, display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}
                      >
                        <span className="mono-nowrap">{formatDateTime(r.created_at)}</span>
                        {r.duration_seconds ? (
                          <span className="mono-nowrap" style={{ color: "var(--text-muted)" }}>
                            ({r.duration_seconds.toFixed(1)}s)
                          </span>
                        ) : null}
                      </div>
                    </SelectableCard>
                  );
                })}
              </div>
            )}
          </div>

          {/* Right: Run Dashboard & Stage Explorer */}
          <div style={{ display: "flex", flexDirection: "column", gap: 14, minWidth: 0 }}>
            {!runDetail ? (
              <div className="card">
                <EmptyState icon={Activity} title="اختر عملية معالجة لعرض نتائجها" />
              </div>
            ) : (
              <>
                <div className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                  <div className="card-header" style={{ marginBottom: 0 }}>
                    <div>
                      <h3 className="card-title">
                        {runDetail.experiment_label} <span className="mono field-hint" dir="ltr">({runDetail.run_id})</span>
                      </h3>
                      <div className="card-subtitle">
                        {translatePipelineName(runDetail.pipeline_id)}{" "}
                        · ملفات الإدخال: <span className="mono" dir="ltr">{runDetail.input_files?.length || 0}</span>
                      </div>
                    </div>
                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                      <StatusBadge status={runDetail.status} />
                      {runDetail.status === "Running" && (
                        <button type="button" className="btn btn-sm btn-danger" onClick={handleCancelRun}>
                          <StopCircle size={13} /> إلغاء
                        </button>
                      )}
                      {(runDetail.status === "Failed" || runDetail.status === "Cancelled") && (
                        <button type="button" className="btn btn-sm btn-primary" onClick={handleRetryRun}>
                          <RotateCcw size={13} /> إعادة المحاولة
                        </button>
                      )}
                      <button type="button" className="btn btn-sm" onClick={() => setSnapshotModalRun(runDetail)}>
                        <Sliders size={13} /> لقطة الإعدادات
                      </button>
                      {runDetail.status === "Completed" && completedRunsCount >= 2 && (
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => {
                            setCompareInitialRunId(runDetail.run_id);
                            setSubTab("compare");
                          }}
                        >
                          <GitCompare size={13} /> مقارنة مع تشغيل آخر
                        </button>
                      )}
                      <button
                        type="button"
                        className="btn btn-sm btn-primary"
                        onClick={() => setPrintReportRun(runDetail)}
                      >
                        <Printer size={13} /> تقرير PDF عربي
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => handleExportDownload(`/api/processing/runs/${encodeURIComponent(runDetail.run_id)}/export/bundle`, `${runDetail.run_id}_bundle.zip`)}
                      >
                        <Archive size={13} /> حزمة ZIP
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => handleExportDownload(`/api/processing/runs/${encodeURIComponent(runDetail.run_id)}/export/json`, `${runDetail.run_id}_results.json`)}
                      >
                        <FileSpreadsheet size={13} /> JSON
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => handleExportDownload(`/api/processing/runs/${encodeURIComponent(runDetail.run_id)}/export/report`, `${runDetail.run_id}_report.md`)}
                      >
                        <FileText size={13} /> التقرير
                      </button>
                    </div>
                  </div>

                  {/* Progress bar */}
                  <div>
                    <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, marginBottom: 4 }}>
                      <span>المراحل المكتملة: {runDetail.completed_stages} / {runDetail.total_stages}</span>
                      <span className="mono" dir="ltr">{runDetail.duration_seconds ? `${runDetail.duration_seconds.toFixed(2)}s` : runDetail.current_stage || ""}</span>
                    </div>
                    <div className="progress-track">
                      <div
                        className={`progress-fill ${runDetail.status === "Failed" ? "danger" : runDetail.status === "Completed" ? "success" : ""}`}
                        style={{ width: `${runDetail.total_stages ? Math.round((runDetail.completed_stages / runDetail.total_stages) * 100) : 0}%` }}
                      />
                    </div>
                  </div>

                  {runDetail.error_message && (
                    <div className="alert alert-danger">{translateBackendMessage(runDetail.error_message)}</div>
                  )}

                  {/* Stage selector: 5 Arabic groups for Pipeline B (21 stages), flat pills for Pipeline A (5 stages) */}
                  {runDetail.pipeline_id === "pipeline_b_comprehensive" && (runDetail.stages || []).length > 0 ? (
                    <PipelineBStageSelector
                      stages={runDetail.stages || []}
                      activeStageId={activeStageId}
                      onSelectStage={setActiveStageId}
                    />
                  ) : (
                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                      {(runDetail.stages || []).map((st) => {
                        const active = st.stage_id === activeStageId;
                        const stageLabel = translateStageName(st.stage_id, st.stage_name);
                        return (
                          <button
                            key={st.stage_id}
                            type="button"
                            onClick={() => setActiveStageId(st.stage_id)}
                            className={`btn btn-sm ${active ? "btn-primary" : ""}`}
                            style={{
                              opacity: st.status === "Skipped" ? 0.65 : 1,
                              borderColor: st.status === "Failed" ? "var(--danger)" : st.status === "Completed" && !active ? "var(--success)" : undefined,
                            }}
                            title={st.reason ? translateBackendMessage(st.reason) : stageLabel}
                          >
                            <span className="mono" dir="ltr">{st.stage_order}.</span>
                            <span>{stageLabel}</span>
                            {st.status === "Completed" && <CheckCircle2 size={12} />}
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>

                {/* Active Stage Results Panel */}
                {activeStageMeta && (
                  <div className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                    <div className="card-header" style={{ marginBottom: 0 }}>
                      <div>
                        <h3 className="card-title">
                          المرحلة {activeStageMeta.stage_order}: {translateStageName(activeStageMeta.stage_id, activeStageMeta.stage_name)}
                        </h3>
                        <div className="card-subtitle mono" dir="ltr">
                          {activeStageMeta.stage_id} {activeStageMeta.duration_seconds !== null && activeStageMeta.duration_seconds !== undefined ? `· ${activeStageMeta.duration_seconds.toFixed(3)}s` : ""}
                        </div>
                      </div>
                      <StatusBadge status={activeStageMeta.status} />
                    </div>

                    {loadingStage ? (
                      <LoadingState label="جاري تحميل نتائج المرحلة..." />
                    ) : runDetail.pipeline_id === "pipeline_a_v5" ? (
                      <PipelineAResults run={runDetail} activeStageId={activeStageId} stageData={stageResult} />
                    ) : (
                      <PipelineBResults run={runDetail} activeStageId={activeStageId} stageData={stageResult} />
                    )}
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      )}

      {subTab === "compare" && (
        <RunComparisonViewer
          runs={runs}
          pipelines={pipelines}
          initialRunAId={compareInitialRunId || (runDetail?.status === "Completed" ? runDetail.run_id : "")}
        />
      )}

      {printReportRun && (
        <ReportPrintView
          run={printReportRun}
          pipelines={pipelines}
          onClose={() => setPrintReportRun(null)}
        />
      )}

      {/* Experiment Sample Preview Modal */}
      {previewModal && (
        <Modal title={`معاينة بيانات التجربة: ${previewModal.experiment?.name}`} onClose={() => setPreviewModal(null)} maxWidth={960}>
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            {previewModal.loading_report?.adaptations?.length > 0 && (
              <div className="alert alert-info">المواءمة المكتشفة: {previewModal.loading_report.adaptations.join(" · ")}</div>
            )}
            <DataTable data={previewModal.sample} title="أول 40 صفاً بعد قراءة الملفات" pageSize={10} />
            {previewModal.timeline?.length > 0 && (
              <DataTable
                data={{
                  columns: ["t", "rows"],
                  rows: previewModal.timeline,
                  total_rows: previewModal.timeline.length,
                }}
                title="توزيع القراءات الزمني (كل 10 ثوانٍ)"
                pageSize={10}
              />
            )}
          </div>
        </Modal>
      )}

      {/* Immutable Config Snapshot Modal */}
      {snapshotModalRun && (
        <Modal title={`لقطة الإعدادات والملفات — ${snapshotModalRun.run_id}`} onClose={() => setSnapshotModalRun(null)} maxWidth={820}>
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <div className="field-label">الملفات المستخدمة (Traceability):</div>
            <DataTable
              data={{
                columns: ["filename", "row_count", "uploading_device", "sha256"],
                rows: snapshotModalRun.input_files || [],
                total_rows: (snapshotModalRun.input_files || []).length,
              }}
              searchable={false}
              pageSize={10}
            />
            <div className="field-label">لقطة المعاملات غير القابلة للتعديل:</div>
            <pre className="mono code-block" style={{ maxHeight: 360, overflow: "auto", fontSize: 11.5 }}>
              {JSON.stringify(snapshotModalRun.config_snapshot, null, 2)}
            </pre>
          </div>
        </Modal>
      )}

      <ConfirmModal
        open={preflightConfirmOpen}
        title="تنبيهات الجاهزية قبل بدء المعالجة"
        variant="warning"
        confirmLabel="المتابعة والتشغيل كما هو"
        cancelLabel="مراجعة الإعدادات"
        busy={launching}
        message={
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <div>رُصدت الملاحظات التالية في قائمة الجاهزية (لن يتم تعديل أي معامل تلقائياً):</div>
            <ul style={{ margin: 0, paddingInlineStart: 18 }}>
              {preflight.warnings.map((w) => (
                <li key={w.id}>{w.detail}</li>
              ))}
            </ul>
          </div>
        }
        onConfirm={async () => {
          setPreflightConfirmOpen(false);
          await executeStartRun();
        }}
        onCancel={() => setPreflightConfirmOpen(false)}
      />
    </div>
  );
}
