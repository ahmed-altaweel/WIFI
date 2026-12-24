import { useCallback, useEffect, useRef, useState } from "react";

export function useNotice(autoDismissMs = 5000) {
  const [notice, setNotice] = useState(null);
  const timerRef = useRef(null);

  const clearTimer = useCallback(() => {
    if (timerRef.current) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const clearNotice = useCallback(() => {
    clearTimer();
    setNotice(null);
  }, [clearTimer]);

  const showNotice = useCallback(
    (type, text, persist = false) => {
      clearTimer();
      if (!text) {
        setNotice(null);
        return;
      }
      setNotice({ type, text });
      if (!persist && type !== "danger" && autoDismissMs > 0) {
        timerRef.current = setTimeout(() => {
          setNotice(null);
          timerRef.current = null;
        }, autoDismissMs);
      }
    },
    [autoDismissMs, clearTimer]
  );

  useEffect(() => () => clearTimer(), [clearTimer]);

  return {
    notice,
    clearNotice,
    showError: useCallback((text) => showNotice("danger", text, true), [showNotice]),
    showSuccess: useCallback((text) => showNotice("success", text), [showNotice]),
    showInfo: useCallback((text) => showNotice("info", text), [showNotice]),
    showWarning: useCallback((text) => showNotice("warning", text), [showNotice]),
  };
}
