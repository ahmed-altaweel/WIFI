"""
Standalone Async MQTT 3.1.1 Broker with Authentication, Topic ACLs, QoS 1, and LWT.

Used as a zero-dependency local MQTT broker on Windows/Linux when Mosquitto is
not installed, or during automated integration testing. Supports dynamic
credential reloading so newly provisioned receiver devices can authenticate
without restarting the broker.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import signal
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger("vtw.mqtt_broker")


# MQTT Control Packet Types
CONNECT = 1
CONNACK = 2
PUBLISH = 3
PUBACK = 4
SUBSCRIBE = 8
SUBACK = 9
UNSUBSCRIBE = 10
UNSUBACK = 11
PINGREQ = 12
PINGRESP = 13
DISCONNECT = 14


def encode_remaining_length(length: int) -> bytes:
    out = bytearray()
    while True:
        encoded = length % 128
        length //= 128
        if length > 0:
            encoded |= 128
        out.append(encoded)
        if length == 0:
            break
    return bytes(out)


async def read_remaining_length(reader: asyncio.StreamReader) -> int:
    multiplier = 1
    value = 0
    for _ in range(4):
        byte_data = await reader.readexactly(1)
        encoded = byte_data[0]
        value += (encoded & 127) * multiplier
        if (encoded & 128) == 0:
            return value
        multiplier *= 128
    raise ValueError("Malformed MQTT remaining length")


def encode_utf8(text: str) -> bytes:
    encoded = text.encode("utf-8")
    return struct.pack("!H", len(encoded)) + encoded


def decode_utf8(buf: bytes, offset: int) -> Tuple[str, int]:
    (length,) = struct.unpack_from("!H", buf, offset)
    offset += 2
    text = buf[offset : offset + length].decode("utf-8")
    return text, offset + length


def topic_matches(pattern: str, topic: str) -> bool:
    """Evaluate MQTT topic filter matching (+ and # wildcards)."""
    p_parts = pattern.split("/")
    t_parts = topic.split("/")
    for i, part in enumerate(p_parts):
        if part == "#":
            return True
        if i >= len(t_parts):
            return False
        if part != "+" and part != t_parts[i]:
            return False
    return len(p_parts) == len(t_parts)


def verify_secret(plain: str, stored: str) -> bool:
    """Verify plaintext secret against either pbkdf2_sha256$salt$hash or plain (dev only)."""
    if stored.startswith("pbkdf2_sha256$"):
        parts = stored.split("$")
        if len(parts) != 3:
            return False
        _, salt, expected_hex = parts
        dk = hashlib.pbkdf2_hmac("sha256", plain.encode("utf-8"), salt.encode("utf-8"), 100_000)
        return hmac.compare_digest(dk.hex(), expected_hex)
    return hmac.compare_digest(plain, stored)


def hash_secret(plain: str, salt: Optional[str] = None) -> str:
    salt = salt or os.urandom(16).hex()
    dk = hashlib.pbkdf2_hmac("sha256", plain.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


@dataclass
class UserRule:
    username: str
    password_hash: str
    role: str = "device"  # "controller" | "device"
    device_id: Optional[str] = None
    publish_allow: List[str] = field(default_factory=list)
    subscribe_allow: List[str] = field(default_factory=list)

    def can_publish(self, topic: str) -> bool:
        if self.role == "controller":
            return True
        for pat in self.publish_allow:
            if topic_matches(pat, topic):
                return True
        return False

    def can_subscribe(self, topic_filter: str) -> bool:
        if self.role == "controller":
            return True
        for pat in self.subscribe_allow:
            if topic_filter == pat or topic_matches(pat, topic_filter):
                return True
        return False


class CredentialStore:
    """Loads and hot-reloads MQTT users and ACLs from a JSON file."""

    def __init__(self, path: Optional[Path] = None, inline_users: Optional[Dict[str, UserRule]] = None):
        self.path = Path(path) if path else None
        self._users: Dict[str, UserRule] = dict(inline_users or {})
        self._last_mtime: float = -1.0
        if self.path and self.path.exists():
            self.reload()

    def reload(self) -> None:
        if not self.path or not self.path.exists():
            return
        try:
            mtime = self.path.stat().st_mtime
            if mtime == self._last_mtime:
                return
            data = json.loads(self.path.read_text(encoding="utf-8"))
            users: Dict[str, UserRule] = {}
            for entry in data.get("users", []):
                uname = entry["username"]
                role = entry.get("role", "device")
                dev_id = entry.get("device_id")
                pub = entry.get("publish_allow")
                sub = entry.get("subscribe_allow")
                if role == "device" and dev_id and pub is None:
                    pub = [
                        f"vtw/devices/{dev_id}/register",
                        f"vtw/devices/{dev_id}/heartbeat",
                        f"vtw/devices/{dev_id}/status",
                        f"vtw/devices/{dev_id}/scan_results",
                        f"vtw/devices/{dev_id}/ack",
                        f"vtw/devices/{dev_id}/events",
                    ]
                if role == "device" and dev_id and sub is None:
                    sub = [f"vtw/devices/{dev_id}/command"]
                users[uname] = UserRule(
                    username=uname,
                    password_hash=entry["password_hash"],
                    role=role,
                    device_id=dev_id,
                    publish_allow=pub or [],
                    subscribe_allow=sub or [],
                )
            self._users = users
            self._last_mtime = mtime
            logger.debug("Loaded %d MQTT credential entries", len(users))
        except Exception as exc:
            logger.error("Failed reloading MQTT credentials: %s", exc)

    def authenticate(self, username: Optional[str], password: Optional[str]) -> Optional[UserRule]:
        self.reload()
        if not username or password is None:
            return None
        rule = self._users.get(username)
        if not rule:
            return None
        if verify_secret(password, rule.password_hash):
            return rule
        return None

    def upsert_user(self, rule: UserRule) -> None:
        self._users[rule.username] = rule


@dataclass
class ClientSession:
    client_id: str
    writer: asyncio.StreamWriter
    rule: UserRule
    subscriptions: Dict[str, int] = field(default_factory=dict)
    will_topic: Optional[str] = None
    will_payload: Optional[bytes] = None
    will_qos: int = 0
    will_retain: bool = False
    clean_disconnect: bool = False
    write_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class AsyncMQTTBroker:
    """Lightweight asyncio MQTT 3.1.1 broker with auth, ACL, QoS 1, retained messages, and LWT."""

    def __init__(self, host: str = "0.0.0.0", port: int = 1883, store: Optional[CredentialStore] = None):
        self.host = host
        self.port = port
        self.store = store or CredentialStore()
        self._clients: Dict[str, ClientSession] = {}
        self._retained: Dict[str, Tuple[bytes, int]] = {}
        self._server: Optional[asyncio.AbstractServer] = None
        self._packet_id_counter = 1

    def _next_packet_id(self) -> int:
        pid = self._packet_id_counter
        self._packet_id_counter = (self._packet_id_counter % 65535) + 1
        return pid

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._handle_client, self.host, self.port)
        addrs = ", ".join(str(sock.getsockname()) for sock in (self._server.sockets or []))
        logger.info("VTW MQTT Broker listening on %s", addrs)

    async def stop(self) -> None:
        if self._server:
            self._server.close()
            await self._server.wait_closed()
        for session in list(self._clients.values()):
            try:
                session.writer.close()
            except Exception:
                pass
        self._clients.clear()

    async def _send_packet(self, session: ClientSession, header_byte: int, payload: bytes) -> None:
        async with session.write_lock:
            pkt = bytes([header_byte]) + encode_remaining_length(len(payload)) + payload
            session.writer.write(pkt)
            await session.writer.drain()

    async def _send_connack(self, writer: asyncio.StreamWriter, return_code: int) -> None:
        writer.write(bytes([CONNACK << 4, 2, 0, return_code]))
        await writer.drain()

    async def _publish_to_subscribers(self, topic: str, payload: bytes, qos: int, retain: bool) -> None:
        if retain:
            if payload:
                self._retained[topic] = (payload, qos)
            else:
                self._retained.pop(topic, None)

        for cid, target in list(self._clients.items()):
            matched_qos: Optional[int] = None
            for sub_filter, sub_qos in list(target.subscriptions.items()):
                if topic_matches(sub_filter, topic):
                    eff = min(qos, sub_qos)
                    matched_qos = eff if matched_qos is None else max(matched_qos, eff)
            if matched_qos is not None:
                try:
                    await self._deliver_publish(target, topic, payload, matched_qos, retain=False)
                except Exception:
                    pass

    async def _deliver_publish(
        self, target: ClientSession, topic: str, payload: bytes, qos: int, retain: bool = False
    ) -> None:
        flags = (qos & 0x03) << 1
        if retain:
            flags |= 0x01
        header = (PUBLISH << 4) | flags
        var_header = encode_utf8(topic)
        if qos > 0:
            var_header += struct.pack("!H", self._next_packet_id())
        await self._send_packet(target, header, var_header + payload)

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        session: Optional[ClientSession] = None
        peer = writer.get_extra_info("peername")
        try:
            # First packet must be CONNECT
            first = await asyncio.wait_for(reader.readexactly(1), timeout=15.0)
            pkt_type = first[0] >> 4
            if pkt_type != CONNECT:
                writer.close()
                return
            rem_len = await read_remaining_length(reader)
            body = await reader.readexactly(rem_len)
            offset = 0
            proto_name, offset = decode_utf8(body, offset)
            if proto_name not in ("MQTT", "MQIsdp"):
                await self._send_connack(writer, 1)
                writer.close()
                return
            _proto_level = body[offset]
            connect_flags = body[offset + 1]
            _keepalive = struct.unpack_from("!H", body, offset + 2)[0]
            offset += 4

            will_flag = bool(connect_flags & 0x04)
            will_qos = (connect_flags >> 3) & 0x03
            will_retain = bool(connect_flags & 0x20)
            password_flag = bool(connect_flags & 0x40)
            username_flag = bool(connect_flags & 0x80)

            client_id, offset = decode_utf8(body, offset)
            if not client_id:
                client_id = f"anon-{id(writer)}"

            will_topic = None
            will_payload = None
            if will_flag:
                will_topic, offset = decode_utf8(body, offset)
                will_msg_len = struct.unpack_from("!H", body, offset)[0]
                offset += 2
                will_payload = body[offset : offset + will_msg_len]
                offset += will_msg_len

            username = None
            password = None
            if username_flag:
                username, offset = decode_utf8(body, offset)
            if password_flag:
                pw_len = struct.unpack_from("!H", body, offset)[0]
                offset += 2
                password = body[offset : offset + pw_len].decode("utf-8", errors="replace")
                offset += pw_len

            rule = self.store.authenticate(username, password)
            if rule is None:
                logger.warning("MQTT auth failed from %s (user=%s, client=%s)", peer, username, client_id)
                await self._send_connack(writer, 5)  # Not authorized
                writer.close()
                return

            # Enforce that a device user cannot impersonate another device's client session or LWT
            if will_flag and will_topic and not rule.can_publish(will_topic):
                logger.warning("MQTT LWT ACL denied for %s on %s", username, will_topic)
                await self._send_connack(writer, 5)
                writer.close()
                return

            # Kick previous session with same client_id
            old = self._clients.pop(client_id, None)
            if old:
                old.clean_disconnect = True
                try:
                    old.writer.close()
                except Exception:
                    pass

            session = ClientSession(
                client_id=client_id,
                writer=writer,
                rule=rule,
                will_topic=will_topic if will_flag else None,
                will_payload=will_payload if will_flag else None,
                will_qos=will_qos,
                will_retain=will_retain,
            )
            self._clients[client_id] = session
            await self._send_connack(writer, 0)
            logger.info("MQTT client connected: %s (user=%s, role=%s)", client_id, username, rule.role)

            # Packet loop
            while True:
                hdr_bytes = await reader.read(1)
                if not hdr_bytes:
                    break
                hdr = hdr_bytes[0]
                ptype = hdr >> 4
                pflags = hdr & 0x0F
                plen = await read_remaining_length(reader)
                pdata = await reader.readexactly(plen) if plen > 0 else b""

                if ptype == PUBLISH:
                    qos = (pflags >> 1) & 0x03
                    retain = bool(pflags & 0x01)
                    pos = 0
                    topic, pos = decode_utf8(pdata, pos)
                    pkt_id = None
                    if qos > 0:
                        pkt_id = struct.unpack_from("!H", pdata, pos)[0]
                        pos += 2
                    payload = pdata[pos:]

                    if not session.rule.can_publish(topic):
                        logger.warning(
                            "ACL publish denied: user=%s topic=%s", session.rule.username, topic
                        )
                        if qos == 1 and pkt_id is not None:
                            await self._send_packet(session, PUBACK << 4, struct.pack("!H", pkt_id))
                        continue

                    if qos == 1 and pkt_id is not None:
                        await self._send_packet(session, PUBACK << 4, struct.pack("!H", pkt_id))

                    await self._publish_to_subscribers(topic, payload, qos, retain)

                elif ptype == SUBSCRIBE:
                    pkt_id = struct.unpack_from("!H", pdata, 0)[0]
                    pos = 2
                    return_codes = bytearray()
                    allowed_filters: List[Tuple[str, int]] = []
                    while pos < len(pdata):
                        tfilter, pos = decode_utf8(pdata, pos)
                        req_qos = pdata[pos] & 0x03
                        pos += 1
                        if session.rule.can_subscribe(tfilter):
                            session.subscriptions[tfilter] = req_qos
                            return_codes.append(min(req_qos, 1))
                            allowed_filters.append((tfilter, req_qos))
                        else:
                            logger.warning(
                                "ACL subscribe denied: user=%s filter=%s", session.rule.username, tfilter
                            )
                            return_codes.append(0x80)  # Failure
                    await self._send_packet(
                        session, SUBACK << 4, struct.pack("!H", pkt_id) + bytes(return_codes)
                    )
                    # Deliver retained messages for allowed filters
                    for tfilter, req_qos in allowed_filters:
                        for r_topic, (r_payload, r_qos) in list(self._retained.items()):
                            if topic_matches(tfilter, r_topic):
                                await self._deliver_publish(
                                    session, r_topic, r_payload, min(req_qos, r_qos), retain=True
                                )

                elif ptype == UNSUBSCRIBE:
                    pkt_id = struct.unpack_from("!H", pdata, 0)[0]
                    pos = 2
                    while pos < len(pdata):
                        tfilter, pos = decode_utf8(pdata, pos)
                        session.subscriptions.pop(tfilter, None)
                    await self._send_packet(session, UNSUBACK << 4, struct.pack("!H", pkt_id))

                elif ptype == PINGREQ:
                    await self._send_packet(session, PINGRESP << 4, b"")

                elif ptype == DISCONNECT:
                    session.clean_disconnect = True
                    break

                elif ptype == PUBACK:
                    pass

        except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionResetError, OSError):
            pass
        except Exception as exc:
            logger.exception("MQTT client error (%s): %s", peer, exc)
        finally:
            if session is not None:
                if self._clients.get(session.client_id) is session:
                    self._clients.pop(session.client_id, None)
                if not session.clean_disconnect and session.will_topic and session.will_payload is not None:
                    try:
                        await self._publish_to_subscribers(
                            session.will_topic, session.will_payload, session.will_qos, session.will_retain
                        )
                    except Exception:
                        pass
            try:
                writer.close()
            except Exception:
                pass


