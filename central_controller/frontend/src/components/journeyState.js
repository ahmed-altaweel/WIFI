export function hasPositionedRoomGeometry(cfg) {
  if (!cfg || typeof cfg !== "object") return false;
  const hasDims = Number(cfg.room_length) > 0 && Number(cfg.room_width) > 0;
  const devEntries = cfg.devices && typeof cfg.devices === "object" ? Object.entries(cfg.devices) : [];
  const validDevCoords = devEntries.filter(
    ([, coords]) => Array.isArray(coords) && coords.length >= 2 && Number.isFinite(Number(coords[0])) && Number.isFinite(Number(coords[1]))
  );
  if (validDevCoords.length >= 2) {
    return cfg.room_length === undefined && cfg.room_width === undefined ? true : hasDims;
  }
  const hasTxRx =
    Array.isArray(cfg.tx) &&
    cfg.tx.length >= 2 &&
    Number.isFinite(Number(cfg.tx[0])) &&
    Number.isFinite(Number(cfg.tx[1])) &&
    Array.isArray(cfg.rx) &&
    cfg.rx.length >= 2 &&
    Number.isFinite(Number(cfg.rx[0])) &&
    Number.isFinite(Number(cfg.rx[1]));
  return Boolean(hasTxRx && (cfg.room_length === undefined || hasDims));
}

