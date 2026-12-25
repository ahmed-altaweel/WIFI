import { useEffect, useRef, useState } from "react";
import { getStoredToken, notifyUnauthorized } from "../api/client";

const AUTH_CLOSE_CODES = new Set([1008, 4001, 4401]);

export function useWebSocket(onEvent) {
  const [connected, setConnected] = useState(false);
  const [reconnectCount, setReconnectCount] = useState(0);
  const onEventRef = useRef(onEvent);
  onEventRef.current = onEvent;

  useEffect(() => {
    let ws = null;
    let reconnectTimer = null;
    let pingTimer = null;
    let cancelled = false;
    let authRejected = false;
    let openedOnceInAttempt = false;
    let sawDisconnect = false;

    const scheduleReconnect = () => {
      if (cancelled || authRejected || reconnectTimer || !getStoredToken()) return;
      reconnectTimer = setTimeout(() => {
        reconnectTimer = null;
        connect();
      }, 2500);
    };

    const verifyTokenAfterHandshakeFailure = async (token) => {
      if (typeof fetch !== "function") {
        scheduleReconnect();
        return;
      }
      try {
        const res = await fetch("/api/auth/me", {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (cancelled || authRejected) return;
        if (res.status === 401) {
          authRejected = true;
          notifyUnauthorized();
          return;
        }
      } catch {
        // Network error while backend restarts — keep retrying
      }
      if (!cancelled && !authRejected) {
        scheduleReconnect();
      }
    };

    const handleGlobalUnauthorized = () => {
      authRejected = true;
      if (reconnectTimer) {
        clearTimeout(reconnectTimer);
        reconnectTimer = null;
      }
      if (pingTimer) {
        clearInterval(pingTimer);
        pingTimer = null;
      }
      ws?.close();
    };
    window.addEventListener("vtw:unauthorized", handleGlobalUnauthorized);

    const connect = () => {
      const token = getStoredToken();
      if (!token || cancelled || authRejected) return;

      openedOnceInAttempt = false;
      const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
      const url = `${proto}//${window.location.host}/ws`;
      ws = new WebSocket(url);

      ws.onopen = () => {
        openedOnceInAttempt = true;
        ws.send(JSON.stringify({ type: "auth", token }));
        setConnected(true);
        if (sawDisconnect) {
          sawDisconnect = false;
          setReconnectCount((c) => c + 1);
        }
        pingTimer = setInterval(() => {
          if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send("ping");
          }
        }, 20000);
      };

      ws.onmessage = (evt) => {
        try {
          const parsed = JSON.parse(evt.data);
          if (onEventRef.current) {
            onEventRef.current(parsed);
          }
        } catch {
          // ignore malformed ws message
        }
      };

      ws.onclose = (evt) => {
        setConnected(false);
        if (pingTimer) {
          clearInterval(pingTimer);
          pingTimer = null;
        }
        if (cancelled || authRejected) return;

        if (AUTH_CLOSE_CODES.has(evt?.code) || !getStoredToken()) {
          authRejected = true;
          notifyUnauthorized();
          return;
        }

        sawDisconnect = true;
        if (!openedOnceInAttempt) {
          verifyTokenAfterHandshakeFailure(token);
          return;
        }
        scheduleReconnect();
      };

      ws.onerror = () => {
        ws?.close();
      };
    };

    connect();
    return () => {
      cancelled = true;
      window.removeEventListener("vtw:unauthorized", handleGlobalUnauthorized);
      if (pingTimer) clearInterval(pingTimer);
      if (reconnectTimer) clearTimeout(reconnectTimer);
      ws?.close();
    };
  }, []);

  return { wsConnected: connected, reconnectCount };
}
