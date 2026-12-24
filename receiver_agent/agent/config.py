"""Receiver Agent configuration loader, serializer, and validator."""

from __future__ import annotations

import json
import os
import re
import stat
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional

_DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9._-]{2,64}$")


def get_app_dir() -> Path:
    """Return the directory beside the executable (when frozen) or receiver_agent/."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def default_config_path() -> Path:
    """Return the default agent_config.json path beside the app."""
    return get_app_dir() / "agent_config.json"


def _resolve_app_path(value: Path) -> Path:
    path = Path(value)
    if not path.is_absolute():
        path = get_app_dir() / path
    return path.resolve()


def _portable_path_str(path: Path) -> str:
    app_dir = get_app_dir()
    try:
        return path.resolve().relative_to(app_dir).as_posix()
    except ValueError:
        return str(path)


def default_config_dict() -> Dict[str, Any]:
    """Return default editable values for the configuration UI."""
    return {
        "device_id": "",
        "device_token": "",
        "mqtt_host": "192.168.1.100",
        "mqtt_port": 1883,
        "mqtt_username": "",
        "mqtt_password": "",
        "controller_url": "http://192.168.1.100:8000",
        "local_data_dir": "ReceiverData",
        "heartbeat_interval_seconds": 5.0,
        "upload_chunk_size": 524288,
        "upload_retry_base_seconds": 2.0,
        "upload_retry_max_seconds": 60.0,
        "ntp_server": "pool.ntp.org",
        "preferred_interface": None,
        "delete_local_after_upload": False,
        "log_level": "INFO",
        "log_file": "logs/receiver_agent.log",
    }


@dataclass
class AgentConfig:
    device_id: str
    device_token: str
    mqtt_host: str = "127.0.0.1"
    mqtt_port: int = 1883
    mqtt_username: str = ""
    mqtt_password: str = ""
    controller_url: str = "http://127.0.0.1:8000"
    local_data_dir: Path = field(default_factory=lambda: Path("ReceiverData"))
    heartbeat_interval_seconds: float = 5.0
    upload_chunk_size: int = 512 * 1024
    upload_retry_base_seconds: float = 2.0
    upload_retry_max_seconds: float = 60.0
    ntp_server: str = "pool.ntp.org"
    preferred_interface: Optional[str] = None
    delete_local_after_upload: bool = False
    log_level: str = "INFO"
    log_file: Path = field(default_factory=lambda: Path("logs/receiver_agent.log"))

    def __post_init__(self) -> None:
        self.controller_url = self.controller_url.rstrip("/")
        self.local_data_dir = _resolve_app_path(Path(self.local_data_dir))
        self.local_data_dir.mkdir(parents=True, exist_ok=True)
        self.log_file = _resolve_app_path(Path(self.log_file))
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        if not self.mqtt_username:
            self.mqtt_username = f"device_{self.device_id}"
        if not self.mqtt_password:
            self.mqtt_password = self.device_token

    def to_dict(self) -> Dict[str, Any]:
        return {
            "device_id": self.device_id,
            "device_token": self.device_token,
            "mqtt_username": self.mqtt_username,
            "mqtt_password": self.mqtt_password,
            "mqtt_host": self.mqtt_host,
            "mqtt_port": self.mqtt_port,
            "controller_url": self.controller_url,
            "local_data_dir": _portable_path_str(self.local_data_dir),
            "heartbeat_interval_seconds": self.heartbeat_interval_seconds,
            "upload_chunk_size": self.upload_chunk_size,
            "upload_retry_base_seconds": self.upload_retry_base_seconds,
            "upload_retry_max_seconds": self.upload_retry_max_seconds,
            "ntp_server": self.ntp_server,
            "preferred_interface": self.preferred_interface or None,
            "delete_local_after_upload": self.delete_local_after_upload,
            "log_level": self.log_level,
            "log_file": _portable_path_str(self.log_file),
        }

    def to_file(self, path: Path) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        content = json.dumps(self.to_dict(), indent=2, ensure_ascii=False)
        tmp = target.with_name(f".{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        mode = stat.S_IRUSR | stat.S_IWUSR
        try:
            flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
            fd = os.open(tmp, flags, mode)
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
                    fh.write(content)
                    fh.flush()
                    os.fsync(fh.fileno())
            except Exception:
                try:
                    os.close(fd)
                except OSError:
                    pass
                raise
            try:
                os.chmod(tmp, mode)
            except OSError:
                pass
            os.replace(tmp, target)
            try:
                os.chmod(target, mode)
            except OSError:
                pass
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass
            raise
        return target

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "AgentConfig":
        device_id = str(raw["device_id"])
        device_token = str(raw["device_token"])
        preferred_iface = raw.get("preferred_interface")
        if isinstance(preferred_iface, str):
            preferred_iface = preferred_iface.strip() or None
        return cls(
            device_id=device_id,
            device_token=device_token,
            mqtt_host=str(raw.get("mqtt_host", "127.0.0.1")).strip(),
            mqtt_port=int(raw.get("mqtt_port", 1883)),
            mqtt_username=str(raw.get("mqtt_username") or f"device_{device_id}").strip(),
            mqtt_password=str(raw.get("mqtt_password") or device_token),
            controller_url=str(raw.get("controller_url", "http://127.0.0.1:8000")).strip().rstrip("/"),
            local_data_dir=Path(raw.get("local_data_dir") or "ReceiverData"),
            heartbeat_interval_seconds=float(raw.get("heartbeat_interval_seconds", 5.0)),
            upload_chunk_size=int(raw.get("upload_chunk_size", 512 * 1024)),
            upload_retry_base_seconds=float(raw.get("upload_retry_base_seconds", 2.0)),
            upload_retry_max_seconds=float(raw.get("upload_retry_max_seconds", 60.0)),
            ntp_server=str(raw.get("ntp_server") or "pool.ntp.org").strip(),
            preferred_interface=preferred_iface,
            delete_local_after_upload=bool(raw.get("delete_local_after_upload", False)),
            log_level=str(raw.get("log_level") or "INFO").strip().upper(),
            log_file=Path(raw.get("log_file") or "logs/receiver_agent.log"),
        )

    @classmethod
    def from_file(cls, path: Path) -> "AgentConfig":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls.from_dict(raw)

    @classmethod
    def from_env(cls) -> "AgentConfig":
        cfg_file = os.getenv("VTW_AGENT_CONFIG")
        if cfg_file and Path(cfg_file).exists():
            return cls.from_file(Path(cfg_file))
        return cls(
            device_id=os.environ["VTW_DEVICE_ID"],
            device_token=os.environ["VTW_DEVICE_TOKEN"],
            mqtt_host=os.getenv("VTW_MQTT_HOST", "127.0.0.1"),
            mqtt_port=int(os.getenv("VTW_MQTT_PORT", "1883")),
            mqtt_username=os.getenv("VTW_MQTT_USER", ""),
            mqtt_password=os.getenv("VTW_MQTT_PASS", ""),
            controller_url=os.getenv("VTW_CONTROLLER_URL", "http://127.0.0.1:8000").rstrip("/"),
            local_data_dir=Path(os.getenv("VTW_LOCAL_DATA_DIR", "ReceiverData")),
            heartbeat_interval_seconds=float(os.getenv("VTW_HEARTBEAT_INTERVAL", "5.0")),
            ntp_server=os.getenv("VTW_NTP_SERVER", "pool.ntp.org"),
            preferred_interface=os.getenv("VTW_WIFI_INTERFACE"),
            delete_local_after_upload=os.getenv("VTW_DELETE_AFTER_UPLOAD", "false").lower() == "true",
            log_level=os.getenv("VTW_LOG_LEVEL", "INFO"),
            log_file=Path(os.getenv("VTW_LOG_FILE", "logs/receiver_agent.log")),
        )


def load_raw_config_dict(path: Optional[Path] = None) -> Dict[str, Any]:
    """Load config file merged with defaults without validating required credentials."""
    merged = default_config_dict()
    target = Path(path) if path else default_config_path()
    if target.exists():
        raw = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            merged.update(raw)
    return merged


def validate_config_input(raw: Dict[str, Any]) -> AgentConfig:
    """Validate user-provided settings from the GUI and return an AgentConfig."""
    device_id = str(raw.get("device_id", "")).strip()
    if not _DEVICE_ID_RE.match(device_id):
        raise ValueError(
            "معرف الجهاز (device_id) يجب أن يكون بين 2 و 64 حرفاً ويحتوي على أحرف إنجليزية أو أرقام أو . _ - فقط."
        )

    device_token = str(raw.get("device_token", "")).strip()
    if not device_token or device_token == "PASTE_PROVISIONED_DEVICE_TOKEN_HERE":
        raise ValueError("يرجى إدخال رمز الجهاز (device_token) المُنشأ من لوحة التحكم.")

    mqtt_host = str(raw.get("mqtt_host", "")).strip()
    if not mqtt_host:
        raise ValueError("يرجى إدخال عنوان الجهاز الرئيسي (mqtt_host).")
    if "://" in mqtt_host or "/" in mqtt_host or any(ch.isspace() for ch in mqtt_host):
        raise ValueError(
            "عنوان الجهاز الرئيسي (mqtt_host) يجب أن يكون IP أو اسم مضيف فقط بدون http:// أو مسافات (مثال: 192.168.1.100)."
        )

    try:
        mqtt_port = int(str(raw.get("mqtt_port", "")).strip())
    except ValueError as exc:
        raise ValueError("منفذ MQTT (mqtt_port) يجب أن يكون رقماً صحيحاً.") from exc
    if not (1 <= mqtt_port <= 65535):
        raise ValueError("منفذ MQTT (mqtt_port) يجب أن يكون بين 1 و 65535.")

    controller_url = str(raw.get("controller_url", "")).strip().rstrip("/")
    if not (controller_url.startswith("http://") or controller_url.startswith("https://")):
        raise ValueError("رابط الخادم المركزي (controller_url) يجب أن يبدأ بـ http:// أو https://")
    url_rest = controller_url.split("://", 1)[1]
    if not url_rest or any(ch.isspace() for ch in controller_url):
        raise ValueError("رابط الخادم المركزي (controller_url) غير مكتمل أو يحتوي على مسافات.")

    try:
        heartbeat = float(str(raw.get("heartbeat_interval_seconds", "")).strip())
    except ValueError as exc:
        raise ValueError("فترة نبضات الاتصال (heartbeat_interval_seconds) يجب أن تكون رقماً.") from exc
    if heartbeat <= 0:
        raise ValueError("فترة نبضات الاتصال يجب أن تكون أكبر من 0.")

    try:
        chunk_size = int(str(raw.get("upload_chunk_size", "")).strip())
    except ValueError as exc:
        raise ValueError("حجم جزء الرفع (upload_chunk_size) يجب أن يكون رقماً صحيحاً.") from exc
    if chunk_size < 1024:
        raise ValueError("حجم جزء الرفع يجب أن يكون 1024 بايت على الأقل.")

    try:
        retry_base = float(str(raw.get("upload_retry_base_seconds", 2.0)).strip())
        retry_max = float(str(raw.get("upload_retry_max_seconds", 60.0)).strip())
    except ValueError as exc:
        raise ValueError("قيم إعادة محاولة الرفع يجب أن تكون أرقاماً صحيحة أو عشرية.") from exc
    if retry_base <= 0 or retry_max < retry_base:
        raise ValueError("قيم إعادة المحاولة غير صالحة (يجب أن يكون الحد الأقصى أكبر من أو يساوي الحد الأدنى).")

    log_level = str(raw.get("log_level", "INFO")).strip().upper()
    if log_level not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
        raise ValueError("مستوى السجل (log_level) غير صالح.")

    local_data_dir = str(raw.get("local_data_dir", "")).strip() or "ReceiverData"
    log_file = str(raw.get("log_file", "")).strip() or "logs/receiver_agent.log"
    ntp_server = str(raw.get("ntp_server", "")).strip() or "pool.ntp.org"

    cleaned = dict(raw)
    cleaned.update(
        {
            "device_id": device_id,
            "device_token": device_token,
            "mqtt_host": mqtt_host,
            "mqtt_port": mqtt_port,
            "controller_url": controller_url,
            "heartbeat_interval_seconds": heartbeat,
            "upload_chunk_size": chunk_size,
            "upload_retry_base_seconds": retry_base,
            "upload_retry_max_seconds": retry_max,
            "log_level": log_level,
            "local_data_dir": local_data_dir,
            "log_file": log_file,
            "ntp_server": ntp_server,
        }
    )
    return AgentConfig.from_dict(cleaned)