export function evaluateJourneyStages({
  devices = [],
  summary = null,
  sessions = [],
  experiments = [],
  runs = [],
  configs = [],
  roomProfiles = [],
  processingSnapshot = null,
} = {}) {
  const safeDevices = Array.isArray(devices) ? devices : [];
  const safeSessions = Array.isArray(sessions) ? sessions : [];
  const safeExperiments = Array.isArray(experiments) ? experiments : [];
  const safeRuns = Array.isArray(runs) ? runs : [];
  const safeConfigs = Array.isArray(configs) ? configs : [];
  const safeProfiles = Array.isArray(roomProfiles) ? roomProfiles : [];

  // 1. الأجهزة
  const totalDevices = summary?.total_devices ?? safeDevices.length;
  const onlineDevices = summary?.online_devices ?? safeDevices.filter((d) => d.online).length;
  let devicesStatus = "missing";
  let devicesHint = "لا توجد أجهزة مسجلة";
  if (totalDevices > 0 && onlineDevices > 0) {
    devicesStatus = "complete";
    devicesHint = `${onlineDevices}/${totalDevices} متصل`;
  } else if (totalDevices > 0) {
    devicesStatus = "partial";
    devicesHint = `${totalDevices} مسجل (غير متصل)`;
  }

  // 2. الشبكات
  const discoveredNetworks = summary?.total_discovered_networks ?? 0;
  const selectedSessionTargets = safeSessions.reduce((acc, s) => {
    const sel = s?.network_selections || {};
    return acc + Object.values(sel).reduce((inner, list) => inner + (Array.isArray(list) ? list.length : 0), 0);
  }, 0);
  let networksStatus = "missing";
  let networksHint = totalDevices === 0 ? "بانتظار الأجهزة" : "امسح وحدد الشبكات";
  if (discoveredNetworks > 0) {
    networksStatus = "complete";
    networksHint = `${discoveredNetworks} شبكة مكتشفة`;
  } else if (selectedSessionTargets > 0) {
    networksStatus = "partial";
    networksHint = `${selectedSessionTargets} محددة بالجلسات`;
  }

  // 3. هندسة الغرفة
  const completedRuns = safeRuns.filter((r) => r.status === "Completed");
  const validProfile = safeProfiles.find((p) => hasPositionedRoomGeometry(p));
  const validSavedCustomCfg = safeConfigs.find((c) => !c.is_default && hasPositionedRoomGeometry(c.config));
  let geometryStatus = "missing";
  let geometryHint = "حدد أبعاد الغرفة والمواقع";
  if (processingSnapshot && typeof processingSnapshot.geometryValid === "boolean") {
    if (processingSnapshot.geometryValid) {
      geometryStatus = "complete";
      geometryHint = processingSnapshot.geometryDetail || "إحداثيات TX/RX مكتملة";
    } else {
      geometryStatus = processingSnapshot.roomDimsValid ? "partial" : "missing";
      geometryHint = processingSnapshot.geometryMissingDetail || "أكمل إحداثيات TX/RX";
    }
  } else if (validProfile || validSavedCustomCfg || completedRuns.length > 0) {
    geometryStatus = "complete";
    geometryHint = validProfile
      ? `ملف غرفة: ${validProfile.name}`
      : validSavedCustomCfg
      ? "إعداد هندسة محفوظ"
      : "مستخدمة في تشغيل مكتمل";
  }

  // 4. التسجيل
  const nonEmptyExperiments = safeExperiments.filter((e) => (e.total_rows || 0) > 0);
  const activeSession =
    (summary?.active_sessions ?? 0) > 0 ||
    safeSessions.some((s) => ["Recording", "Configuring", "Scheduled"].includes(s.status));
  let sessionsStatus = "missing";
  let sessionsHint = "أنشئ جلسة أو ارفع CSV";
  if (nonEmptyExperiments.length > 0) {
    sessionsStatus = "complete";
    sessionsHint = activeSession
      ? `تسجيل نشط · ${nonEmptyExperiments.length} تجربة`
      : `${nonEmptyExperiments.length} تجربة ببيانات`;
  } else if (activeSession || safeSessions.length > 0) {
    sessionsStatus = "partial";
    sessionsHint = activeSession ? "جاري التسجيل الآن..." : `${safeSessions.length} جلسة دون تسجيل بعد`;
  }

  // 5. المعالجة
  const activeRun = safeRuns.find((r) => ["Running", "Queued", "Pending"].includes(r.status));
  const latestFailedRun = safeRuns[0]?.status === "Failed";
  let processingStatus = "missing";
  let processingHint = nonEmptyExperiments.length > 0 ? "جاهز لبدء المعالجة" : "يتطلب بيانات تجربة";
  if (completedRuns.length > 0) {
    processingStatus = "complete";
    processingHint = `${completedRuns.length} تشغيل مكتمل`;
  } else if (activeRun) {
    processingStatus = "partial";
    processingHint = "جاري تنفيذ المعالجة...";
  } else if (latestFailedRun) {
    processingStatus = "partial";
    processingHint = "تعذر التشغيل الأخير";
  }

  // 6. النتائج
  let resultsStatus = "missing";
  let resultsHint = "لم تكتمل أي معالجة بعد";
  if (completedRuns.length > 0) {
    resultsStatus = "complete";
    resultsHint = "الخرائط والتقارير جاهزة";
  } else if (activeRun) {
    resultsStatus = "partial";
    resultsHint = "بانتظار اكتمال التشغيل";
  }

  const stages = [
    {
      id: "devices",
      label: "الأجهزة",
      status: devicesStatus,
      hint: devicesHint,
      target: { page: "devices" },
      ctaLabel: "إدارة الأجهزة",
    },
    {
      id: "networks",
      label: "الشبكات",
      status: networksStatus,
      hint: networksHint,
      target: { page: "networks" },
      ctaLabel: "مسح وتحديد الشبكات",
    },
    {
      id: "geometry",
      label: "هندسة الغرفة",
      status: geometryStatus,
      hint: geometryHint,
      target: { page: "processing", subTab: "setup", section: "geometry" },
      ctaLabel: "ضبط هندسة الغرفة",
    },
    {
      id: "sessions",
      label: "التسجيل",
      status: sessionsStatus,
      hint: sessionsHint,
      target: { page: "sessions" },
      ctaLabel: "فتح جلسات التسجيل",
    },
    {
      id: "processing",
      label: "المعالجة",
      status: processingStatus,
      hint: processingHint,
      target: { page: "processing", subTab: "setup", section: "experiment" },
      ctaLabel: "إعداد وتشغيل المعالجة",
    },
    {
      id: "results",
      label: "النتائج",
      status: resultsStatus,
      hint: resultsHint,
      target: { page: "processing", subTab: "results" },
      ctaLabel: "عرض النتائج",
    },
  ];

  const completeCount = stages.filter((s) => s.status === "complete").length;
  const missingStages = stages.filter((s) => s.status !== "complete");

  let nextStage = null;
  if (totalDevices === 0 && nonEmptyExperiments.length > 0 && completedRuns.length === 0) {
    // Offline/uploaded dataset workflow without live receivers
    nextStage =
      stages.find((s) => (s.id === "geometry" || s.id === "processing" || s.id === "results") && s.status !== "complete") ||
      stages[4];
  } else {
    nextStage = missingStages[0] || stages[stages.length - 1];
  }

  return {
    stages,
    completeCount,
    totalCount: stages.length,
    allComplete: completeCount === stages.length,
    missingStages,
    nextStage,
  };
}
