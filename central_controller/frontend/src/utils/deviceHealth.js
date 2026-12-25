import { isolateLtr, translateBackendMessage } from "./arTranslator.js";
import { formatDiskMb } from "./formatters.js";

export const UNAVAILABLE_LABEL = "غير متاح";

/**
 * Format heartbeat clock source & optional offset for Arabic UI display.
 */
export function formatClockSourceLabel(clockSource, offsetSeconds = null) {
  if (!clockSource || typeof clockSource !== "string" || !clockSource.trim()) {
    return UNAVAILABLE_LABEL;
  }
  const src = clockSource.trim();
  let label;
  if (src === "controller_http") {
    label = "وحدة التحكم";
  } else if (src.startsWith("ntp:")) {
    label = `NTP (${isolateLtr(src.slice(4))})`;
  } else if (src === "local") {
    label = "ساعة محلية";
  } else {
    label = isolateLtr(src);
  }
  if (typeof offsetSeconds === "number" && Number.isFinite(offsetSeconds)) {
    return `${label} (${isolateLtr(`${offsetSeconds}s`)})`;
  }
  return label;
}

/**
 * Extract optional P6-1 health & upload queue telemetry from a device record,
 * degrading cleanly to "غير متاح" for older receiver agents.
 */
export function extractDeviceHealth(device) {
  const metrics = device?.metrics && typeof device.metrics === "object" ? device.metrics : null;
  const rawQueue =
    metrics?.upload_queue && typeof metrics.upload_queue === "object" && !Array.isArray(metrics.upload_queue)
      ? metrics.upload_queue
      : null;

  const hasUploadQueue = Boolean(rawQueue);
  const queue = hasUploadQueue
    ? {
        total: Number(rawQueue.total || 0),
        pending: Number(rawQueue.pending || 0),
        retry_wait: Number(rawQueue.retry_wait || 0),
        failed: Number(rawQueue.failed || 0),
        completed: Number(rawQueue.completed || 0),
        active: Boolean(rawQueue.active),
        current_file: rawQueue.current_file || null,
      }
    : null;
  const queuedTotal = queue ? queue.pending + queue.retry_wait : null;

  let queueLabel = UNAVAILABLE_LABEL;
  if (queue) {
    const failedPart = queue.failed > 0 ? `، فشل ${queue.failed}` : "";
    if (queue.active && queue.current_file) {
      queueLabel = `جاري رفع ${isolateLtr(queue.current_file)} (انتظار ${queuedTotal}، مكتمل ${queue.completed}${failedPart})`;
    } else {
      queueLabel = `انتظار ${queuedTotal}، مكتمل ${queue.completed}${failedPart}`;
    }
  }

  const hasClockSource = Boolean(metrics && typeof metrics.clock_source === "string" && metrics.clock_source.trim());
  const clockLabel = hasClockSource
    ? formatClockSourceLabel(metrics.clock_source, metrics.clock_offset_seconds)
    : UNAVAILABLE_LABEL;

  const hasDiskFree = typeof metrics?.disk_free_mb === "number" && Number.isFinite(metrics.disk_free_mb);
  const diskFreeMb = hasDiskFree ? metrics.disk_free_mb : null;
  const diskLabel = hasDiskFree ? formatDiskMb(diskFreeMb) : UNAVAILABLE_LABEL;

  const hasUploadErrorField = Boolean(metrics && ("last_upload_error" in metrics || hasUploadQueue));
  const rawUploadError = metrics?.last_upload_error ? String(metrics.last_upload_error) : "";
  const uploadErrorText = rawUploadError ? translateBackendMessage(rawUploadError) : "";
  const uploadErrorLabel = uploadErrorText || (hasUploadErrorField ? "لا توجد أخطاء" : UNAVAILABLE_LABEL);

  return {
    hasUploadQueue,
    queue,
    queuedTotal,
    queueLabel,
    hasClockSource,
    clockSource: hasClockSource ? String(metrics.clock_source).trim() : null,
    clockOffsetSeconds: metrics?.clock_offset_seconds ?? null,
    clockLabel,
    hasDiskFree,
    diskFreeMb,
    diskLow: hasDiskFree && diskFreeMb < 512,
    diskLabel,
    hasUploadErrorField,
    uploadErrorText,
    uploadErrorLabel,
  };
}

