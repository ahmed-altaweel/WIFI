"""Platform-isolated Wi-Fi scanning adapters integrating the Vision Through WiFi pywifi logic."""

from __future__ import annotations

import logging
import platform
import re
import subprocess
import threading
import time
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import List, Optional

logger = logging.getLogger("vtw.agent.scanner")


def normalize_bssid(raw_bssid: Optional[str]) -> str:
    """Normalize BSSID strings (e.g. pywifi Windows trailing colon '82:93:56:56:c0:a3:')."""
    if not raw_bssid:
        return ""
    cleaned = raw_bssid.strip().rstrip(":").lower()
    return cleaned


def normalize_frequency_mhz(raw_freq: Optional[int]) -> Optional[int]:
    """Convert kHz values (e.g. Windows pywifi 2452000) into MHz (2452)."""
    if raw_freq is None:
        return None
    freq = int(raw_freq)
    if freq <= 0:
        return None
    if freq > 100_000:
        return round(freq / 1000)
    return freq


def derive_channel_and_band(freq_mhz: Optional[int]) -> tuple[Optional[int], Optional[str]]:
    if not freq_mhz:
        return None, None
    if 2412 <= freq_mhz <= 2484:
        channel = 14 if freq_mhz == 2484 else (freq_mhz - 2407) // 5
        return channel, "2.4 GHz"
    if 5170 <= freq_mhz <= 5895:
        channel = (freq_mhz - 5000) // 5
        return channel, "5 GHz"
    if 5955 <= freq_mhz <= 7115:
        channel = (freq_mhz - 5950) // 5
        return channel, "6 GHz"
    return None, None


@dataclass
class WiFiNetworkObservation:
    ssid: str
    bssid: str
    rssi_dbm: Optional[float]
    frequency_mhz: Optional[int]
    channel: Optional[int]
    band: Optional[str]
    security: Optional[str]
    adapter_id: str


class WiFiScannerAdapter(ABC):
    """Abstract interface for platform-specific Wi-Fi scanning."""

    @abstractmethod
    def get_adapter_name(self) -> Optional[str]:
        ...

    @abstractmethod
    def get_mac_address(self) -> Optional[str]:
        ...

    @abstractmethod
    def scan(self, scan_wait: float = 0.5) -> List[WiFiNetworkObservation]:
        ...


