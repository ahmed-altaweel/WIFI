"""Device provisioning, authentication, discovery, heartbeat monitoring, and lifecycle service."""

from __future__ import annotations

import ipaddress
import json
import logging
import socket
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from app.core.config import Settings
from app.core.security import generate_device_token, hash_password, verify_password
from app.database.connection import DatabaseManager
from app.database.models_orm import DeviceORM
from app.database.repositories.device_repo import DeviceRepository
from app.models.device import DeviceProvisionResponse, DeviceResponse
from app.services.websocket_manager import WebSocketManager

logger = logging.getLogger("vtw.controller.devices")


def is_loopback_or_unspecified(host: Optional[str]) -> bool:
    cleaned = (host or "").strip().strip("[]").lower()
    if cleaned in ("", "localhost", "127.0.0.1", "::1", "0.0.0.0", "::"):
        return True
    try:
        addr = ipaddress.ip_address(cleaned)
        return addr.is_loopback or addr.is_unspecified
    except ValueError:
        return False


def is_valid_lan_ip(ip_str: Optional[str]) -> bool:
    cleaned = (ip_str or "").strip().strip("[]")
    if not cleaned:
        return False
    try:
        addr = ipaddress.ip_address(cleaned)
    except ValueError:
        return False
    if addr.version != 4:
        return False
    return not (
        addr.is_loopback
        or addr.is_unspecified
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
    )


def detect_lan_ip() -> Optional[str]:
    """Detect a validated non-loopback IPv4 LAN address without relying on external traffic."""
    for target in ("192.0.2.1", "8.8.8.8"):
        sock: Optional[socket.socket] = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.connect((target, 80))
            candidate = sock.getsockname()[0]
            if is_valid_lan_ip(candidate):
                return candidate
        except OSError:
            pass
        finally:
            if sock is not None:
                sock.close()

    try:
        infos = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
        candidates = [info[4][0] for info in infos if is_valid_lan_ip(info[4][0])]
        private_first = sorted(
            candidates,
            key=lambda ip: (not ipaddress.ip_address(ip).is_private, ip),
        )
        if private_first:
            return private_first[0]
    except OSError:
        pass
    return None


def _host_binds_externally(bind_host: Optional[str]) -> bool:
    cleaned = (bind_host or "").strip().strip("[]").lower()
    return cleaned in ("", "0.0.0.0", "::") or not is_loopback_or_unspecified(cleaned)


def _replace_url_host(url: str, new_host: str, fallback_port: int) -> str:
    parsed = urlsplit(url)
    scheme = parsed.scheme or "http"
    port = parsed.port if parsed.port is not None else fallback_port
    host_part = f"[{new_host}]" if ":" in new_host and not new_host.startswith("[") else new_host
    if parsed.port is None and ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        return f"{scheme}://{host_part}"
    return f"{scheme}://{host_part}:{port}"


