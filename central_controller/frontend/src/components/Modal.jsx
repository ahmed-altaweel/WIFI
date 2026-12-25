import React, { useCallback, useEffect, useId, useRef, useState } from "react";
import { AlertTriangle, X } from "lucide-react";

export function Modal({
  title,
  onClose,
  children,
  footer,
  maxWidth,
  closeOnBackdrop = true,
  dirty = false,
  discardConfirmText = "لديك تعديلات غير محفوظة. هل تريد إغلاق النافذة وتجاهل التعديلات؟",
}) {
  const titleId = useId();
  const [confirmingDiscard, setConfirmingDiscard] = useState(false);
  const backdropMouseDownRef = useRef(false);
  const panelRef = useRef(null);
  const previousFocusRef = useRef(null);

  useEffect(() => {
    previousFocusRef.current = document.activeElement;
    panelRef.current?.focus?.();
    return () => {
      previousFocusRef.current?.focus?.();
    };
  }, []);

  useEffect(() => {
    if (!dirty) setConfirmingDiscard(false);
  }, [dirty]);

  const requestClose = useCallback(() => {
    if (!onClose) return;
    if (dirty) {
      setConfirmingDiscard(true);
      return;
    }
    onClose();
  }, [dirty, onClose]);

  useEffect(() => {
    const getFocusable = () => {
      const panel = panelRef.current;
      if (!panel || typeof panel.querySelectorAll !== "function") return [];
      const selector =
        'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';
      try {
        return Array.from(panel.querySelectorAll(selector)).filter(
          (el) => !el.disabled && el.getAttribute?.("aria-hidden") !== "true"
        );
      } catch {
        return [];
      }
    };

    const onKeyDown = (e) => {
      if (e.key === "Escape") {
        if (confirmingDiscard) {
          setConfirmingDiscard(false);
          return;
        }
        requestClose();
        return;
      }
      if (e.key === "Tab") {
        const focusable = getFocusable();
        if (focusable.length === 0) {
          e.preventDefault?.();
          panelRef.current?.focus?.();
          return;
        }
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        if (e.shiftKey) {
          if (document.activeElement === first || document.activeElement === panelRef.current) {
            e.preventDefault?.();
            last.focus?.();
          }
        } else if (document.activeElement === last) {
          e.preventDefault?.();
          first.focus?.();
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [confirmingDiscard, requestClose]);

  const handleBackdropMouseDown = (e) => {
    backdropMouseDownRef.current = e.target === e.currentTarget;
  };

  const handleBackdropClick = (e) => {
    if (!closeOnBackdrop) return;
    if (e.target !== e.currentTarget || !backdropMouseDownRef.current) return;
    backdropMouseDownRef.current = false;
    requestClose();
  };

  return (
    <div className="modal-backdrop" onMouseDown={handleBackdropMouseDown} onClick={handleBackdropClick}>
      <div
        ref={panelRef}
        tabIndex={-1}
        className="modal-panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        style={maxWidth ? { maxWidth } : undefined}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-header">
          <h3 id={titleId} style={{ margin: 0, fontSize: 16, fontWeight: 700 }}>
            {title}
          </h3>
          {onClose && (
            <button
              type="button"
              className="btn btn-sm btn-ghost"
              onClick={requestClose}
              aria-label="إغلاق"
              title="إغلاق (Esc)"
            >
              <X size={15} />
            </button>
          )}
        </div>
        {confirmingDiscard && (
          <div
            className="alert alert-warning"
            role="alert"
            style={{
              margin: "12px 20px 0",
              justifyContent: "space-between",
              alignItems: "center",
              flexWrap: "wrap",
              gap: 10,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <AlertTriangle size={16} style={{ flexShrink: 0 }} />
              <span>{discardConfirmText}</span>
            </div>
            <div style={{ display: "flex", gap: 8 }}>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => setConfirmingDiscard(false)}
              >
                متابعة التعديل
              </button>
              <button
                type="button"
                className="btn btn-sm btn-danger"
                onClick={() => {
                  setConfirmingDiscard(false);
                  onClose?.();
                }}
              >
                تجاهل التغييرات
              </button>
            </div>
          </div>
        )}
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-footer">{footer}</div>}
      </div>
    </div>
  );
}
