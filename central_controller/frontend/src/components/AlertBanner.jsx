import React from "react";
import { AlertCircle, AlertTriangle, CheckCircle2, Info, X } from "lucide-react";

const ICON_MAP = {
  danger: AlertCircle,
  warning: AlertTriangle,
  success: CheckCircle2,
  info: Info,
};

export function AlertBanner({ notice, type, onClose, style, children }) {
  const resolvedType = notice?.type || type || "info";
  const content = notice ? notice.text : children;
  if (!content) return null;

  const Icon = ICON_MAP[resolvedType] || Info;

  return (
    <div
      className={`alert alert-${resolvedType}`}
      style={{ justifyContent: "space-between", alignItems: "center", ...style }}
      role="alert"
    >
      <div style={{ display: "flex", alignItems: "center", gap: 9, flex: 1, minWidth: 0 }}>
        <Icon size={16} style={{ flexShrink: 0 }} />
        <div style={{ flex: 1, minWidth: 0, lineHeight: 1.55 }}>{content}</div>
      </div>
      {onClose && (
        <button
          type="button"
          className="alert-close"
          onClick={onClose}
          aria-label="إغلاق التنبيه"
          title="إغلاق"
        >
          <X size={14} />
        </button>
      )}
    </div>
  );
}
