"""Device provisioning, authentication, discovery, heartbeat monitoring, and lifecycle service."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import os
import socket
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from app.core.config import Settings
from app.core.security import generate_device_token, hash_password, verify_password
from app.database.connection import DatabaseManager
from app.database.models_orm import DeviceORM, ensure_utc
from app.database.repositories.device_repo import DeviceRepository
from app.database.repositories.session_repo import (
    SessionRepository,
    TERMINAL_RECORDING_STATUSES,
)
from app.models.device import DeviceProvisionResponse, DeviceResponse
from app.services.websocket_manager import WebSocketManager

logger = logging.getLogger("vtw.controller.devices")

_CRED_LOCKS_GUARD = threading.Lock()
_CRED_LOCKS: Dict[Path, threading.RLock] = {}


def _get_cred_lock(cred_path: Path) -> threading.RLock:
    resolved = cred_path.resolve()
    with _CRED_LOCKS_GUARD:
        lock = _CRED_LOCKS.get(resolved)
        if lock is None:
            lock = threading.RLock()
            _CRED_LOCKS[resolved] = lock
        return lock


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
    def __init__(
        self,
        db_manager: DatabaseManager,
        settings: Settings,
        ws_manager: WebSocketManager,
        state_lock: Optional[threading.RLock] = None,
    ):
        self.db_manager = db_manager
        self.settings = settings
        self.ws_manager = ws_manager
        self._state_lock = state_lock or threading.RLock()
        self.repo = DeviceRepository()
        self.session_repo = SessionRepository()
        self.comm_manager: Any = None
        self._token_cache_key = os.urandom(32)
        self._token_cache_ttl = 30.0
        self._token_cache_lock = threading.Lock()
        self._token_cache: Dict[str, tuple[bytes, float]] = {}
        self._ensure_controller_mqtt_credentials()

    def set_comm_manager(self, comm_manager: Any) -> None:
        self.comm_manager = comm_manager
        if hasattr(comm_manager, "_state_lock"):
            self._state_lock = comm_manager._state_lock

    @staticmethod
    def _read_mqtt_credentials_locked(cred_path: Path) -> Dict[str, Any]:
        if not cred_path.exists():
            return {"users": []}
        try:
            raw_text = cred_path.read_text(encoding="utf-8")
            data = json.loads(raw_text)
        except Exception as exc:
            logger.error("Corrupt MQTT credentials file '%s'; preserving file: %s", cred_path, exc)
            raise RuntimeError(f"Corrupt MQTT credentials file '{cred_path}': {exc}") from exc
        if not isinstance(data, dict) or not isinstance(data.get("users", []), list):
            logger.error("Corrupt MQTT credentials file '%s'; invalid top-level structure.", cred_path)
            raise RuntimeError(f"Corrupt MQTT credentials file '{cred_path}': invalid schema")
        return {"users": list(data.get("users", [])), **{k: v for k, v in data.items() if k != "users"}}

    @staticmethod
    def _write_mqtt_credentials_atomic_locked(cred_path: Path, data: Dict[str, Any]) -> None:
        cred_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(data, indent=2)
        tmp_path: Optional[Path] = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=cred_path.parent,
                prefix=f".{cred_path.name}.",
                suffix=".tmp",
                delete=False,
            ) as fh:
                tmp_path = Path(fh.name)
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass
            os.replace(tmp_path, cred_path)
        except Exception:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
            raise

    def _ensure_controller_mqtt_credentials(self) -> None:
        cred_path = self.settings.mqtt_credentials_file
        with _get_cred_lock(cred_path):
            data = self._read_mqtt_credentials_locked(cred_path)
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
            self._write_mqtt_credentials_atomic_locked(cred_path, data)

    def _sync_device_mqtt_credential(self, device_id: str, mqtt_username: str, secret: str) -> None:
        cred_path = self.settings.mqtt_credentials_file
        with _get_cred_lock(cred_path):
            data = self._read_mqtt_credentials_locked(cred_path)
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
            self._write_mqtt_credentials_atomic_locked(cred_path, data)

    def _remove_device_mqtt_credential(self, mqtt_username: str) -> None:
        cred_path = self.settings.mqtt_credentials_file
        with _get_cred_lock(cred_path):
            if not cred_path.exists():
                return
            data = self._read_mqtt_credentials_locked(cred_path)
            data["users"] = [u for u in data.get("users", []) if u.get("username") != mqtt_username]
            self._write_mqtt_credentials_atomic_locked(cred_path, data)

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
        self.invalidate_token_cache(device_id)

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

    def invalidate_token_cache(self, device_id: Optional[str] = None) -> None:
        with self._token_cache_lock:
            if device_id is None:
                self._token_cache.clear()
            else:
                self._token_cache.pop(device_id, None)

    def verify_device_token(self, device_id: str, token: str) -> bool:
        probe = hmac.digest(
            self._token_cache_key,
            f"{device_id}\x00{token}".encode("utf-8"),
            "sha256",
        )
        now = time.monotonic()
        with self._token_cache_lock:
            cached = self._token_cache.get(device_id)
            if cached is not None:
                cached_probe, expires_at = cached
                if now < expires_at and hmac.compare_digest(cached_probe, probe):
                    return True
                if now >= expires_at:
                    self._token_cache.pop(device_id, None)

        with self.db_manager.session() as db:
            dev = self.repo.get(db, device_id)
            if not dev:
                return False
            valid = verify_password(token, dev.token_hash)

        if valid:
            with self._token_cache_lock:
                if len(self._token_cache) >= 1024:
                    expired_keys = [k for k, (_, exp) in self._token_cache.items() if exp <= now]
                    for k in expired_keys:
                        self._token_cache.pop(k, None)
                    while len(self._token_cache) >= 1024:
                        self._token_cache.pop(next(iter(self._token_cache)))
                self._token_cache[device_id] = (probe, now + self._token_cache_ttl)
        return valid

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

    def _reconcile_heartbeat_locked(
        self,
        db,
        device_id: str,
        payload: Dict[str, Any],
        was_offline: bool,
        now: datetime,
    ) -> tuple[List[tuple[str, str, Dict[str, Any], Optional[str]]], List[Dict[str, Any]], Dict[str, str]]:
        metrics = payload.get("metrics") or {}
        agent_active_rec_id = payload.get("active_recording_id") or metrics.get("active_recording_id")
        agent_rec_status = str(payload.get("recording_status") or "Idle")

        grace_seconds = max(1, int(getattr(self.settings, "reconcile_grace_seconds", 5)))
        resend_cooldown = max(1.0, min(float(self.settings.command_timeout_seconds), 5.0))

        pending_stops: List[tuple[str, str, Dict[str, Any], Optional[str]]] = []
        rec_broadcasts: List[Dict[str, Any]] = []
        sess_broadcasts: Dict[str, str] = {}

        # 1. If agent reports an active recording, reconcile against server rows and stop intents
        if agent_active_rec_id:
            rec = self.session_repo.get_recording(db, str(agent_active_rec_id))
            intent = self.session_repo.get_stop_intent(db, str(agent_active_rec_id))
            must_stop = (
                intent is not None
                or rec is None
                or rec.device_id != device_id
                or rec.status in TERMINAL_RECORDING_STATUSES
                or rec.status == "Stopping"
            )
            if must_stop:
                target_sid = (
                    intent.session_id
                    if intent
                    else (rec.session_id if rec else (payload.get("active_session_id") or metrics.get("active_session_id")))
                )
                self.session_repo.upsert_stop_intent(
                    db,
                    str(agent_active_rec_id),
                    target_sid or "",
                    device_id,
                    reason="reconcile_active_mismatch",
                )
                intent = self.session_repo.get_stop_intent(db, str(agent_active_rec_id))
                if self.comm_manager is not None:
                    last_disp = ensure_utc(intent.last_dispatched_at) if (intent and intent.last_dispatched_at) else None
                    active_cmd = self.comm_manager.cmd_repo.has_active_stop_command(
                        db, device_id, str(agent_active_rec_id), now
                    )
                    cooldown_ok = last_disp is None or (now - last_disp).total_seconds() >= resend_cooldown
                    if was_offline or (not active_cmd and cooldown_ok):
                        stop_payload = {
                            "session_id": target_sid,
                            "recording_id": str(agent_active_rec_id),
                        }
                        cmd = self.comm_manager.send_command(
                            device_id=device_id,
                            action="stop_recording",
                            payload=stop_payload,
                            session_id=target_sid,
                            db=db,
                            publish=False,
                        )
                        if rec and rec.status == "Stopping":
                            rec.command_id = cmd.command_id
                        if intent:
                            intent.last_dispatched_at = now
                        db.flush()
                        pending_stops.append((cmd.command_id, device_id, stop_payload, target_sid))
            elif rec.status in ("Configuring", "Scheduled") and agent_rec_status == "Recording":
                # Missed recording_started event while disconnected -> promote cleanly
                if self.session_repo.transition_recording_status(
                    db,
                    rec.recording_id,
                    "Recording",
                    started_at=rec.started_at or now,
                    clear_error=True,
                ):
                    rec_broadcasts.append(
                        {
                            "recording_id": rec.recording_id,
                            "session_id": rec.session_id,
                            "device_id": device_id,
                            "status": "Recording",
                        }
                    )
                    sess = self.session_repo.reconcile_session_status(db, rec.session_id)
                    if sess:
                        sess_broadcasts[sess.session_id] = sess.status

        # 2. Clear satisfied stop intents once agent confirms it is no longer recording that recording_id
        for intent in self.session_repo.list_stop_intents_for_device(db, device_id):
            if agent_active_rec_id and intent.recording_id == str(agent_active_rec_id):
                continue
            rec = self.session_repo.get_recording(db, intent.recording_id)
            req_at = ensure_utc(intent.requested_at) or now
            if (
                rec is None
                or rec.status in TERMINAL_RECORDING_STATUSES
                or was_offline
                or (now - req_at).total_seconds() >= grace_seconds
            ):
                if rec and rec.status not in TERMINAL_RECORDING_STATUSES:
                    if self.session_repo.transition_recording_status(
                        db,
                        rec.recording_id,
                        "Stopped",
                        error_message=rec.error_message or "Closed pending stop after reconnect confirmation",
                        stopped_at=now,
                    ):
                        rec_broadcasts.append(
                            {
                                "recording_id": rec.recording_id,
                                "session_id": rec.session_id,
                                "device_id": device_id,
                                "status": "Stopped",
                            }
                        )
                        sess = self.session_repo.reconcile_session_status(db, rec.session_id)
                        if sess:
                            sess_broadcasts[sess.session_id] = sess.status
                self.session_repo.clear_stop_intent(db, intent.recording_id)

        # 3. Close stale active server recording rows when agent is Idle / recording something else after grace period
        for rec in self.session_repo.list_active_recordings_for_device(db, device_id):
            if agent_active_rec_id and rec.recording_id == str(agent_active_rec_id):
                continue
            if not agent_active_rec_id and agent_rec_status not in ("Idle", "Error"):
                continue

            sess = self.session_repo.get_session(db, rec.session_id)
            sched_dt = ensure_utc(sess.scheduled_start_at) if (sess and sess.scheduled_start_at) else None
            if (
                rec.status in ("Scheduled", "Configuring")
                and sched_dt is not None
                and now < sched_dt + timedelta(seconds=grace_seconds)
            ):
                # Safeguard: never close future scheduled recordings as stale before scheduled_start_at + grace
                continue

            if rec.status in ("Configuring", "Scheduled"):
                cmd = (
                    self.comm_manager.cmd_repo.get(db, rec.command_id)
                    if (self.comm_manager is not None and rec.command_id)
                    else None
                )
                if (
                    cmd is not None
                    and cmd.status in ("pending", "delivered", "acknowledged")
                    and (cmd.timeout_at is None or ensure_utc(cmd.timeout_at) >= now)
                ):
                    continue
                ref_ts = ensure_utc(
                    (cmd.acked_at or cmd.sent_at) if cmd else (rec.started_at or (sess.created_at if sess else now))
                ) or now
            else:
                ref_ts = ensure_utc(
                    rec.last_reading_at or rec.started_at or (sess.started_at if sess else None) or now
                ) or now

            if (now - ref_ts).total_seconds() >= grace_seconds:
                target_status = "Error" if agent_rec_status == "Error" else "Stopped"
                msg = "Closed stale recording during reconnect reconciliation (agent is Idle)"
                if self.session_repo.transition_recording_status(
                    db,
                    rec.recording_id,
                    target_status,
                    error_message=rec.error_message or msg,
                    stopped_at=now,
                ):
                    self.session_repo.clear_stop_intent(db, rec.recording_id)
                    rec_broadcasts.append(
                        {
                            "recording_id": rec.recording_id,
                            "session_id": rec.session_id,
                            "device_id": device_id,
                            "status": target_status,
                        }
                    )
                    reconciled_sess = self.session_repo.reconcile_session_status(db, rec.session_id)
                    if reconciled_sess:
                        sess_broadcasts[reconciled_sess.session_id] = reconciled_sess.status

        return pending_stops, rec_broadcasts, sess_broadcasts

    async def handle_heartbeat(self, device_id: str, payload: Dict[str, Any]) -> Optional[DeviceResponse]:
        was_offline = False
        now = datetime.now(timezone.utc)
        pending_stops: List[tuple[str, str, Dict[str, Any], Optional[str]]] = []
        rec_broadcasts: List[Dict[str, Any]] = []
        sess_broadcasts: Dict[str, str] = {}

        with self._state_lock, self.db_manager.session() as db:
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
            pending_stops, rec_broadcasts, sess_broadcasts = self._reconcile_heartbeat_locked(
                db, device_id, payload, was_offline, now
            )
            resp = self._to_response(dev) if dev else None

        if self.comm_manager is not None:
            for cmd_id, target_dev, stop_payload, target_sid in pending_stops:
                self.comm_manager.publish_prepared_command(
                    command_id=cmd_id,
                    device_id=target_dev,
                    action="stop_recording",
                    payload=stop_payload,
                    session_id=target_sid,
                )

        if resp:
            await self.ws_manager.broadcast("device_updated", resp.model_dump(mode="json"))
            if was_offline:
                await self.ws_manager.emit_activity(
                    "device_connected",
                    f"Receiver '{device_id}' is back online.",
                    device_id=device_id,
                )
        for rb in rec_broadcasts:
            await self.ws_manager.broadcast("recording_updated", rb)
        for sid, s_status in sess_broadcasts.items():
            await self.ws_manager.broadcast("session_updated", {"session_id": sid, "status": s_status})
        return resp

    def _mark_device_offline_locked(self, db, device_id: str, reason: str) -> Optional[DeviceResponse]:
        for rec in self.session_repo.list_active_recordings_for_device(db, device_id):
            if rec.status == "Stopping":
                self.session_repo.upsert_stop_intent(
                    db,
                    rec.recording_id,
                    rec.session_id,
                    device_id,
                    reason="disconnect_during_stopping",
                )
        dev = self.repo.mark_offline(db, device_id, reason=reason)
        return self._to_response(dev) if dev else None

    async def handle_disconnect_event(self, device_id: str, reason: str = "Connection lost") -> None:
        with self._state_lock, self.db_manager.session() as db:
            prev = self.repo.get(db, device_id)
            if not prev or not prev.online:
                return
            resp = self._mark_device_offline_locked(db, device_id, reason)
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
        with self._state_lock, self.db_manager.session() as db:
            for dev in self.repo.list_all(db):
                if dev.online and dev.last_heartbeat:
                    hb = ensure_utc(dev.last_heartbeat)
                    if hb is not None and hb < cutoff:
                        resp = self._mark_device_offline_locked(db, dev.device_id, "Heartbeat timeout")
                        expired_ids.append(dev.device_id)
                        if resp:
                            updated_responses.append(resp)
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
        self.invalidate_token_cache(device_id)
        if mqtt_username:
            self._remove_device_mqtt_credential(mqtt_username)
        await self.ws_manager.broadcast("device_removed", {"device_id": device_id})
        await self.ws_manager.emit_activity(
            "device_disconnected",
            f"Receiver '{device_id}' was unregistered by administrator.",
            device_id=device_id,
        )
        return True
