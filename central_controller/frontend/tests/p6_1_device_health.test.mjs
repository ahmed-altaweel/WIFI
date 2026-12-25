import assert from "node:assert/strict";
import test from "node:test";

import {
  extractDeviceHealth,
  summarizeRecordingUploadStatus,
} from "../src/utils/deviceHealth.js";

test("P6-1: modern agent health metrics render queue counts, clock source, disk space, and upload error", () => {
  const health = extractDeviceHealth({
    device_id: "rx-modern",
    metrics: {
      clock_source: "controller_http",
      clock_offset_seconds: -0.015,
      disk_free_mb: 2048.5,
      upload_queue: {
        total: 5,
        pending: 1,
        retry_wait: 2,
        failed: 1,
        completed: 1,
        active: true,
        current_file: "RSSI.csv",
      },
      last_upload_error: "Upload failed (RSSI.csv): Connection refused",
    },
  });

  assert.equal(health.hasUploadQueue, true);
  assert.equal(health.queuedTotal, 3);
  assert.equal(health.queue.pending, 1);
  assert.equal(health.queue.retry_wait, 2);
  assert.equal(health.queue.failed, 1);
  assert.equal(health.queue.completed, 1);
  assert.equal(health.diskLabel, "2.0 GB");
  assert.match(health.clockLabel, /وحدة التحكم/);
  assert.notEqual(health.uploadErrorLabel, "غير متاح");
  assert.match(health.uploadErrorLabel, /فشل رفع|RSSI\.csv/);

  const largeDisk = extractDeviceHealth({
    device_id: "rx-large",
    metrics: { disk_free_mb: 71868.6 },
  });
  assert.equal(largeDisk.diskLabel, "70.2 GB");

  const smallDisk = extractDeviceHealth({
    device_id: "rx-small",
    metrics: { disk_free_mb: 512 },
  });
  assert.equal(smallDisk.diskLabel, "512 MB");
});

test("P6-1: older agent without optional heartbeat health fields displays غير متاح cleanly", () => {
  for (const legacyDevice of [
    { device_id: "rx-old-1", metrics: { cpu_percent: 22.0 } },
    { device_id: "rx-old-2", metrics: null },
    { device_id: "rx-old-3" },
  ]) {
    const health = extractDeviceHealth(legacyDevice);
    assert.equal(health.hasUploadQueue, false);
    assert.equal(health.queueLabel, "غير متاح");
    assert.equal(health.clockLabel, "غير متاح");
    assert.equal(health.diskLabel, "غير متاح");
    assert.equal(health.uploadErrorLabel, "غير متاح");
  }
});

test("P6-1: summarizeRecordingUploadStatus tracks uploading, failed, completed, and older-agent fallback", () => {
  const rec = { recording_id: "rec-1", device_id: "rx-modern", status: "Stopped" };
  const uploading = summarizeRecordingUploadStatus(
    rec,
    [
      {
        upload_id: "u1",
        recording_id: "rec-1",
        status: "Completed",
        total_bytes: 100,
        uploaded_bytes: 100,
      },
      {
        upload_id: "u2",
        recording_id: "rec-1",
        status: "Uploading",
        total_bytes: 100,
        uploaded_bytes: 50,
      },
    ],
    { metrics: { upload_queue: { pending: 0, retry_wait: 0, failed: 0, completed: 1 } } }
  );
  assert.equal(uploading.badgeStatus, "Uploading");
  assert.equal(uploading.progressPercent, 75);
  assert.equal(uploading.completedCount, 1);
  assert.equal(uploading.totalCount, 2);

  const failed = summarizeRecordingUploadStatus(
    rec,
    [
      {
        upload_id: "u1",
        recording_id: "rec-1",
        status: "Failed",
        total_bytes: 100,
        uploaded_bytes: 20,
        error_message: "Checksum mismatch (expected aaa, got bbb)",
      },
    ],
    null
  );
  assert.equal(failed.badgeStatus, "Failed");
  assert.match(failed.errorText, /عدم تطابق البصمة/);

  const olderMissing = summarizeRecordingUploadStatus(
    { recording_id: "rec-old", device_id: "rx-old", status: "Stopped" },
    [],
    { device_id: "rx-old", metrics: {} }
  );
  assert.equal(olderMissing.badgeStatus, null);
  assert.equal(olderMissing.label, "غير متاح");
});