async def run_broker_forever(host: str, port: int, credentials_path: Path) -> None:
    store = CredentialStore(credentials_path)
    broker = AsyncMQTTBroker(host=host, port=port, store=store)
    await broker.start()
    stop_event = asyncio.Event()

    def _stop(*_: Any) -> None:
        stop_event.set()

    if sys.platform != "win32":
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, _stop)

    try:
        await stop_event.wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        await broker.stop()


def main() -> None:
    logging.basicConfig(
        level=os.getenv("VTW_LOG_LEVEL", "INFO"),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    host = os.getenv("VTW_MQTT_HOST", "0.0.0.0")
    port = int(os.getenv("VTW_MQTT_PORT", "1883"))
    cred_file = Path(os.getenv("VTW_MQTT_CREDENTIALS_FILE", "data/mqtt_credentials.json"))
    if not cred_file.exists():
        cred_file.parent.mkdir(parents=True, exist_ok=True)
        ctrl_user = os.getenv("VTW_MQTT_CONTROLLER_USER", "vtw_controller")
        ctrl_pass = os.getenv("VTW_MQTT_CONTROLLER_PASS", "")
        if not ctrl_pass:
            logger.error(
                "No credentials file at %s and VTW_MQTT_CONTROLLER_PASS not set. "
                "Generate credentials or start the controller backend first.",
                cred_file,
            )
            sys.exit(1)
        cred_file.write_text(
            json.dumps(
                {
                    "users": [
                        {
                            "username": ctrl_user,
                            "password_hash": hash_secret(ctrl_pass),
                            "role": "controller",
                        }
                    ]
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    try:
        asyncio.run(run_broker_forever(host, port, cred_file))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
