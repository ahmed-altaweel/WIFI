import React from "react";
import { AlertCircle, AlertTriangle, CheckCircle2, Info, X } from "lucide-react";
import { translateBackendMessage } from "../utils/arTranslator";

const ICON_MAP = {
  danger: AlertCircle,
  warning: AlertTriangle,
  success: CheckCircle2,
  info: Info,
};

export function AlertBanner({ notice, type, onClose, style, children }) {
  const resolvedType = notice?.type || type || "info";
  const rawContent = notice ? notice.text : children;
  if (!rawContent) return null;

  const content = typeof rawContent === "string" ? translateBackendMessage(rawContent) : rawContent;
  const Icon = ICON_MAP[resolvedType] || Info;

  return (
    <div
      className={`alert alert-${resolvedType} alert-banner`}
      style={style}
      role="alert"
      aria-live={resolvedType === "danger" ? "assertive" : "polite"}
    >
      <div className="alert-banner-content">
        <Icon size={16} className="alert-banner-icon" aria-hidden="true" />
        <div className="alert-banner-text">{content}</div>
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