class DeviceManager:
    def __init__(self, db_manager: DatabaseManager, settings: Settings, ws_manager: WebSocketManager):
        self.db_manager = db_manager
        self.settings = settings
        self.ws_manager = ws_manager
        self.repo = DeviceRepository()
        self._ensure_controller_mqtt_credentials()

    def _ensure_controller_mqtt_credentials(self) -> None:
        cred_path = self.settings.mqtt_credentials_file
        cred_path.parent.mkdir(parents=True, exist_ok=True)
        data: Dict[str, Any] = {"users": []}
        if cred_path.exists():
            try:
                data = json.loads(cred_path.read_text(encoding="utf-8"))
            except Exception:
                data = {"users": []}
        users = [u for u in data.get("users", []) if u.get("username") != self.settings.mqtt_username]
        users.insert(
            0,
            {
                "username": self.settings.mqtt_username,
                "password_hash": hash_password(self.settings.mqtt_password),
                "role": "controller",
            },
        )
        data["users"] = users
        cred_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def _sync_device_mqtt_credential(self, device_id: str, mqtt_username: str, secret: str) -> None:
        cred_path = self.settings.mqtt_credentials_file
        cred_path.parent.mkdir(parents=True, exist_ok=True)
        data: Dict[str, Any] = {"users": []}
        if cred_path.exists():
            try:
                data = json.loads(cred_path.read_text(encoding="utf-8"))
            except Exception:
                data = {"users": []}
        users = [u for u in data.get("users", []) if u.get("username") != mqtt_username]
        users.append(
            {
                "username": mqtt_username,
                "password_hash": hash_password(secret),
                "role": "device",
                "device_id": device_id,
            }
        )
        data["users"] = users
        cred_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def _remove_device_mqtt_credential(self, mqtt_username: str) -> None:
        cred_path = self.settings.mqtt_credentials_file
        if not cred_path.exists():
            return
        try:
            data = json.loads(cred_path.read_text(encoding="utf-8"))
            data["users"] = [u for u in data.get("users", []) if u.get("username") != mqtt_username]
            cred_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception as exc:
            logger.warning("Failed removing MQTT credential for %s: %s", mqtt_username, exc)

    @staticmethod
    def _to_response(dev: DeviceORM) -> DeviceResponse:
        try:
            metrics = json.loads(dev.metrics_json or "{}")
        except Exception:
            metrics = {}
        return DeviceResponse(
            device_id=dev.device_id,
            hostname=dev.hostname,
            ip_address=dev.ip_address,
            os_info=dev.os_info,
            adapter_info=dev.adapter_info,
            mac_address=dev.mac_address,
            agent_version=dev.agent_version,
            enabled=dev.enabled,
            online=dev.online,
            status=dev.status,
            recording_status=dev.recording_status,
            last_heartbeat=dev.last_heartbeat,
            last_scan_at=dev.last_scan_at,
            last_error=dev.last_error,
            metrics=metrics,
            created_at=dev.created_at,
            updated_at=dev.updated_at,
        )

    def list_devices(self) -> List[DeviceResponse]:
        with self.db_manager.session() as db:
            return [self._to_response(d) for d in self.repo.list_all(db)]

    def get_device(self, device_id: str) -> Optional[DeviceResponse]:
        with self.db_manager.session() as db:
            d = self.repo.get(db, device_id)
            return self._to_response(d) if d else None

    def _resolve_advertised_endpoints(self, controller_url: str) -> tuple[str, str, List[str]]:
        warnings: List[str] = []
        raw_url = (controller_url or f"http://127.0.0.1:{self.settings.port}").strip().rstrip("/")
        parsed_req = urlsplit(raw_url)
        req_host = parsed_req.hostname or ""

        lan_ip_resolved = False
        cached_lan_ip: Optional[str] = None

        def _get_lan_ip() -> Optional[str]:
            nonlocal lan_ip_resolved, cached_lan_ip
            if not lan_ip_resolved:
                cached_lan_ip = detect_lan_ip()
                lan_ip_resolved = True
            return cached_lan_ip

        # 1. Resolve advertised controller_url
        if self.settings.advertised_url:
            final_controller_url = self.settings.advertised_url
        elif self.settings.advertised_host:
            final_controller_url = _replace_url_host(raw_url, self.settings.advertised_host, self.settings.port)
        elif is_loopback_or_unspecified(req_host):
            if _host_binds_externally(self.settings.host):
                lan_ip = _get_lan_ip()
                if lan_ip:
                    final_controller_url = _replace_url_host(raw_url, lan_ip, self.settings.port)
                    warnings.append(
                        f"Provisioning request used loopback host '{req_host}'; auto-detected LAN IP '{lan_ip}' "
                        "for controller_url. Set VTW_ADVERTISED_URL for explicit configuration."
                    )
                else:
                    final_controller_url = raw_url
                    warnings.append(
                        "Provisioning controller_url uses a loopback address because no LAN IP was detected and "
                        "VTW_ADVERTISED_URL is unset; remote receivers will not reach it."
                    )
            else:
                final_controller_url = raw_url
                warnings.append(
                    "Provisioning controller_url uses a loopback address because VTW_HOST is bound to loopback "
                    "and VTW_ADVERTISED_URL is unset."
                )
        else:
            final_controller_url = raw_url

        # 2. Resolve advertised mqtt_host (while keeping self.settings.mqtt_host untouched for controller's own client)
        if self.settings.advertised_host:
            final_mqtt_host = self.settings.advertised_host
        elif not is_loopback_or_unspecified(self.settings.mqtt_host):
            final_mqtt_host = self.settings.mqtt_host
        else:
            resolved_http_host = urlsplit(final_controller_url).hostname or ""
            if (
                resolved_http_host
                and not is_loopback_or_unspecified(resolved_http_host)
                and resolved_http_host != "testserver"
                and _host_binds_externally(self.settings.mqtt_bind_host)
            ):
                final_mqtt_host = resolved_http_host
                if not self.settings.advertised_url:
                    warnings.append(
                        f"VTW_MQTT_HOST is loopback; inferred '{resolved_http_host}' for provisioned mqtt_host. "
                        "Set VTW_ADVERTISED_HOST explicitly."
                    )
            elif _host_binds_externally(self.settings.mqtt_bind_host):
                lan_ip = _get_lan_ip()
                if lan_ip:
                    final_mqtt_host = lan_ip
                    warnings.append(
                        f"VTW_MQTT_HOST is loopback; auto-detected LAN IP '{lan_ip}' for provisioned mqtt_host. "
                        "Set VTW_ADVERTISED_HOST explicitly."
                    )
                else:
                    final_mqtt_host = self.settings.mqtt_host
                    warnings.append(
                        "Provisioned mqtt_host uses a loopback address because VTW_MQTT_HOST is loopback, "
                        "no LAN IP was detected, and VTW_ADVERTISED_HOST is unset."
                    )
            else:
                final_mqtt_host = self.settings.mqtt_host
                warnings.append(
                    "Provisioned mqtt_host uses a loopback address because MQTT broker is bound to loopback "
                    "and VTW_ADVERTISED_HOST is unset."
                )

        if self.settings.advertised_host and is_loopback_or_unspecified(final_mqtt_host):
            warnings.append("VTW_ADVERTISED_HOST resolves to a loopback/unspecified address.")
        if self.settings.advertised_url and is_loopback_or_unspecified(urlsplit(final_controller_url).hostname):
            warnings.append("VTW_ADVERTISED_URL points to a loopback/unspecified address.")

        return final_controller_url, final_mqtt_host, warnings

    def provision_device(self, device_id: str, controller_url: str = "") -> DeviceProvisionResponse:
        token = generate_device_token()
        mqtt_username = f"device_{device_id}"
        token_hash = hash_password(token)
        with self.db_manager.session() as db:
            existing = self.repo.get(db, device_id)
            if existing:
                existing.token_hash = token_hash
                existing.mqtt_username = mqtt_username
                db.flush()
            else:
                self.repo.create(db, device_id=device_id, token_hash=token_hash, mqtt_username=mqtt_username)
        self._sync_device_mqtt_credential(device_id, mqtt_username, token)

        resolved_url, resolved_mqtt_host, warnings = self._resolve_advertised_endpoints(controller_url)
        for warning in warnings:
            logger.warning("Device '%s' provisioning warning: %s", device_id, warning)

        return DeviceProvisionResponse(
            device_id=device_id,
            mqtt_username=mqtt_username,
            device_token=token,
            mqtt_password=token,
            mqtt_host=resolved_mqtt_host,
            mqtt_port=self.settings.mqtt_port,
            controller_url=resolved_url,
            warnings=warnings,
        )

    def verify_device_token(self, device_id: str, token: str) -> bool:
        with self.db_manager.session() as db:
            dev = self.repo.get(db, device_id)
            if not dev:
                return False
            return verify_password(token, dev.token_hash)

    async def handle_registration(self, device_id: str, payload: Dict[str, Any]) -> Optional[DeviceResponse]:
        with self.db_manager.session() as db:
            dev = self.repo.upsert_registration(
                db,
                device_id=device_id,
                hostname=payload.get("hostname"),
                ip_address=payload.get("ip_address"),
                os_info=payload.get("os_info"),
                adapter_info=payload.get("adapter_info"),
                mac_address=payload.get("mac_address"),
                agent_version=payload.get("agent_version"),
            )
            if not dev:
                logger.warning("Ignored registration from unprovisioned device_id=%s", device_id)
                return None
            resp = self._to_response(dev)
        await self.ws_manager.broadcast("device_updated", resp.model_dump(mode="json"))
        await self.ws_manager.emit_activity(
            "device_connected",
            f"Receiver '{device_id}' ({resp.hostname or 'unknown host'}) registered and connected.",
            device_id=device_id,
            details={"ip_address": resp.ip_address, "adapter": resp.adapter_info},
        )
        return resp

    async def handle_heartbeat(self, device_id: str, payload: Dict[str, Any]) -> Optional[DeviceResponse]:
        was_offline = False
        with self.db_manager.session() as db:
            prev = self.repo.get(db, device_id)
            if not prev:
                return None
            was_offline = not prev.online
            dev = self.repo.update_heartbeat(
                db,
                device_id=device_id,
                status=payload.get("status", "Idle"),
                recording_status=payload.get("recording_status", "Idle"),
                metrics=payload.get("metrics", {}),
                last_error=payload.get("last_error"),
            )
            resp = self._to_response(dev) if dev else None
        if resp:
            await self.ws_manager.broadcast("device_updated", resp.model_dump(mode="json"))
            if was_offline:
                await self.ws_manager.emit_activity(
                    "device_connected",
                    f"Receiver '{device_id}' is back online.",
                    device_id=device_id,
                )
        return resp

    async def handle_disconnect_event(self, device_id: str, reason: str = "Connection lost") -> None:
        with self.db_manager.session() as db:
            prev = self.repo.get(db, device_id)
            if not prev or not prev.online:
                return
            dev = self.repo.mark_offline(db, device_id, reason=reason)
            resp = self._to_response(dev) if dev else None
        if resp:
            await self.ws_manager.broadcast("device_updated", resp.model_dump(mode="json"))
            await self.ws_manager.emit_activity(
                "device_disconnected",
                f"Receiver '{device_id}' disconnected ({reason}).",
                device_id=device_id,
            )

    async def sweep_stale_heartbeats(self) -> List[str]:
        """Mark devices whose heartbeat exceeded timeout as offline."""
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=self.settings.heartbeat_timeout_seconds)
        expired_ids: List[str] = []
        updated_responses: List[DeviceResponse] = []
        with self.db_manager.session() as db:
            for dev in self.repo.list_all(db):
                if dev.online and dev.last_heartbeat:
                    hb = dev.last_heartbeat
                    if hb.tzinfo is None:
                        hb = hb.replace(tzinfo=timezone.utc)
                    if hb < cutoff:
                        self.repo.mark_offline(db, dev.device_id, reason="Heartbeat timeout")
                        expired_ids.append(dev.device_id)
                        updated_responses.append(self._to_response(dev))
        for resp in updated_responses:
            await self.ws_manager.broadcast("device_updated", resp.model_dump(mode="json"))
            await self.ws_manager.emit_activity(
                "device_disconnected",
                f"Receiver '{resp.device_id}' marked offline (heartbeat timeout).",
                device_id=resp.device_id,
            )
        return expired_ids

    async def set_enabled(self, device_id: str, enabled: bool) -> Optional[DeviceResponse]:
        with self.db_manager.session() as db:
            dev = self.repo.set_enabled(db, device_id, enabled)
            resp = self._to_response(dev) if dev else None
        if resp:
            await self.ws_manager.broadcast("device_updated", resp.model_dump(mode="json"))
        return resp

    async def unregister_device(self, device_id: str) -> bool:
        mqtt_username = None
        with self.db_manager.session() as db:
            dev = self.repo.get(db, device_id)
            if not dev:
                return False
            mqtt_username = dev.mqtt_username
            self.repo.delete(db, device_id)
        if mqtt_username:
            self._remove_device_mqtt_credential(mqtt_username)
        await self.ws_manager.broadcast("device_removed", {"device_id": device_id})
        await self.ws_manager.emit_activity(
            "device_disconnected",
            f"Receiver '{device_id}' was unregistered by administrator.",
            device_id=device_id,
        )
        return True
