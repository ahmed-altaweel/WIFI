"""Device system information, NTP clock offset synchronization, and resource metrics."""

from __future__ import annotations

import logging
import platform
import shutil
import socket
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlparse

import httpx

from agent import __version__

logger = logging.getLogger("vtw.agent.device_info")


class DeviceInfo:
    """Collects local host metadata, NTP/controller time offset, and adapter summary."""

    def __init__(self, device_id: str, controller_url: str, ntp_server: str = "pool.ntp.org", local_data_dir: Optional[Path] = None):
        self.device_id = device_id
        self.controller_url = controller_url.rstrip("/")
        self.ntp_server = ntp_server
        self.local_data_dir = local_data_dir or Path("ReceiverData")
        self.clock_offset_seconds: float = 0.0
        self.clock_source: str = "local"
        self.last_sync_at: Optional[datetime] = None
        try:
            import psutil
            psutil.cpu_percent(interval=None)
        except Exception:
            pass

    def sync_clock(self) -> float:
        """Estimate clock offset via NTP first, falling back to Controller UTC endpoint."""
        try:
            import ntplib
            client = ntplib.NTPClient()
            resp = client.request(self.ntp_server, version=3, timeout=2.5)
            self.clock_offset_seconds = float(resp.offset)
            self.clock_source = f"ntp:{self.ntp_server}"
            self.last_sync_at = datetime.now(timezone.utc)
            logger.info("Clock synced via %s (offset=%.4fs)", self.clock_source, self.clock_offset_seconds)
            return self.clock_offset_seconds
        except Exception:
            pass

        try:
            t0 = time.time()
            with httpx.Client(timeout=3.0, trust_env=False) as client:
                r = client.get(f"{self.controller_url}/api/time")
                t1 = time.time()
                if r.status_code == 200:
                    server_epoch = float(r.json()["epoch_seconds"])
                    rtt_mid = (t0 + t1) / 2.0
                    self.clock_offset_seconds = server_epoch - rtt_mid
                    self.clock_source = "controller_http"
                    self.last_sync_at = datetime.now(timezone.utc)
                    logger.info("Clock synced via controller (offset=%.4fs)", self.clock_offset_seconds)
                    return self.clock_offset_seconds
        except Exception as exc:
            logger.debug("Controller clock sync unavailable: %s", exc)

        self.clock_offset_seconds = 0.0
        self.clock_source = "local"
        self.last_sync_at = datetime.now(timezone.utc)
        return 0.0

    def synchronized_now(self) -> datetime:
        return datetime.fromtimestamp(time.time() + self.clock_offset_seconds, tz=timezone.utc)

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
        }

    def collect_metrics(self) -> Dict[str, Any]:
        metrics: Dict[str, Any] = {
            "clock_source": self.clock_source,
            "clock_offset_seconds": round(self.clock_offset_seconds, 4),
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
