"""Authenticated WebSocket endpoint for real-time frontend telemetry."""

from __future__ import annotations

import asyncio
import json
from typing import Optional

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect, status

from app.core.security import decode_access_token

router = APIRouter(tags=["websocket"])


def _authenticate_ws_token(container, token: str) -> Optional[str]:
    if not token:
        return None
    claims = decode_access_token(
        token,
        secret=container.settings.jwt_secret,
        algorithm=container.settings.jwt_algorithm,
    )
    username = claims.get("sub")
    if not username:
        return None
    with container.db_manager.session() as db:
        user = container.user_repo.get_by_username(db, username)
        if not user or not user.is_active:
            return None
    return username


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket, token: str = Query(default="")):
    container = websocket.app.state.container
    already_accepted = False
    username: Optional[str] = None

    if token:
        try:
            username = _authenticate_ws_token(container, token)
        except Exception:
            username = None
        if not username:
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
            return
    else:
        await websocket.accept()
        already_accepted = True
        try:
            raw_auth = await asyncio.wait_for(websocket.receive_text(), timeout=5.0)
            auth_msg = json.loads(raw_auth)
            if not isinstance(auth_msg, dict) or auth_msg.get("type") != "auth":
                raise ValueError("Invalid WebSocket auth frame")
            frame_token = auth_msg.get("token")
            if not isinstance(frame_token, str) or not frame_token.strip():
                raise ValueError("Missing WebSocket auth token")
            username = _authenticate_ws_token(container, frame_token.strip())
        except Exception:
            username = None
        if not username:
            try:
                await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
            except Exception:
                pass
            return

    ws_manager = container.ws_manager
    await ws_manager.connect(websocket, already_accepted=already_accepted)
    try:
        # Send initial snapshot upon connect
        await websocket.send_json(
            {
                "event": "snapshot",
                "data": {
                    "devices": [d.model_dump(mode="json") for d in container.device_manager.list_devices()],
                    "activity": ws_manager.get_recent_activity(limit=50),
                    "mqtt_connected": container.mqtt_client.is_connected,
                },
            }
        )
        while True:
            msg = await websocket.receive_text()
            if msg == "ping":
                await websocket.send_json({"event": "pong"})
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
    except Exception:
        ws_manager.disconnect(websocket)
