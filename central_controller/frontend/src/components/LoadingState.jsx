import React from "react";
import { Loader2 } from "lucide-react";

export function LoadingState({ label = "جاري التحميل...", compact = false }) {
  return (
    <div
      className={`loading-state ${compact ? "loading-state-compact" : ""}`}
      role="status"
      aria-live="polite"
    >
      <Loader2 size={compact ? 15 : 18} className="spin" aria-hidden="true" />
      <span>{label}</span>
    </div>
  );
}
