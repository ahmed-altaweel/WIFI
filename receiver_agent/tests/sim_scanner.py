"""Test-only simulated Wi-Fi adapter for standalone Receiver Agent unit tests."""

from __future__ import annotations

import random
import time
from typing import Dict, List, Optional, Set

from agent.network_scanner import WiFiNetworkObservation, WiFiScannerAdapter


class SimulatedWiFiScannerAdapter(WiFiScannerAdapter):
    def __init__(
        self,
        adapter_name: str = "sim-wlan0",
        mac_address: str = "02:00:00:00:00:01",
        networks: Optional[List[Dict]] = None,
        jitter_db: float = 1.0,
    ):
        self._adapter_name = adapter_name
        self._mac_address = mac_address
        self._jitter_db = jitter_db
        self._dropped_bssids: Set[str] = set()
        self.networks = networks or [
            {
                "ssid": "VTW_TX1_2G",
                "bssid": "aa:bb:cc:dd:ee:01",
                "rssi_dbm": -42.0,
                "frequency_mhz": 2437,
                "channel": 6,
                "band": "2.4 GHz",
                "security": "WPA2-PSK",
            },
            {
                "ssid": "VTW_TX2_5G",
                "bssid": "aa:bb:cc:dd:ee:02",
                "rssi_dbm": -58.0,
                "frequency_mhz": 5180,
                "channel": 36,
                "band": "5 GHz",
                "security": "WPA2-PSK",
            },
        ]

    def drop_bssid(self, bssid: str) -> None:
        self._dropped_bssids.add(bssid.lower())

    def get_adapter_name(self) -> Optional[str]:
        return self._adapter_name

    def get_mac_address(self) -> Optional[str]:
        return self._mac_address

    def scan(self, scan_wait: float = 0.5) -> List[WiFiNetworkObservation]:
        time.sleep(min(scan_wait, 0.02))
        out: List[WiFiNetworkObservation] = []
        for net in self.networks:
            if net["bssid"].lower() in self._dropped_bssids:
                continue
            rssi = float(net["rssi_dbm"]) + random.uniform(-self._jitter_db, self._jitter_db)
            out.append(
                WiFiNetworkObservation(
                    ssid=net["ssid"],
                    bssid=net["bssid"].lower(),
                    rssi_dbm=round(rssi, 1),
                    frequency_mhz=net.get("frequency_mhz"),
                    channel=net.get("channel"),
                    band=net.get("band"),
                    security=net.get("security"),
                    adapter_id=self._adapter_name,
                )
            )
        return out
