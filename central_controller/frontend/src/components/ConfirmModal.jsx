import React from "react";
import { AlertTriangle } from "lucide-react";
import { Modal } from "./Modal";

export function ConfirmModal({
  open,
  title,
  message,
  confirmLabel = "تأكيد",
  cancelLabel = "إلغاء",
  variant = "danger",
  busy = false,
  onConfirm,
  onCancel,
}) {
  if (!open) return null;

  return (
    <Modal
      title={title}
      onClose={busy ? undefined : onCancel}
      maxWidth="460px"
      footer={
        <>
          <button type="button" className="btn" disabled={busy} onClick={onCancel}>
            {cancelLabel}
          </button>
          <button
            type="button"
            className={`btn ${variant === "danger" ? "btn-danger" : "btn-primary"}`}
            disabled={busy}
            onClick={onConfirm}
          >
            {busy ? "جاري التنفيذ..." : confirmLabel}
          </button>
        </>
      }
    >
      <div style={{ display: "flex", alignItems: "flex-start", gap: 12 }}>
        <div
          style={{
            width: 38,
            height: 38,
            borderRadius: 10,
            background: variant === "danger" ? "var(--danger-soft)" : "var(--warning-soft)",
            color: variant === "danger" ? "var(--danger)" : "var(--warning)",
            display: "grid",
            placeItems: "center",
            flexShrink: 0,
          }}
        >
          <AlertTriangle size={18} />
        </div>
        <div style={{ fontSize: 13.5, color: "var(--text-secondary)", lineHeight: 1.7 }}>
          {message}
        </div>
      </div>
    </Modal>
  );
}
