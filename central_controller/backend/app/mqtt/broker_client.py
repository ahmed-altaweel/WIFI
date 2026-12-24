"""Thread-safe MQTT client bridging Paho MQTT callbacks into FastAPI's asyncio event loop."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Awaitable, Callable, Dict, Optional

import paho.mqtt.client as mqtt

from app.mqtt.topics import SUBSCRIBE_ALL_DEVICES, device_command_topic

logger = logging.getLogger("vtw.controller.mqtt")

MessageHandler = Callable[[str, Dict[str, Any]], Awaitable[None]]


class ControllerMQTTClient:
    """Manages the Controller's persistent connection to the MQTT broker."""

    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        password: str,
        client_id: str = "vtw-central-controller",
    ):
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.client_id = client_id
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._on_message: Optional[MessageHandler] = None
        self._connected = False
        self._client = self._build_client()

    def _build_client(self) -> mqtt.Client:
        if hasattr(mqtt, "CallbackAPIVersion"):
            client = mqtt.Client(
                callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                client_id=self.client_id,
                clean_session=True,
            )
        else:
            client = mqtt.Client(client_id=self.client_id, clean_session=True)

        if self.username:
            client.username_pw_set(self.username, self.password)

        client.reconnect_delay_set(min_delay=1, max_delay=15)
        client.on_connect = self._handle_connect
        client.on_disconnect = self._handle_disconnect
        client.on_message = self._handle_message
        return client

    @property
    def is_connected(self) -> bool:
        return self._connected

    def start(self, loop: asyncio.AbstractEventLoop, on_message: MessageHandler) -> None:
        self._loop = loop
        self._on_message = on_message
        try:
            self._client.connect_async(self.host, self.port, keepalive=30)
            self._client.loop_start()
        except Exception as exc:
            logger.error("MQTT initial connect_async failed: %s", exc)

    def stop(self) -> None:
        try:
            self._client.loop_stop()
            self._client.disconnect()
        except Exception:
            pass
        self._connected = False

    def publish_command(self, device_id: str, payload: Dict[str, Any]) -> bool:
        """Publish a command JSON message to a specific device topic (QoS 1)."""
        topic = device_command_topic(device_id)
        data = json.dumps(payload)
        if not self._connected:
            logger.warning("Cannot publish command to %s: MQTT not connected", device_id)
            return False
        info = self._client.publish(topic, data, qos=1, retain=False)
        return info.rc == mqtt.MQTT_ERR_SUCCESS

    def _handle_connect(self, client: mqtt.Client, _userdata: Any, _flags: Any, reason_code: Any, _props: Any = None) -> None:
        rc_val = getattr(reason_code, "value", reason_code)
        if rc_val == 0:
            self._connected = True
            client.subscribe(SUBSCRIBE_ALL_DEVICES, qos=1)
            logger.info("Controller MQTT connected to %s:%s", self.host, self.port)
        else:
            self._connected = False
            logger.error("Controller MQTT connection refused (rc=%s)", reason_code)

    def _handle_disconnect(self, _client: mqtt.Client, _userdata: Any, *args: Any) -> None:
        self._connected = False
        logger.warning("Controller MQTT disconnected (%s)", args)

    def _handle_message(self, _client: mqtt.Client, _userdata: Any, msg: mqtt.MQTTMessage) -> None:
        if not self._loop or not self._on_message:
            return
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except Exception as exc:
            logger.warning("Invalid JSON on topic %s: %s", msg.topic, exc)
            return

        asyncio.run_coroutine_threadsafe(self._on_message(msg.topic, payload), self._loop)
