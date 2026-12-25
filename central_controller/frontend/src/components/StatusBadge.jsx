import React from "react";
import { translateStatus } from "../utils/arTranslator";

const STATUS_STYLE = {
  Connected: "badge-success",
  Idle: "badge-info",
  Scanning: "badge-info",
  Configuring: "badge-warning",
  Scheduled: "badge-warning",
  Recording: "badge-danger",
  Stopping: "badge-warning",
  Uploading: "badge-info",
  "Upload Complete": "badge-success",
  Completed: "badge-success",
  Running: "badge-info",
  Skipped: "badge-warning",
  Cancelled: "badge-neutral",
  Stopped: "badge-neutral",
  Draft: "badge-neutral",
  Ready: "badge-info",
  Disconnected: "badge-neutral",
  Offline: "badge-neutral",
  Error: "badge-danger",
  Failed: "badge-danger",
  Pending: "badge-warning",
  timed_out: "badge-danger",
  failed: "badge-danger",
  executed: "badge-success",
  acknowledged: "badge-info",
  delivered: "badge-info",
  pending: "badge-warning",
};

const PULSING_STATUSES = new Set(["Recording", "Scanning", "Uploading", "Configuring", "Stopping", "Running"]);

export function StatusBadge({ status }) {
  const cls = STATUS_STYLE[status] || "badge-neutral";
  const label = translateStatus(status);
  const pulse = PULSING_STATUSES.has(status);
  return (
    <span className={`badge ${cls}`} title={status ? `${label} (${status})` : label}>
      <span className={`status-dot ${pulse ? "pulse" : ""}`} aria-hidden="true" />
      <span>{label}</span>
    </span>
  );
}
