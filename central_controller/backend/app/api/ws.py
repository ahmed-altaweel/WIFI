"""Authenticated WebSocket endpoint for real-time frontend telemetry."""

from __future__ import annotations

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect, status

from app.core.security import decode_access_token

router = APIRouter(tags=["websocket"])


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket, token: str = Query(default="")):
    container = websocket.app.state.container
    if not token:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    try:
        claims = decode_access_token(
            token,
            secret=container.settings.jwt_secret,
            algorithm=container.settings.jwt_algorithm,
        )
        username = claims.get("sub")
        if not username:
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
            return
    except Exception:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    ws_manager = container.ws_manager
    await ws_manager.connect(websocket)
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