class WindowsPyWiFiScanner(WiFiScannerAdapter):
    """
    Native Windows Wi-Fi scanner preserving the exact Vision Through WiFi pywifi acquisition mechanism
    from wifi_rssi_logger.py (PyWiFi -> interface -> iface.scan() -> sleep(scan_wait) -> scan_results()).
    """

    def __init__(self, preferred_interface: Optional[str] = None):
        import pywifi
        self._pywifi = pywifi
        self._wifi = pywifi.PyWiFi()
        interfaces = self._wifi.interfaces()
        if not interfaces:
            raise RuntimeError("No Wi-Fi interface found on Windows via pywifi")
        if preferred_interface:
            matched = [i for i in interfaces if preferred_interface.lower() in i.name().lower()]
            self._iface = matched[0] if matched else interfaces[0]
        else:
            self._iface = interfaces[0]
        self._mac_cache: Optional[str] = None
        self._mac_cache_ts: Optional[float] = None
        self._mac_cache_ttl_seconds: float = 60.0
        self._mac_lock = threading.Lock()

    def get_adapter_name(self) -> Optional[str]:
        try:
            return self._iface.name()
        except Exception:
            return None

    def get_mac_address(self) -> Optional[str]:
        now = time.monotonic()
        with self._mac_lock:
            if (
                self._mac_cache_ts is not None
                and (now - self._mac_cache_ts) < self._mac_cache_ttl_seconds
            ):
                return self._mac_cache
            mac: Optional[str] = None
            try:
                out = subprocess.check_output(
                    ["netsh", "wlan", "show", "interfaces"],
                    stderr=subprocess.DEVNULL,
                    text=True,
                    encoding="utf-8",
                    errors="ignore",
                    timeout=2.0,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                match = re.search(r"Physical address\s*:\s*([0-9a-fA-F:-]{17})", out)
                if match:
                    mac = match.group(1).lower().replace("-", ":")
            except Exception:
                mac = None
            self._mac_cache = mac
            self._mac_cache_ts = time.monotonic()
            return self._mac_cache

    @staticmethod
    def _decode_security(profile: object) -> str:
        akm = getattr(profile, "akm", None) or []
        akm_names = {
            0: "OPEN",
            1: "WPA",
            2: "WPA-PSK",
            3: "WPA2",
            4: "WPA2-PSK",
            5: "WPA3",
        }
        if not akm:
            return "OPEN"
        return "/".join(akm_names.get(int(a), f"AKM-{a}") for a in akm)

    def scan(self, scan_wait: float = 0.5) -> List[WiFiNetworkObservation]:
        self._iface.scan()
        time.sleep(max(0.1, scan_wait))
        results = self._iface.scan_results()

        adapter_name = self.get_adapter_name() or "win-wlan"
        deduped: dict[str, WiFiNetworkObservation] = {}
        for n in results:
            bssid = normalize_bssid(getattr(n, "bssid", None))
            if not bssid:
                continue
            freq_mhz = normalize_frequency_mhz(getattr(n, "freq", None))
            channel, band = derive_channel_and_band(freq_mhz)
            rssi = getattr(n, "signal", None)
            deduped[bssid] = WiFiNetworkObservation(
                ssid=(getattr(n, "ssid", "") or ""),
                bssid=bssid,
                rssi_dbm=float(rssi) if rssi is not None else None,
                frequency_mhz=freq_mhz,
                channel=channel,
                band=band,
                security=self._decode_security(n),
                adapter_id=adapter_name,
            )

        return sorted(
            deduped.values(),
            key=lambda item: item.rssi_dbm if item.rssi_dbm is not None else -999.0,
            reverse=True,
        )


class LinuxWiFiScanner(WiFiScannerAdapter):
    """Linux Wi-Fi scanner using nmcli or iw utilities."""

    def __init__(self, preferred_interface: Optional[str] = None):
        self._iface = preferred_interface or self._detect_interface()
        if not self._iface:
            raise RuntimeError("No wireless interface found on Linux")
        self._mac_cache: Optional[str] = None
        self._mac_cache_ts: Optional[float] = None
        self._mac_cache_ttl_seconds: float = 60.0
        self._mac_lock = threading.Lock()

    @staticmethod
    def _detect_interface() -> Optional[str]:
        try:
            out = subprocess.check_output(["iw", "dev"], text=True, stderr=subprocess.DEVNULL)
            match = re.search(r"Interface\s+(\S+)", out)
            if match:
                return match.group(1)
        except Exception:
            pass
        try:
            out = subprocess.check_output(
                ["nmcli", "-t", "-f", "DEVICE,TYPE", "device"], text=True, stderr=subprocess.DEVNULL
            )
            for line in out.splitlines():
                parts = line.split(":")
                if len(parts) >= 2 and parts[1] == "wifi":
                    return parts[0]
        except Exception:
            pass
        return None

    def get_adapter_name(self) -> Optional[str]:
        return self._iface

    def get_mac_address(self) -> Optional[str]:
        if not self._iface:
            return None
        now = time.monotonic()
        with self._mac_lock:
            if (
                self._mac_cache_ts is not None
                and (now - self._mac_cache_ts) < self._mac_cache_ttl_seconds
            ):
                return self._mac_cache
            mac: Optional[str] = None
            try:
                path = f"/sys/class/net/{self._iface}/address"
                with open(path, "r", encoding="utf-8") as fh:
                    mac = fh.read().strip().lower() or None
            except Exception:
                mac = None
            self._mac_cache = mac
            self._mac_cache_ts = time.monotonic()
            return self._mac_cache

    def scan(self, scan_wait: float = 0.5) -> List[WiFiNetworkObservation]:
        try:
            return self._scan_nmcli()
        except Exception:
            return self._scan_iw(scan_wait)

    def _scan_nmcli(self) -> List[WiFiNetworkObservation]:
        out = subprocess.check_output(
            [
                "nmcli",
                "-t",
                "-e",
                "no",
                "-f",
                "BSSID,SSID,SIGNAL,FREQ,CHAN,SECURITY",
                "dev",
                "wifi",
                "list",
                "ifname",
                self._iface,
                "--rescan",
                "yes",
            ],
            text=True,
            stderr=subprocess.DEVNULL,
        )
        deduped: dict[str, WiFiNetworkObservation] = {}
        for line in out.splitlines():
            if not line.strip():
                continue
            parts = line.split(":")
            if len(parts) < 11:
                continue
            # BSSID contains 5 colons -> 6 octets
            bssid = normalize_bssid(":".join(parts[0:6]))
            ssid = parts[6]
            sig_pct = float(parts[7]) if parts[7].isdigit() else None
            rssi = (sig_pct / 2.0) - 100.0 if sig_pct is not None else None
            freq_match = re.search(r"(\d+)", parts[8])
            freq_mhz = int(freq_match.group(1)) if freq_match else None
            chan = int(parts[9]) if parts[9].isdigit() else None
            sec = parts[10] or "OPEN"
            derived_chan, band = derive_channel_and_band(freq_mhz)
            deduped[bssid] = WiFiNetworkObservation(
                ssid=ssid,
                bssid=bssid,
                rssi_dbm=rssi,
                frequency_mhz=freq_mhz,
                channel=chan or derived_chan,
                band=band,
                security=sec,
                adapter_id=self._iface or "wlan0",
            )
        return sorted(
            deduped.values(),
            key=lambda x: x.rssi_dbm if x.rssi_dbm is not None else -999.0,
            reverse=True,
        )

    def _scan_iw(self, scan_wait: float) -> List[WiFiNetworkObservation]:
        out = subprocess.check_output(
            ["iw", "dev", self._iface, "scan"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
        time.sleep(max(0.05, min(scan_wait, 0.2)))
        deduped: dict[str, WiFiNetworkObservation] = {}
        cur_bssid: Optional[str] = None
        cur_ssid = ""
        cur_freq: Optional[int] = None
        cur_rssi: Optional[float] = None

        def _flush():
            if cur_bssid:
                chan, band = derive_channel_and_band(cur_freq)
                deduped[cur_bssid] = WiFiNetworkObservation(
                    ssid=cur_ssid,
                    bssid=cur_bssid,
                    rssi_dbm=cur_rssi,
                    frequency_mhz=cur_freq,
                    channel=chan,
                    band=band,
                    security=None,
                    adapter_id=self._iface or "wlan0",
                )

        for line in out.splitlines():
            m_bss = re.match(r"^BSS\s+([0-9a-fA-F:]{17})", line)
            if m_bss:
                _flush()
                cur_bssid = normalize_bssid(m_bss.group(1))
                cur_ssid = ""
                cur_freq = None
                cur_rssi = None
                continue
            if "SSID:" in line:
                cur_ssid = line.split("SSID:", 1)[1].strip()
            elif "freq:" in line:
                m_f = re.search(r"freq:\s*(\d+)", line)
                if m_f:
                    cur_freq = int(m_f.group(1))
            elif "signal:" in line:
                m_s = re.search(r"signal:\s*(-?\d+(?:\.\d+)?)", line)
                if m_s:
                    cur_rssi = float(m_s.group(1))
        _flush()
        return sorted(
            deduped.values(),
            key=lambda x: x.rssi_dbm if x.rssi_dbm is not None else -999.0,
            reverse=True,
        )


class NetworkScanner:
    """Platform-agnostic Wi-Fi discovery manager used by the Receiver Agent."""

    def __init__(self, preferred_interface: Optional[str] = None, adapter: Optional[WiFiScannerAdapter] = None):
        if adapter is not None:
            self.adapter = adapter
        else:
            system = platform.system().lower()
            if system == "windows":
                self.adapter = WindowsPyWiFiScanner(preferred_interface=preferred_interface)
            elif system == "linux":
                self.adapter = LinuxWiFiScanner(preferred_interface=preferred_interface)
            else:
                raise RuntimeError(f"Unsupported OS for native Wi-Fi scanning: {system}")

    def adapter_name(self) -> Optional[str]:
        return self.adapter.get_adapter_name()

    def mac_address(self) -> Optional[str]:
        return self.adapter.get_mac_address()

    def discover_networks(self, scan_wait: float = 0.5) -> tuple[str, List[WiFiNetworkObservation]]:
        scan_id = f"scan-{uuid.uuid4().hex[:12]}"
        observations = self.adapter.scan(scan_wait=scan_wait)
        return scan_id, observations


def list_available_wifi_interfaces() -> List[str]:
    """Return available Wi-Fi interface names for display in configuration UIs."""
    system = platform.system().lower()
    if system == "windows":
        try:
            import pywifi
            wifi = pywifi.PyWiFi()
            return [iface.name() for iface in wifi.interfaces() if iface.name()]
        except Exception:
            return []
    if system == "linux":
        try:
            out = subprocess.check_output(
                ["nmcli", "-t", "-f", "DEVICE,TYPE", "device"], text=True, stderr=subprocess.DEVNULL
            )
            return [line.split(":")[0] for line in out.splitlines() if line.endswith(":wifi")]
        except Exception:
            return []
    return []
