"""Test-only simulated Wi-Fi adapter and helper for cross-application integration tests."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent
AGENT_DIR = ROOT_DIR / "receiver_agent"
AGENT_TESTS_DIR = AGENT_DIR / "tests"
for p in (AGENT_DIR, AGENT_TESTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from agent.agent import ReceiverAgent  # noqa: E402
from agent.config import AgentConfig  # noqa: E402
from sim_scanner import SimulatedWiFiScannerAdapter  # noqa: E402


def create_simulated_agent(
    config: AgentConfig,
    adapter_name: str = "sim-wlan0",
    mac_address: str = "02:00:00:00:00:01",
    networks: Optional[List[Dict]] = None,
) -> ReceiverAgent:
    sim_adapter = SimulatedWiFiScannerAdapter(
        adapter_name=adapter_name,
        mac_address=mac_address,
        networks=networks,
    )
    return ReceiverAgent(config=config, scanner_adapter=sim_adapter)