/**
 * Summarize per-recording upload progress & terminal status from server uploads
 * and device heartbeat telemetry, falling back to "غير متاح" for older agents.
 */
export function summarizeRecordingUploadStatus(recording, uploads = [], device = null) {
  if (!recording?.recording_id) {
    return {
      badgeStatus: null,
      label: UNAVAILABLE_LABEL,
      progressPercent: null,
      completedCount: 0,
      totalCount: 0,
      errorText: "",
    };
  }

  const matching = (Array.isArray(uploads) ? uploads : []).filter(
    (u) => u && u.recording_id === recording.recording_id
  );

  if (matching.length > 0) {
    let totalBytes = 0;
    let uploadedBytes = 0;
    let completedCount = 0;
    const failedItems = [];
    const uploadingItems = [];

    for (const u of matching) {
      const tb = Number(u.total_bytes || 0);
      const ub = Number(u.uploaded_bytes || 0);
      totalBytes += tb;
      uploadedBytes += Math.min(ub, tb > 0 ? tb : ub);
      if (u.status === "Completed") completedCount += 1;
      else if (u.status === "Failed") failedItems.push(u);
      else if (u.status === "Uploading") uploadingItems.push(u);
    }

    const progressPercent =
      totalBytes > 0
        ? Math.min(100, Math.round((uploadedBytes / totalBytes) * 100))
        : completedCount === matching.length
          ? 100
          : 0;

    let badgeStatus = "Pending";
    if (failedItems.length > 0) {
      badgeStatus = "Failed";
    } else if (completedCount === matching.length) {
      badgeStatus = "Completed";
    } else if (uploadingItems.length > 0) {
      badgeStatus = "Uploading";
    }

    const firstError = failedItems.find((it) => it.error_message)?.error_message || "";
    const errorText = firstError ? translateBackendMessage(firstError) : "";

    let label = `${completedCount}/${matching.length}`;
    if (badgeStatus === "Completed") {
      label = `${completedCount}/${matching.length} ملف`;
    } else if (badgeStatus === "Uploading") {
      label = `${progressPercent}% (${completedCount}/${matching.length})`;
    } else if (badgeStatus === "Failed") {
      label = `${failedItems.length} فاشل (${completedCount}/${matching.length})`;
    }

    return {
      badgeStatus,
      label,
      progressPercent,
      completedCount,
      totalCount: matching.length,
      errorText,
    };
  }

  if (["Configuring", "Scheduled", "Recording"].includes(recording.status)) {
    return {
      badgeStatus: null,
      label: "بانتظار انتهاء التسجيل",
      progressPercent: null,
      completedCount: 0,
      totalCount: 0,
      errorText: "",
    };
  }

  const health = extractDeviceHealth(device);
  if (health.hasUploadQueue) {
    if (health.queue.active) {
      return {
        badgeStatus: "Uploading",
        label: health.queue.current_file ? isolateLtr(health.queue.current_file) : "جاري التحضير",
        progressPercent: null,
        completedCount: 0,
        totalCount: 0,
        errorText: health.uploadErrorText,
      };
    }
    if (health.queuedTotal > 0) {
      return {
        badgeStatus: "Pending",
        label: `في الطابور (${health.queuedTotal})`,
        progressPercent: null,
        completedCount: 0,
        totalCount: 0,
        errorText: health.uploadErrorText,
      };
    }
    if (health.queue.failed > 0) {
      return {
        badgeStatus: "Failed",
        label: `فاشل (${health.queue.failed})`,
        progressPercent: null,
        completedCount: 0,
        totalCount: 0,
        errorText: health.uploadErrorText,
      };
    }
    if ((recording.measurement_count ?? 0) === 0 && ["Stopped", "Cancelled"].includes(recording.status)) {
      return {
        badgeStatus: null,
        label: "لا توجد بيانات",
        progressPercent: null,
        completedCount: 0,
        totalCount: 0,
        errorText: "",
      };
    }
    return {
      badgeStatus: null,
      label: "لم يبدأ الرفع",
      progressPercent: null,
      completedCount: 0,
      totalCount: 0,
      errorText: "",
    };
  }

  return {
    badgeStatus: null,
    label: UNAVAILABLE_LABEL,
    progressPercent: null,
    completedCount: 0,
    totalCount: 0,
    errorText: "",
  };
}
