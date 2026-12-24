"""MQTT communication client for the Receiver Agent with LWT, auto-reconnect, and strict device topic isolation."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional

import paho.mqtt.client as mqtt

from agent.config import AgentConfig

logger = logging.getLogger("vtw.agent.mqtt")

CommandCallback = Callable[[Dict[str, Any]], None]
ConnectCallback = Callable[[], None]


class CommunicationClient:
    """Manages MQTT connection strictly scoped to this device's own vtw/devices/{device_id}/ topics."""

    def __init__(
        self,
        config: AgentConfig,
        on_command: CommandCallback,
        on_connected: Optional[ConnectCallback] = None,
    ):
        self.config = config
        self.on_command = on_command
        self.on_connected = on_connected
        self._connected = False
        self._stopping = False
        self._last_error: Optional[str] = None
        self._last_connected_at: Optional[datetime] = None
        self._has_connected_once = False
        self._reconnect_count = 0
        self._client = self._build_client()

    @property
    def topic_prefix(self) -> str:
        return f"vtw/devices/{self.config.device_id}"

    @property
    def is_connected(self) -> bool:
        return self._connected

    @property
    def last_error(self) -> Optional[str]:
        return self._last_error

    @property
    def last_connected_at(self) -> Optional[datetime]:
        return self._last_connected_at

    @property
    def reconnect_count(self) -> int:
        return self._reconnect_count

    def _build_client(self) -> mqtt.Client:
        if hasattr(mqtt, "CallbackAPIVersion"):
            client = mqtt.Client(
                callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                client_id=self.config.device_id,
                clean_session=True,
            )
        else:
            client = mqtt.Client(client_id=self.config.device_id, clean_session=True)

        client.username_pw_set(self.config.mqtt_username, self.config.mqtt_password)
        client.will_set(
            f"{self.topic_prefix}/status",
            payload=json.dumps({"status": "Disconnected", "reason": "Unexpected disconnect (LWT)"}),
            qos=1,
            retain=False,
        )
        client.reconnect_delay_set(min_delay=1, max_delay=15)
        client.on_connect = self._handle_connect
        client.on_disconnect = self._handle_disconnect
        client.on_message = self._handle_message
        return client

    def start(self) -> None:
        self._stopping = False
        self._last_error = None
        try:
            self._client.connect_async(self.config.mqtt_host, self.config.mqtt_port, keepalive=15)
        except Exception as exc:
            self._last_error = str(exc)
            raise
        self._client.loop_start()

    def stop(self) -> None:
        self._stopping = True
        try:
            if self._connected:
                topic = f"{self.topic_prefix}/status"
                info = self._client.publish(
                    topic,
                    json.dumps({"status": "Disconnected", "reason": "Agent shutdown"}),
                    qos=1,
                    retain=False,
                )
                try:
                    info.wait_for_publish(timeout=1.0)
                except Exception:
                    pass
            self._client.disconnect()
            self._client.loop_stop()
        except Exception:
            pass
        self._connected = False

    def publish(self, channel: str, payload: Dict[str, Any], qos: int = 1) -> bool:
        topic = f"{self.topic_prefix}/{channel}"
        try:
            info = self._client.publish(topic, json.dumps(payload), qos=qos, retain=False)
            return info.rc == mqtt.MQTT_ERR_SUCCESS
        except Exception as exc:
            logger.debug("Failed publishing to %s: %s", topic, exc)
            return False

    def _handle_connect(self, client: mqtt.Client, _userdata: Any, _flags: Any, reason_code: Any, _props: Any = None) -> None:
        rc_val = getattr(reason_code, "value", reason_code)
        if rc_val == 0:
            self._connected = True
            self._last_error = None
            self._last_connected_at = datetime.now(timezone.utc)
            if self._has_connected_once:
                self._reconnect_count += 1
            self._has_connected_once = True
            cmd_topic = f"{self.topic_prefix}/command"
            client.subscribe(cmd_topic, qos=1)
            logger.info("Connected to MQTT broker %s:%s, subscribed to %s", self.config.mqtt_host, self.config.mqtt_port, cmd_topic)
            if self.on_connected:
                self.on_connected()
        else:
            self._connected = False
            reason_text = str(reason_code)
            if rc_val in (4, 5, 134, 135) or "authorized" in reason_text.lower() or "password" in reason_text.lower():
                self._last_error = f"فشل مصادقة MQTT ({reason_text}) — تحقق من device_id / device_token"
            else:
                self._last_error = f"رفض وسيط MQTT الاتصال ({reason_text})"
            logger.error("MQTT connection refused (rc=%s)", reason_code)

    def _handle_disconnect(self, _client: mqtt.Client, _userdata: Any, *args: Any) -> None:
        self._connected = False
        if not self._stopping:
            reason = args[1] if len(args) > 1 else (args[0] if args else "")
            if reason:
                self._last_error = f"انقطع اتصال MQTT ({reason})"
        logger.warning("Disconnected from MQTT broker (%s)", args)

    def _handle_message(self, _client: mqtt.Client, _userdata: Any, msg: mqtt.MQTTMessage) -> None:
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except Exception as exc:
            logger.warning("Malformed command payload: %s", exc)
            return
        try:
            self.on_command(payload)
        except Exception as exc:
            logger.exception("Error handling command: %s", exc)
