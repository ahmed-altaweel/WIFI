"""WebSocket connection manager and real-time activity log broadcaster."""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from datetime import datetime, timezone
from typing import Any, Deque, Dict, List, Set

from fastapi import WebSocket

logger = logging.getLogger("vtw.controller.ws")


class WebSocketManager:
    """Broadcasts live telemetry, command states, and activity logs to authenticated web clients."""

    def __init__(self, max_activity_history: int = 200, send_timeout_seconds: float = 1.5):
        self._connections: Set[WebSocket] = set()
        self._activity_log: Deque[Dict[str, Any]] = deque(maxlen=max_activity_history)
        self._send_timeout_seconds = float(send_timeout_seconds)

    async def connect(self, websocket: WebSocket, *, already_accepted: bool = False) -> None:
        if not already_accepted:
            await websocket.accept()
        self._connections.add(websocket)
        logger.debug("WebSocket client connected (total=%d)", len(self._connections))

    def disconnect(self, websocket: WebSocket) -> None:
        self._connections.discard(websocket)
        logger.debug("WebSocket client disconnected (total=%d)", len(self._connections))

    def record_activity(self, event_type: str, message: str, device_id: str | None = None, details: Dict[str, Any] | None = None) -> Dict[str, Any]:
        entry = {
            "id": f"{datetime.now(timezone.utc).timestamp():.6f}-{len(self._activity_log)}",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event_type": event_type,
            "device_id": device_id,
            "message": message,
            "details": details or {},
        }
        self._activity_log.appendleft(entry)
        return entry

    def get_recent_activity(self, limit: int = 100) -> List[Dict[str, Any]]:
        return list(self._activity_log)[:limit]

    async def broadcast(self, event: str, data: Any) -> None:
        if not self._connections:
            return
        message = {
            "event": event,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": data,
        }
        conns = list(self._connections)
        results = await asyncio.gather(
            *(asyncio.wait_for(ws.send_json(message), timeout=self._send_timeout_seconds) for ws in conns),
            return_exceptions=True,
        )
        for ws, outcome in zip(conns, results):
            if isinstance(outcome, Exception):
                self._connections.discard(ws)

    async def emit_activity(
        self,
        event_type: str,
        message: str,
        device_id: str | None = None,
        details: Dict[str, Any] | None = None,
    ) -> None:
        entry = self.record_activity(event_type, message, device_id=device_id, details=details)
        await self.broadcast("activity", entry)
