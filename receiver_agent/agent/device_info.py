"""Device system information, NTP clock offset synchronization, and resource metrics."""

from __future__ import annotations

import logging
import platform
import shutil
import socket
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Optional
from urllib.parse import urlparse

import httpx

from agent import __version__

logger = logging.getLogger("vtw.agent.device_info")


class DeviceInfo:
    """Collects local host metadata, controller/NTP time offset, controller timezone, and adapter summary."""

    def __init__(
        self,
        device_id: str,
        controller_url: str,
        ntp_server: str = "pool.ntp.org",
        local_data_dir: Optional[Path] = None,
        resync_interval_seconds: float = 300.0,
        allow_clock_update: Optional[Callable[[], bool]] = None,
    ):
        self.device_id = device_id
        self.controller_url = controller_url.rstrip("/")
        self.ntp_server = ntp_server
        self.local_data_dir = local_data_dir or Path("ReceiverData")
        self.resync_interval_seconds = float(resync_interval_seconds)
        self._allow_clock_update = allow_clock_update
        self.clock_offset_seconds: float = 0.0
        self.clock_source: str = "local"
        self.last_sync_at: Optional[datetime] = None
        self._last_sync_monotonic: Optional[float] = None
        self._sync_lock = threading.RLock()
        local_offset = datetime.now().astimezone().utcoffset()
        self.controller_utc_offset_seconds: int = (
            int(round(local_offset.total_seconds())) if local_offset is not None else 0
        )
        self.controller_tz: timezone = timezone(timedelta(seconds=self.controller_utc_offset_seconds))
        try:
            import psutil
            psutil.cpu_percent(interval=None)
        except Exception:
            pass

    def set_controller_utc_offset(self, offset_seconds: int) -> None:
        self.controller_utc_offset_seconds = int(offset_seconds)
        self.controller_tz = timezone(timedelta(seconds=self.controller_utc_offset_seconds))

    def sync_clock_from_controller(self, timeout: float = 3.0) -> Optional[float]:
        """Synchronize clock offset and local timezone directly from the Central Controller."""
        try:
            t0 = time.time()
            with httpx.Client(timeout=timeout, trust_env=False) as client:
                r = client.get(f"{self.controller_url}/api/time")
                t1 = time.time()
                if r.status_code == 200:
                    data = r.json()
                    server_epoch = float(data["epoch_seconds"])
                    rtt_mid = (t0 + t1) / 2.0
                    with self._sync_lock:
                        if self._allow_clock_update is not None and not self._allow_clock_update():
                            return None
                        self.clock_offset_seconds = server_epoch - rtt_mid
                        if "utc_offset_seconds" in data and data["utc_offset_seconds"] is not None:
                            self.set_controller_utc_offset(int(data["utc_offset_seconds"]))
                        elif data.get("local_iso"):
                            parsed_local = datetime.fromisoformat(str(data["local_iso"]))
                            if parsed_local.utcoffset() is not None:
                                self.set_controller_utc_offset(int(round(parsed_local.utcoffset().total_seconds())))
                        self.clock_source = "controller_http"
                        self.last_sync_at = datetime.now(timezone.utc)
                        self._last_sync_monotonic = time.monotonic()
                        logger.info(
                            "Clock synced via controller (offset=%.4fs, controller_utc_offset=%ds)",
                            self.clock_offset_seconds,
                            self.controller_utc_offset_seconds,
                        )
                        return self.clock_offset_seconds
        except Exception as exc:
            logger.debug("Controller clock sync unavailable: %s", exc)
        return None

    def sync_clock(self) -> float:
        """Sync clock and timezone from Central Controller first, falling back to NTP then local."""
        synced = self.sync_clock_from_controller()
        if synced is not None:
            return synced

        try:
            import ntplib
            client = ntplib.NTPClient()
            resp = client.request(self.ntp_server, version=3, timeout=2.5)
            with self._sync_lock:
                if self._allow_clock_update is not None and not self._allow_clock_update():
                    return self.clock_offset_seconds
                self.clock_offset_seconds = float(resp.offset)
                self.clock_source = f"ntp:{self.ntp_server}"
                self.last_sync_at = datetime.now(timezone.utc)
                self._last_sync_monotonic = time.monotonic()
                logger.info("Clock synced via %s (offset=%.4fs)", self.clock_source, self.clock_offset_seconds)
                return self.clock_offset_seconds
        except Exception:
            pass

        with self._sync_lock:
            if self._allow_clock_update is not None and not self._allow_clock_update():
                return self.clock_offset_seconds
            self.clock_offset_seconds = 0.0
            self.clock_source = "local"
            self.last_sync_at = datetime.now(timezone.utc)
            self._last_sync_monotonic = time.monotonic()
            logger.warning(
                "Clock synchronization unavailable via controller or NTP; falling back to local clock (timestamps may drift)."
            )
            return 0.0

    def resync_if_idle(
        self,
        is_idle: bool | Callable[[], bool],
        interval_seconds: Optional[float] = None,
    ) -> bool:
        """Periodically resynchronize the clock only while the receiver is idle."""
        idle_check = is_idle if callable(is_idle) else (lambda: bool(is_idle))
        if not idle_check():
            return False
        interval = self.resync_interval_seconds if interval_seconds is None else float(interval_seconds)
        now_mono = time.monotonic()
        if self._last_sync_monotonic is not None and (now_mono - self._last_sync_monotonic) < interval:
            return False
        prev_cb = self._allow_clock_update
        if prev_cb is None:
            self._allow_clock_update = idle_check
        try:
            self.sync_clock()
        finally:
            if prev_cb is None:
                self._allow_clock_update = None
            if self._last_sync_monotonic is None:
                self._last_sync_monotonic = time.monotonic()
        return True

    def synchronized_now(self) -> datetime:
        return datetime.fromtimestamp(time.time() + self.clock_offset_seconds, tz=self.controller_tz)

    @staticmethod
    def get_ip_address(preferred_url: Optional[str] = None) -> str:
        targets: list[tuple[str, int]] = []
        if preferred_url:
            try:
                parsed = urlparse(preferred_url)
                if parsed.hostname:
                    targets.append((parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)))
            except Exception:
                pass
        targets.append(("8.8.8.8", 80))

        for host, port in targets:
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.connect((host, port))
                    ip = s.getsockname()[0]
                    if ip and not ip.startswith("127."):
                        return ip
            except Exception:
                continue

        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return "127.0.0.1"

    def collect_registration_info(self, adapter_name: Optional[str], mac_address: Optional[str]) -> Dict[str, Any]:
        return {
            "device_id": self.device_id,
            "hostname": socket.gethostname(),
            "ip_address": self.get_ip_address(self.controller_url),
            "os_info": f"{platform.system()} {platform.release()} ({platform.machine()})",
            "adapter_info": adapter_name,
            "mac_address": mac_address,
            "agent_version": __version__,
            "clock_source": self.clock_source,
            "clock_offset_seconds": round(self.clock_offset_seconds, 4),
            "controller_utc_offset_seconds": self.controller_utc_offset_seconds,
        }

    def collect_metrics(self) -> Dict[str, Any]:
        metrics: Dict[str, Any] = {
            "clock_source": self.clock_source,
            "clock_offset_seconds": round(self.clock_offset_seconds, 4),
            "controller_utc_offset_seconds": self.controller_utc_offset_seconds,
        }
        try:
            usage = shutil.disk_usage(self.local_data_dir)
            metrics["disk_free_mb"] = round(usage.free / (1024 * 1024), 1)
        except Exception:
            pass
        try:
            import psutil
            metrics["cpu_percent"] = psutil.cpu_percent(interval=None)
            metrics["memory_percent"] = psutil.virtual_memory().percent
        except Exception:
            pass
        return metrics
