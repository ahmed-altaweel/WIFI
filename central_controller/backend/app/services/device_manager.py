"""Device provisioning, authentication, discovery, heartbeat monitoring, and lifecycle service."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core.config import Settings
from app.core.security import generate_device_token, hash_password, verify_password
from app.database.connection import DatabaseManager
from app.database.models_orm import DeviceORM
from app.database.repositories.device_repo import DeviceRepository
from app.models.device import DeviceProvisionResponse, DeviceResponse
from app.services.websocket_manager import WebSocketManager

logger = logging.getLogger("vtw.controller.devices")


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
        return DeviceProvisionResponse(
            device_id=device_id,
            mqtt_username=mqtt_username,
            device_token=token,
            mqtt_password=token,
            mqtt_host=self.settings.mqtt_host,
            mqtt_port=self.settings.mqtt_port,
            controller_url=controller_url or f"http://localhost:{self.settings.port}",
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
