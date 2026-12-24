"""Continuous RSSI acquisition reader filtering to selected networks while preserving TX mappings."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Dict, List, Optional

from agent.network_scanner import NetworkScanner, WiFiNetworkObservation, normalize_bssid


@dataclass
class SelectedNetworkTarget:
    bssid: str
    ssid: str = ""
    transmitter_id: Optional[str] = None


class WiFiReader:
    """
    Performs targeted RSSI acquisition over selected networks using the local NetworkScanner.
    Preserves missing readings as None (Status='MISSING') rather than fabricating measurements.
    """

    def __init__(self, scanner: NetworkScanner, time_provider: Callable[[], datetime]):
        self.scanner = scanner
        self.time_provider = time_provider

    def read_selected(
        self,
        targets: List[SelectedNetworkTarget],
        scan_wait: float = 0.5,
        record_missing: bool = True,
        start_sequence: int = 1,
    ) -> tuple[str, List[Dict[str, object]], int]:
        scan_id, observations = self.scanner.discover_networks(scan_wait=scan_wait)
        obs_by_bssid: Dict[str, WiFiNetworkObservation] = {
            normalize_bssid(o.bssid): o for o in observations
        }
        adapter_id = self.scanner.adapter_name() or "unknown"
        records: List[Dict[str, object]] = []
        seq = start_sequence

        for target in targets:
            norm_bssid = normalize_bssid(target.bssid)
            obs = obs_by_bssid.get(norm_bssid)
            ts = self.time_provider()

            if obs is not None:
                records.append(
                    {
                        "timestamp": ts,
                        "scan_id": scan_id,
                        "sequence_number": seq,
                        "transmitter_id": target.transmitter_id or "",
                        "ssid": obs.ssid if obs.ssid else target.ssid,
                        "bssid": norm_bssid,
                        "rssi_dbm": obs.rssi_dbm,
                        "frequency_mhz": obs.frequency_mhz,
                        "channel": obs.channel,
                        "band": obs.band,
                        "security": obs.security,
                        "adapter_id": obs.adapter_id or adapter_id,
                        "status": "OK",
                    }
                )
                seq += 1
            elif record_missing:
                records.append(
                    {
                        "timestamp": ts,
                        "scan_id": scan_id,
                        "sequence_number": seq,
                        "transmitter_id": target.transmitter_id or "",
                        "ssid": target.ssid,
                        "bssid": norm_bssid,
                        "rssi_dbm": None,
                        "frequency_mhz": None,
                        "channel": None,
                        "band": None,
                        "security": None,
                        "adapter_id": adapter_id,
                        "status": "MISSING",
                    }
                )
                seq += 1

        return scan_id, records, seq
