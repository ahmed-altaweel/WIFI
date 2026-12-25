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
          <button type="button" className="btn btn-secondary" disabled={busy} onClick={onCancel}>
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
      <div className="confirm-body">
        <div
          className={`confirm-icon ${variant === "danger" ? "confirm-icon-danger" : "confirm-icon-warning"}`}
          aria-hidden="true"
        >
          <AlertTriangle size={18} />
        </div>
        <div className="confirm-message">{message}</div>
      </div>
    </Modal>
  );
}
