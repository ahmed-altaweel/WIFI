import React, { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Info } from "lucide-react";

const VIEWPORT_PAD = 8;
const POPOVER_GAP = 6;
const MAX_POPOVER_WIDTH = 280;

function computeTooltipPosition(triggerEl, popoverEl) {
  if (!triggerEl || typeof triggerEl.getBoundingClientRect !== "function") {
    return { top: VIEWPORT_PAD, left: VIEWPORT_PAD, placement: "bottom", offscreen: false };
  }
  const rect = triggerEl.getBoundingClientRect();
  const vw = typeof window !== "undefined" && window.innerWidth ? window.innerWidth : 1280;
  const vh = typeof window !== "undefined" && window.innerHeight ? window.innerHeight : 800;

  const offscreen =
    rect.width > 0 &&
    rect.height > 0 &&
    (rect.bottom < 0 || rect.top > vh || rect.right < 0 || rect.left > vw);

  const popRect = popoverEl?.getBoundingClientRect?.();
  const popW = Math.min(MAX_POPOVER_WIDTH, popRect?.width > 20 ? popRect.width : 240);
  const popH = popRect?.height > 10 ? popRect.height : 64;

  const isRtl =
    typeof document !== "undefined" &&
    (document.documentElement?.getAttribute?.("dir") === "rtl" ||
      document.documentElement?.dir === "rtl" ||
      (typeof window !== "undefined" &&
        typeof window.getComputedStyle === "function" &&
        document.documentElement &&
        window.getComputedStyle(document.documentElement)?.direction === "rtl"));

  let left = isRtl ? rect.right - popW : rect.left;
  left = Math.max(VIEWPORT_PAD, Math.min(left, vw - popW - VIEWPORT_PAD));

  let placement = "bottom";
  let top = rect.bottom + POPOVER_GAP;
  if (top + popH > vh - VIEWPORT_PAD && rect.top - popH - POPOVER_GAP >= VIEWPORT_PAD) {
    placement = "top";
    top = rect.top - popH - POPOVER_GAP;
  } else {
    top = Math.max(VIEWPORT_PAD, Math.min(top, vh - popH - VIEWPORT_PAD));
  }

  return { top: Math.round(top), left: Math.round(left), placement, offscreen };
}

export function InfoTooltip({ text, label = "معلومات إضافية", className = "" }) {
  const tooltipId = useId();
  const triggerRef = useRef(null);
  const popoverRef = useRef(null);
  const closeTimerRef = useRef(null);
  const [open, setOpen] = useState(false);
  const [pinned, setPinned] = useState(false);
  const [coords, setCoords] = useState({ top: 0, left: 0, placement: "bottom" });

  const hasContent = text !== null && text !== undefined && String(text).trim() !== "";

  const clearCloseTimer = useCallback(() => {
    if (closeTimerRef.current) {
      clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  }, []);

  const closeAll = useCallback(() => {
    clearCloseTimer();
    setPinned(false);
    setOpen(false);
  }, [clearCloseTimer]);

  const openNow = useCallback(() => {
    clearCloseTimer();
    setOpen(true);
  }, [clearCloseTimer]);

  const scheduleClose = useCallback(() => {
    clearCloseTimer();
    if (pinned) return;
    closeTimerRef.current = setTimeout(() => {
      closeTimerRef.current = null;
      setOpen(false);
    }, 80);
  }, [clearCloseTimer, pinned]);

  const updatePosition = useCallback(() => {
    if (!triggerRef.current) return;
    const pos = computeTooltipPosition(triggerRef.current, popoverRef.current);
    if (pos.offscreen) {
      closeAll();
      return;
    }
    setCoords({ top: pos.top, left: pos.left, placement: pos.placement });
  }, [closeAll]);

  useLayoutEffect(() => {
    if (!open) return undefined;
    updatePosition();
    const rafId = typeof requestAnimationFrame === "function" ? requestAnimationFrame(updatePosition) : null;
    return () => {
      if (rafId !== null && typeof cancelAnimationFrame === "function") {
        cancelAnimationFrame(rafId);
      }
    };
  }, [open, text, updatePosition]);

  useEffect(() => {
    if (!open) return undefined;
    const onKeyDown = (e) => {
      if (e.key === "Escape") {
        closeAll();
      }
    };
    const onViewportChange = () => {
      updatePosition();
    };
    const onPointerDown = (e) => {
      if (
        triggerRef.current?.contains?.(e.target) ||
        popoverRef.current?.contains?.(e.target)
      ) {
        return;
      }
      closeAll();
    };

    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("scroll", onViewportChange, true);
    window.addEventListener("resize", onViewportChange);
    document.addEventListener("mousedown", onPointerDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("scroll", onViewportChange, true);
      window.removeEventListener("resize", onViewportChange);
      document.removeEventListener("mousedown", onPointerDown);
    };
  }, [open, closeAll, updatePosition]);

  useEffect(() => () => clearCloseTimer(), [clearCloseTimer]);

  if (!hasContent) return null;

  const popoverNode = open ? (
    <div
      ref={popoverRef}
      id={tooltipId}
      role="tooltip"
      className="info-tooltip-popover"
      data-placement={coords.placement}
      style={{ top: coords.top, left: coords.left }}
      onMouseEnter={openNow}
      onMouseLeave={scheduleClose}
      onClick={(e) => e.stopPropagation()}
    >
      {text}
    </div>
  ) : null;

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        className={`info-tooltip-trigger ${className}`.trim()}
        aria-label={label}
        aria-expanded={open}
        aria-describedby={open ? tooltipId : undefined}
        onMouseEnter={openNow}
        onMouseLeave={scheduleClose}
        onFocus={openNow}
        onBlur={(e) => {
          if (popoverRef.current?.contains?.(e.relatedTarget)) return;
          if (!pinned) scheduleClose();
        }}
        onClick={(e) => {
          e.stopPropagation();
          clearCloseTimer();
          if (pinned) {
            setPinned(false);
            setOpen(false);
          } else {
            setPinned(true);
            setOpen(true);
          }
        }}
      >
        <Info size={13} aria-hidden="true" />
      </button>
      {popoverNode &&
        (typeof document !== "undefined" && document.body && typeof createPortal === "function"
          ? createPortal(popoverNode, document.body)
          : popoverNode)}
    </>
  );
}
